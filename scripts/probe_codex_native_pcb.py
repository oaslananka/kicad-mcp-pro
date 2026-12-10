"""Opt-in, model-free Codex native PCB smoke. No agent turn or task authority."""

from __future__ import annotations

import argparse
import json
import re
import subprocess  # nosec B404
import sys
import tempfile
from pathlib import Path
from typing import Any

from scripts import qualify_reference_native_gui as launcher
from scripts.probe_codex_native_readonly import (
    _AppServer,
    _sha256_executable,
    _stop_host_process_group,
)
from scripts.reference_native_pcb_handoff import read_project_snapshot
from scripts.reference_native_pcb_transport import (
    _NATIVE_TOOLS,
    _session_root_identity,
    _termination_guard,
    verify_session_evidence,
)
from scripts.reference_native_relay_owner import OwnedRelay

_BWRAP = "/usr/bin/bwrap"
_HOST_VERSION = "0.172.0"
_FIXED_CALLS: tuple[tuple[str, dict[str, Any], bool], ...] = (
    ("run_drc", {}, True),
    ("pcb_get_board_summary", {}, False),
    ("pcb_save", {}, False),
    ("run_drc", {"save_report": True}, False),
)


def _host_command(codex: Path, bridge: Path, host: Path) -> list[str]:
    return [
        _BWRAP,
        "--unshare-all",
        "--die-with-parent",
        "--clearenv",
        "--ro-bind",
        "/usr",
        "/usr",
        "--symlink",
        "usr/bin",
        "/bin",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--dev",
        "/dev",
        "--proc",
        "/proc",
        "--tmpfs",
        str(host.parent),
        "--bind",
        str(host),
        "/work",
        "--ro-bind",
        str(codex),
        "/codex",
        "--ro-bind",
        str(bridge),
        "/bridge.py",
        "--chdir",
        "/work/workspace",
        "--setenv",
        "HOME",
        "/work/home",
        "--setenv",
        "CODEX_HOME",
        "/work/home",
        "--setenv",
        "PATH",
        "/usr/bin:/bin",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--",
        "/codex",
        "app-server",
        "--stdio",
    ]


def _host_config() -> str:
    return (
        'approval_policy = "never"\n'
        'sandbox_mode = "read-only"\n'
        "[mcp_servers.kicad]\n"
        'command = "/usr/bin/python3"\n'
        'args = ["/bridge.py", "/work/relay.sock"]\n'
        "startup_timeout_sec = 40\n"
        "tool_timeout_sec = 35\n"
    )


def _fixed_exchange(rpc: _AppServer) -> dict[str, str]:
    rpc.request(
        1,
        "initialize",
        {"clientInfo": {"name": "native-pcb-smoke", "version": "1"}, "capabilities": {}},
    )
    thread = rpc.request(2, "thread/start", {"cwd": "/work/workspace", "ephemeral": True})
    thread_id = thread["thread"]["id"]
    if not isinstance(thread_id, str) or not thread_id:
        raise ValueError("invalid host thread")
    status = rpc.request(
        3, "mcpServerStatus/list", {"serverName": "kicad", "detail": "full", "threadId": thread_id}
    )
    entries = status["data"]
    if len(entries) != 1 or entries[0]["name"] != "kicad":
        raise ValueError("unexpected host server inventory")
    entry = entries[0]
    if (
        entry.get("runtimeStatus") != "connected"
        or entry.get("toolsError")
        or set(entry["tools"]) != _NATIVE_TOOLS | {"run_drc"}
    ):
        raise ValueError("unexpected native tool inventory")
    result: dict[str, Any] = {}
    for ident, (tool, args, denied) in enumerate(_FIXED_CALLS, start=4):
        result = rpc.request(
            ident,
            "mcpServer/tool/call",
            {
                "threadId": thread_id,
                "server": "kicad",
                "tool": tool,
                "arguments": args,
            },
        )
        if result.get("isError") is not denied:
            raise ValueError("unexpected fixed tool outcome")
    proof = result.get("_meta", {}).get("saved_drc")
    if (
        result.get("structuredContent", {}).get("verdict") not in {"PASS", "WARN", "FAIL"}
        or not isinstance(proof, dict)
        or set(proof) != {"project_digest", "report_sha256"}
        or not isinstance(proof["project_digest"], str)
        or not isinstance(proof["report_sha256"], str)
        or not re.fullmatch(r"sha256:[0-9a-f]{64}", proof["project_digest"])
        or not re.fullmatch(r"[0-9a-f]{64}", proof["report_sha256"])
    ):
        raise ValueError("missing native DRC proof")
    return {"project_digest": proof["project_digest"], "report_sha256": proof["report_sha256"]}


def _run_owned_exchange(
    native: subprocess.Popen[bytes], host_dir: Path, command: list[str]
) -> dict[str, str]:
    owner: OwnedRelay | None = None
    try:
        if not command or command[0] != _BWRAP:
            raise ValueError("unexpected host executable")
        owner = OwnedRelay(native, host_dir / "relay.sock", timeout=120)
        # Fixed bubblewrap host with a fingerprinted binary and no provider mount.
        with (
            subprocess.Popen(  # nosec B603  # nosemgrep
                [_BWRAP, *command[1:]],
                cwd=host_dir,
                env={},
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                bufsize=0,
            ) as host
        ):
            rpc = None
            try:
                owner.start(host)
                rpc = _AppServer(host)
                proof = _fixed_exchange(rpc)
                owner.finalize()
                rpc.reader.close()
                if host.stdin is None:
                    raise ValueError("host stdin unavailable")
                host.stdin.close()
                if host.wait(timeout=15) != 0:
                    raise ValueError("host shutdown failed")
                return proof
            finally:
                if rpc is not None:
                    rpc.reader.close()
                try:
                    owner.abort()
                finally:
                    if host.poll() is None:
                        _stop_host_process_group(host)
    finally:
        if owner is not None:
            owner.abort()
        elif native.poll() is None:
            native.terminate()
            try:
                native.wait(timeout=8)
            except subprocess.TimeoutExpired:
                native.kill()
                native.wait(timeout=5)


def _native_options(
    revision: str, source: Path, digest: str, evidence_root: Path, temp_root: Path
) -> list[str]:
    """Keep validated data in single option-value tokens, not independent switches."""
    if not re.fullmatch(r"[0-9a-f]{40}", revision) or not re.fullmatch(
        r"sha256:[0-9a-f]{64}", digest
    ):
        raise ValueError("invalid source or project digest")
    if source == evidence_root or any(
        path.parent != temp_root or not path.is_absolute() or path.resolve(strict=True) != path
        for path in (source, evidence_root)
    ):
        raise ValueError("invalid native fixture or evidence path")
    return [
        "--retain-evidence",
        f"--approved-source-revision={revision}",
        f"--fixture-project-dir={source}",
        f"--approved-project-digest={digest}",
        f"--session-evidence-root={evidence_root}",
    ]


def probe(
    revision: str,
    source: Path,
    digest: str,
    evidence_root: Path,
    codex: Path,
    codex_sha256: str,
) -> Path:
    root, _, _ = launcher._reviewed_inputs(Path(__file__).resolve().parents[1], revision)
    temp = launcher._system_temp_root()
    identity = _session_root_identity(evidence_root, temp, empty=True)
    if source.parent != temp or source == evidence_root:
        raise ValueError("invalid fixture directory")
    snapshot = read_project_snapshot(source)
    if snapshot.digest != digest:
        raise ValueError("fixture digest mismatch")
    codex = codex.resolve(strict=True)
    if not re.fullmatch(r"[0-9a-f]{64}", codex_sha256) or _sha256_executable(codex) != codex_sha256:
        raise ValueError("Codex binary digest mismatch")
    bridge = root / "scripts/reference_native_relay_bridge.py"
    with tempfile.TemporaryDirectory(prefix="kref-codex-host-", dir=temp) as folder:
        host_dir = Path(folder)
        (host_dir / "home").mkdir(mode=0o700)
        (host_dir / "workspace").mkdir(mode=0o700)
        (host_dir / "home/config.toml").write_text(_host_config(), encoding="utf-8")
        command = _host_command(codex, bridge, host_dir)
        version = subprocess.check_output(  # nosec B603  # nosemgrep
            [*command[:-2], "--version"],
            cwd=host_dir,
            env={},
            stderr=subprocess.DEVNULL,
            timeout=12,
            text=True,
        ).strip()
        if version != f"codex-cli {_HOST_VERSION}":
            raise ValueError("unqualified Codex version")
        # The executable/module are fixed; only validated option-value tokens vary.
        # Native isolation is independent of Codex.
        with subprocess.Popen(  # nosec B603  # nosemgrep
            [
                "./.venv/bin/python",
                "-m",
                "scripts.reference_native_pcb_transport",
                *_native_options(revision, source, digest, evidence_root, temp),
            ],
            cwd=root,
            env={
                "PATH": "/usr/bin:/bin",
                "LANG": "C.UTF-8",
                "HOME": str(Path.home()),
                "PYTHONPATH": str(root / "src") + ":" + str(root),
            },
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            bufsize=0,
        ) as native:
            proof = _run_owned_exchange(native, host_dir, command)
    if read_project_snapshot(source) != snapshot or not launcher._source_clean(root, revision):
        raise ValueError("fixture or source changed")
    return verify_session_evidence(
        evidence_root,
        temp,
        identity,
        revision,
        snapshot,
        proof,
        expected_results=tuple(
            (name, "failed" if denied else "completed") for name, _, denied in _FIXED_CALLS
        ),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--fixture-digest", required=True)
    parser.add_argument("--session-evidence-root", type=Path, required=True)
    parser.add_argument("--codex", type=Path, required=True)
    parser.add_argument("--codex-sha256", required=True)
    args = parser.parse_args()
    try:
        with _termination_guard():
            output = probe(
                args.revision,
                args.fixture,
                args.fixture_digest,
                args.session_evidence_root,
                args.codex,
                args.codex_sha256,
            )
    except KeyboardInterrupt:
        print("Native PCB smoke terminated", file=sys.stderr)
        return 2
    except (
        OSError,
        ValueError,
        RuntimeError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
    ) as exc:
        print(f"Native PCB smoke blocked: {type(exc).__name__}", file=sys.stderr)
        return 2
    print(
        json.dumps(
            {
                "status": "fixture_smoke_pass",
                "output": str(output),
                "executes_agent": False,
                "counts_as_task_success": False,
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
