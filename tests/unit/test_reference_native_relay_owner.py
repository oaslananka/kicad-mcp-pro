"""Actual local pipes and sockets, without a provider or a KiCad editor."""

import socket
import subprocess  # nosec B404 -- fixed local fixture children, never a shell
import sys
import threading
import time
from pathlib import Path

import pytest

from scripts.reference_native_relay import RelayProtocolError
from scripts.reference_native_relay_owner import OwnedRelay

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux peer credentials required")

_NATIVE = """
import json,os,sys,time
from pathlib import Path
for line in sys.stdin:
    data=json.loads(line)
    if 'id' in data and (os.environ.get('KICAD_TEST_RELAY_MODE') != 'pending' or data['id'] == 1):
        print(json.dumps({'jsonrpc':'2.0','id':data['id'],'result':{}}),flush=True)
if marker := os.environ.get('KICAD_TEST_RELAY_EOF_MARKER'):
    Path(marker).touch()
    time.sleep(2)
"""
_HOST = """
import json,socket,sys
with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as s:
    s.connect(sys.argv[1])
    f=s.makefile('rb')
    s.sendall(b'{"jsonrpc":"2.0","id":1,"method":"initialize"}\\n')
    assert json.loads(f.readline())['id']==1
    s.sendall(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\\n')
    s.sendall(b'{"jsonrpc":"2.0","id":2,"method":"tools/list"}\\n')
    if sys.argv[2]!='pending':
        assert json.loads(f.readline())['id']==2
    print('ready',flush=True)
    if sys.argv[2]!='disconnect':
        f.read()
"""


_IDLE = "import time;time.sleep(10)"


def _fixture_child(
    script: str, *args: str, env: dict[str, str] | None = None
) -> subprocess.Popen[bytes]:
    """Launch only a reviewed, repository-defined stdlib fixture, never caller code."""
    if script not in (_NATIVE, _HOST, _IDLE):
        raise ValueError("unexpected relay fixture program")
    # B603: fixed absolute interpreter, allowlisted literal program, no shell;
    # only test-owned data arguments and an explicit environment.
    return subprocess.Popen(  # nosec B603
        ["/usr/bin/python3", "-I", "-c", script, *args],
        env=env if env is not None else {},
        stdin=subprocess.PIPE if script == _NATIVE else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        start_new_session=True,
        bufsize=0,
    )


def test_fixture_child_rejects_unreviewed_code() -> None:
    with pytest.raises(ValueError, match="unexpected relay fixture program"):
        _fixture_child("unexpected")


@pytest.mark.parametrize("mode", ["hold", "disconnect", "pending"])
def test_owned_relay_explicit_finalize_or_disconnect(tmp_path: Path, mode: str) -> None:
    tmp_path.chmod(0o700)
    with _fixture_child(_NATIVE, env={"KICAD_TEST_RELAY_MODE": mode}) as native:
        relay = OwnedRelay(native, tmp_path / "relay.sock", timeout=10)
        try:
            with _fixture_child(_HOST, str(relay.endpoint), mode) as host:
                try:
                    relay.start(host)
                    assert host.stdout is not None
                    assert host.stdout.readline() == b"ready\n"
                    if mode == "hold":
                        relay.finalize()
                        assert native.returncode == 0
                    else:
                        if mode == "disconnect":
                            host.wait(timeout=5)
                        with pytest.raises(RelayProtocolError):
                            relay.finalize()
                        assert native.returncode != 0
                finally:
                    relay.abort()
                    if host.poll() is None:
                        host.terminate()
        finally:
            relay.abort()
    assert not (tmp_path / "relay.sock").exists()


@pytest.mark.parametrize("wrong_peer", [True, False])
def test_owned_relay_rejects_foreign_peer_or_times_out(tmp_path: Path, wrong_peer: bool) -> None:
    tmp_path.chmod(0o700)
    with _fixture_child(_NATIVE) as native:
        relay = OwnedRelay(native, tmp_path / "relay.sock", timeout=2)
        try:
            with _fixture_child(_IDLE) as host:
                try:
                    relay.start(host)
                    if wrong_peer:
                        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
                            peer.connect(str(relay.endpoint))
                            peer.settimeout(3)
                            assert peer.recv(1) == b""
                    native.wait(timeout=5)
                    with pytest.raises(RelayProtocolError):
                        relay.finalize()
                    assert native.returncode != 0
                finally:
                    relay.abort()
                    host.terminate()
        finally:
            relay.abort()
    assert not relay.endpoint.exists()


@pytest.mark.parametrize("late_event", ["abort", "host-loss"])
def test_late_failure_during_native_finalize_never_accepts(tmp_path: Path, late_event: str) -> None:
    tmp_path.chmod(0o700)
    marker = tmp_path / "native-eof"
    with _fixture_child(_NATIVE, env={"KICAD_TEST_RELAY_EOF_MARKER": str(marker)}) as native:
        relay = OwnedRelay(native, tmp_path / "relay.sock", timeout=10)
        try:
            with _fixture_child(_HOST, str(relay.endpoint), "hold") as host:
                results: list[str] = []

                def finalize() -> None:
                    try:
                        relay.finalize()
                    except RelayProtocolError:
                        results.append("rejected")
                    else:
                        results.append("accepted")

                worker = threading.Thread(target=finalize)
                try:
                    relay.start(host)
                    assert host.stdout is not None
                    assert host.stdout.readline() == b"ready\n"
                    worker.start()
                    deadline = time.monotonic() + 4
                    while not marker.exists() and time.monotonic() < deadline:
                        time.sleep(0.02)
                    assert marker.exists()
                    if late_event == "host-loss":
                        host.terminate()
                        host.wait(timeout=3)
                    else:
                        relay.abort()
                    worker.join(timeout=5)
                    assert not worker.is_alive()
                    assert results == ["rejected"]
                    assert native.returncode != 0
                finally:
                    relay.abort()
                    if host.poll() is None:
                        host.terminate()
                    worker.join(timeout=5)
        finally:
            relay.abort()
    assert not relay.endpoint.exists()
