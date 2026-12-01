"""Necessary static boundary for the reviewed tagged Python handoff.

The tagged-only route is distinct from a reusable publisher. This checker
validates its fixed graph, scopes, inputs, and critical step ordering; it
does not prove arbitrary shell semantics, live ownership, or publication
readiness. Keep both runtime signed-request checks and human code review.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

OWNER = "publish-release-draft.yml"
WORKER = "publish-python.yml"
WORKER_JOBS = {"verify-tagged-request", "publish-tagged-pypi"}
_QUEUE = {
    "group": "publish-release-${{ github.repository }}",
    "cancel-in-progress": False,
    "queue": "max",
}
_READ = {"contents": "read", "actions": "read", "attestations": "read"}
_SIGN = {**_READ, "attestations": "write", "artifact-metadata": "write", "id-token": "write"}
_OWNER_GATE = (
    "github.repository == 'oaslananka/kicad-mcp-pro' && "
    "github.ref == 'refs/heads/main' && "
    "github.event_name == 'workflow_dispatch' && "
    "github.actor == 'oaslananka' && "
    "github.actor_id == '285490571' && "
    "github.triggering_actor == 'oaslananka' && "
    "github.run_attempt == '1' && github.workflow_sha == github.sha"
)
_WORKER_GATE = (
    "github.repository == 'oaslananka/kicad-mcp-pro' && "
    "github.event_name == 'workflow_dispatch' && "
    "github.actor_id == '41898282' && github.run_attempt == '1' && "
    "startsWith(inputs.tag, 'mcp-server-v') && "
    "github.ref == format('refs/tags/{0}', inputs.tag) && "
    "github.sha == inputs.source_commit && github.workflow_sha == github.sha"
)
_OWNER_FIELDS = {
    "server_tag",
    "draft_release_id",
    "producer_run_id",
    "producer_attempt",
    "producer_artifact_id",
    "producer_archive_sha256",
}
_WORKER_FIELDS = {
    "tag",
    "source_commit",
    "release_id",
    "owner_run_id",
    "owner_attempt",
    "producer_run_id",
    "producer_attempt",
    "producer_artifact_id",
    "manifest_sha256",
}
_CHECKOUT = "actions/checkout"
_SETUP = "astral-sh/setup-uv"
_ATTEST = "actions/attest"
_STORE = "actions/upload-artifact"
_PYPI = "pypa/gh-action-pypi-publish"
_WORKER_APPROVAL = "needs.verify-tagged-request.outputs.approved == 'true'"
_CHECKOUT_STEP: dict[str, Any] = {
    "uses": _CHECKOUT,
    "with": {"ref": "${{ github.sha }}", "persist-credentials": False},
}
_SETUP_STEP: dict[str, Any] = {
    "uses": _SETUP,
    "with": {"enable-cache": False, "version-file": "uv.toml"},
}


def _events(doc: dict[Any, Any]) -> dict[str, Any]:
    value = doc.get(True, doc.get("on"))
    if True in doc and "on" in doc:
        return {}
    return value if isinstance(value, dict) else {}


def _inputs_ok(events: dict[str, Any], fields: set[str], *, required: bool) -> bool:
    dispatch = events.get("workflow_dispatch")
    inputs = dispatch.get("inputs") if isinstance(dispatch, dict) else None
    if not isinstance(inputs, dict) or set(inputs) != fields:
        return False
    for item in inputs.values():
        keys = {"description", "required", "type"} | (set() if required else {"default"})
        if (
            not isinstance(item, dict)
            or set(item) != keys
            or item["required"] is not required
            or item["type"] != "string"
            or (not required and item["default"] != "")
        ):
            return False
    return True


_JOB_TIMEOUTS = {
    "manifest": 15,
    "dispatch": 15,
    "request": 15,
    "receipt": 60,
    "verify-tagged-request": 15,
    "publish-tagged-pypi": 25,
}


def _job(
    jobs: dict[str, Any],
    name: str,
    *,
    needs: str | list[str] | None,
    condition: str | None,
    permissions: dict[str, str],
    steps: int,
    environment: dict[str, str] | None = None,
    outputs: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    job = jobs.get(name)
    keys = {"runs-on", "timeout-minutes", "permissions", "steps"}
    keys |= {
        key
        for key, value in (
            ("needs", needs),
            ("if", condition),
            ("environment", environment),
            ("outputs", outputs),
        )
        if value is not None
    }
    if (
        not isinstance(job, dict)
        or set(job) != keys
        or job.get("needs") != needs
        or job.get("if") != condition
        or job.get("permissions") != permissions
        or job.get("environment") != environment
        or job.get("outputs") != outputs
        or job.get("runs-on") != "ubuntu-24.04"
        or type(job.get("timeout-minutes")) is not int
        or job["timeout-minutes"] != _JOB_TIMEOUTS[name]
    ):
        raise ValueError(f"{name}: unexpected tagged job gate, scope or graph")
    sequence = job["steps"]
    if (
        not isinstance(sequence, list)
        or len(sequence) != steps
        or any(not isinstance(step, dict) for step in sequence)
    ):
        raise ValueError(f"{name}: unexpected tagged job steps or checkout")
    _action(sequence[0], _CHECKOUT, _CHECKOUT_STEP["with"])
    _action(sequence[1], _SETUP, _SETUP_STEP["with"])
    return sequence[2:]


_OWNER_PREFIX = (
    "set -euo pipefail\n"
    '[[ "$(git rev-parse HEAD)" == "$GITHUB_SHA" ]]\n'
    '[[ "$(gh api repos/oaslananka/kicad-mcp-pro/git/ref/heads/main --jq .object.sha)"'
    ' == "$GITHUB_SHA" ]]\n'
)
_OWNER_TAILS = {
    "manifest": (
        'pin="$(jq -er \'.manifestSha256 | select(test("^[0-9a-f]{64}$"))\' owner'
        '-phase.json)"\n'
        'printf \'pin=%s\\n\' "$pin" >> "$GITHUB_OUTPUT"\n'
    ),
    "dispatch": (
        "child=\"$(gh api -H 'X-GitHub-Api-Version: 2026-03-10' -X POST \\\n"
        "  repos/oaslananka/kicad-mcp-pro/actions/workflows/publish-python.yml/"
        "dispatches --input owner-phase.json |\n"
        '  jq -er \'.workflow_run_id | select(type == "number" and . > 0 and flo'
        "or == .) | tostring')\"\n"
        '[[ "$child" =~ ^[1-9][0-9]{0,14}$ && "$child" != "$GITHUB_RUN_ID" && "'
        '$child" != "$PRODUCER_RUN_ID" ]]\n'
        'printf \'child=%s\\n\' "$child" >> "$GITHUB_OUTPUT"\n'
    ),
    "request": "",
    "receipt": (
        "jq -e '.receiptArtifactVerified == true and .registryReceiptVerified ="
        "= true and .publicationAuthorized == false' owner-phase.json >/dev/nul"
        "l\n"
        "cat owner-phase.json\n"
    ),
}
_WORKER_VERIFY = (
    "set -euo pipefail\n"
    'test "$(git rev-parse HEAD)" = "$GITHUB_SHA"\n'
    "uv run --frozen --all-extras --group release python -m scripts.prepare"
    "_python_tagged_worker \\\n"
    "  verify --directory worker-private > worker-request-report.json\n"
    "jq -e '.approved == true and .publicationAuthorized == false' worker-r"
    "equest-report.json >/dev/null\n"
    "echo 'approved=true' >> \"$GITHUB_OUTPUT\"\n"
)
_WORKER_PREPARE = (
    "set -euo pipefail\n"
    'test "$(git rev-parse HEAD)" = "$GITHUB_SHA"\n'
    "uv run --frozen --all-extras --group release python -m scripts.prepare"
    "_python_tagged_worker \\\n"
    "  prepare --directory worker-private > worker-prepare-report.json\n"
    "count=\"$(jq -er '.count | select(. == 0 or . == 1 or . == 2)' worker-p"
    'repare-report.json)"\n'
    'artifact="$(jq -er \'.requestArtifactId | tostring | select(test("^[1-9'
    '][0-9]{0,14}$"))\' worker-prepare-report.json)"\n'
    'echo "count=$count" >> "$GITHUB_OUTPUT"\n'
    'echo "request-artifact-id=$artifact" >> "$GITHUB_OUTPUT"\n'
)
_WORKER_RECEIPT = (
    "set -euo pipefail\n"
    "uv run --frozen --all-extras --group release python -m scripts.check_p"
    "ython_registry_receipt \\\n"
    '  --from-event --artifact-id "$REQUEST_ARTIFACT_ID" --archive worker-p'
    "rivate/request.zip \\\n"
    "  --directory worker-private/dist > worker-private/python-worker-regis"
    "try-receipt.json\n"
)


def _owner_phase(phase: str) -> str:
    return (
        _OWNER_PREFIX
        + "uv run --locked --all-extras --group release python -m scripts.run_python_draft_owner "
        + f"{phase} --directory owner-private > owner-phase.json\n"
        + _OWNER_TAILS[phase]
    )


def require_runtime_environment(actual: object, expected: dict[str, str]) -> None:
    """Require the job-scoped GitHub expression, never a supplied credential.

    Other reviewed bindings cannot replace the credential binding, and the
    exact environment is checked without mutating the parsed workflow.
    """
    if not isinstance(actual, dict) or "GH_TOKEN" in expected:
        raise ValueError("unexpected tagged verification environment")
    remaining = dict(actual)
    runtime_expression = remaining.pop("GH_TOKEN", None)
    if runtime_expression != "${{ github.token }}" or remaining != expected:
        raise ValueError("unexpected tagged verification environment")


def _shell(
    step: dict[str, Any],
    command: str,
    *,
    env: dict[str, str] | None = None,
    step_id: str | None = None,
) -> None:
    require_runtime_environment(step.get("env"), env or {})
    keys = {"name", "env", "run"} | ({"id"} if step_id else set())
    run = step.get("run")
    if set(step) != keys or step.get("id") != step_id or run != command:
        raise ValueError("unexpected tagged verification command or environment")


def _action(
    step: dict[str, Any],
    action: str,
    options: dict[str, Any],
    *,
    condition: str | None = None,
    step_id: str | None = None,
) -> None:
    actual = {key: value for key, value in step.items() if key != "name"}
    ref = actual.pop("uses", None)
    if not isinstance(ref, str) or re.fullmatch(re.escape(action) + r"@[0-9a-f]{40}", ref) is None:
        raise ValueError("unexpected tagged action repository or unpinned revision")
    expected: dict[str, Any] = {"with": options}
    if condition:
        expected["if"] = condition
    if step_id:
        expected["id"] = step_id
    if actual != expected:
        raise ValueError("unexpected tagged action or artifact binding")


def _owner_manifest(jobs: dict[str, Any]) -> None:
    prepare, sign = _job(
        jobs,
        "manifest",
        needs=None,
        condition=_OWNER_GATE,
        permissions=_SIGN,
        steps=4,
        outputs={"pin": "${{ steps.prepare.outputs.pin }}"},
    )
    _shell(
        prepare,
        _owner_phase("manifest"),
        step_id="prepare",
    )
    _action(sign, _ATTEST, {"subject-path": "owner-private/request/python-worker-manifest.json"})


def _owner_dispatch(jobs: dict[str, Any]) -> None:
    (dispatch,) = _job(
        jobs,
        "dispatch",
        needs="manifest",
        condition=None,
        permissions={**_READ, "actions": "write"},
        steps=3,
        outputs={"child": "${{ steps.dispatch.outputs.child }}"},
    )
    _shell(
        dispatch,
        _owner_phase("dispatch"),
        env={"OWNER_MANIFEST_PIN": "${{ needs.manifest.outputs.pin }}"},
        step_id="dispatch",
    )


def _owner_request_and_receipt(jobs: dict[str, Any]) -> None:
    env = {
        "OWNER_MANIFEST_PIN": "${{ needs.manifest.outputs.pin }}",
        "WORKER_RUN_ID": "${{ needs.dispatch.outputs.child }}",
    }
    prepare, sign, store = _job(
        jobs,
        "request",
        needs=["manifest", "dispatch"],
        condition=None,
        permissions=_SIGN,
        steps=5,
        outputs={
            "artifact-id": "${{ steps.store.outputs.artifact-id }}",
            "digest": "${{ steps.store.outputs.artifact-digest }}",
        },
    )
    _shell(prepare, _owner_phase("request"), env=env)
    _action(sign, _ATTEST, {"subject-path": "owner-private/request/python-worker-dispatch.json"})
    _action(
        store,
        _STORE,
        {
            "name": (
                "${{ format('python-worker-request-{0}-{1}', "
                "github.run_attempt, needs.dispatch.outputs.child) }}"
            ),
            "path": "owner-private/request/*.json",
            "if-no-files-found": "error",
            "retention-days": 3,
        },
        step_id="store",
    )
    (receipt,) = _job(
        jobs,
        "receipt",
        needs=["manifest", "dispatch", "request"],
        condition=None,
        permissions=_READ,
        steps=3,
    )
    _shell(
        receipt,
        _owner_phase("receipt"),
        env={
            **env,
            "REQUEST_ARTIFACT_ID": "${{ needs.request.outputs.artifact-id }}",
            "REQUEST_ARCHIVE_PIN": "${{ needs.request.outputs.digest }}",
        },
    )


def _validate_owner(owner: dict[Any, Any]) -> None:
    events = _events(owner)
    jobs = owner.get("jobs")
    if (
        set(events) != {"workflow_dispatch"}
        or (set(owner) - {True, "on"}) != {"name", "permissions", "concurrency", "env", "jobs"}
        or owner.get("env")
        != {
            "SERVER_TAG": "${{ inputs.server_tag }}",
            "RELEASE_ID": "${{ inputs.draft_release_id }}",
            "PRODUCER_RUN_ID": "${{ inputs.producer_run_id }}",
            "PRODUCER_ATTEMPT": "${{ inputs.producer_attempt }}",
            "PRODUCER_ARTIFACT_ID": "${{ inputs.producer_artifact_id }}",
            "PRODUCER_ARCHIVE_PIN": "${{ inputs.producer_archive_sha256 }}",
        }
        or not _inputs_ok(events, _OWNER_FIELDS, required=True)
        or owner.get("permissions") != {"contents": "read"}
        or owner.get("concurrency") != _QUEUE
        or not isinstance(jobs, dict)
        or set(jobs) != {"manifest", "dispatch", "request", "receipt"}
    ):
        raise ValueError("unexpected tagged Python owner events, queue, inputs or jobs")
    _owner_manifest(jobs)
    _owner_dispatch(jobs)
    _owner_request_and_receipt(jobs)


def _validate_worker(worker: dict[Any, Any], *, draft: bool) -> None:
    events = _events(worker)
    jobs = worker.get("jobs")
    expected_events = {"workflow_dispatch"} if draft else {"workflow_dispatch", "release"}
    expected_jobs = (
        WORKER_JOBS
        if draft
        else WORKER_JOBS
        | {
            "build",
            "publish-pypi",
            "publish-testpypi",
        }
    )
    if (
        set(events) != expected_events
        or (set(worker) - {True, "on"}) != {"name", "permissions", "concurrency", "jobs"}
        or not _inputs_ok(events, _WORKER_FIELDS, required=draft)
        or worker.get("permissions") != {"contents": "read"}
        or worker.get("concurrency")
        != {
            "group": "publish-python-${{ github.ref }}",
            "cancel-in-progress": False,
        }
        or not isinstance(jobs, dict)
        or set(jobs) != expected_jobs
    ):
        raise ValueError("unexpected tagged Python worker events, selectors or legacy jobs")
    if not draft and events.get("release") != {"types": ["published"]}:
        raise ValueError("unexpected legacy Python release trigger")
    (verify,) = _job(
        jobs,
        "verify-tagged-request",
        needs=None,
        condition=_WORKER_GATE,
        permissions=_READ,
        steps=3,
        outputs={"approved": "${{ steps.request.outputs.approved }}"},
    )
    _shell(
        verify,
        _WORKER_VERIFY,
        step_id="request",
    )
    prepare, upload, receipt, sign, store = _job(
        jobs,
        "publish-tagged-pypi",
        needs="verify-tagged-request",
        condition=_WORKER_APPROVAL,
        permissions=_SIGN,
        steps=7,
        environment={
            "name": "pypi",
            "url": "https://pypi.org/p/kicad-mcp-pro",
        },
    )
    _shell(
        prepare,
        _WORKER_PREPARE,
        step_id="prepare-worker",
    )
    _action(
        upload,
        _PYPI,
        {"packages-dir": "worker-private/pending", "attestations": True},
        condition=(
            "steps.prepare-worker.outputs.count == '1' || steps.prepare-worker.outputs.count == '2'"
        ),
    )
    _shell(
        receipt,
        _WORKER_RECEIPT,
        env={
            "REQUEST_ARTIFACT_ID": "${{ steps.prepare-worker.outputs.request-artifact-id }}",
        },
    )
    _action(sign, _ATTEST, {"subject-path": "worker-private/python-worker-registry-receipt.json"})
    _action(
        store,
        _STORE,
        {
            "name": (
                "${{ format('python-worker-receipt-{0}-{1}', "
                "github.run_attempt, inputs.owner_run_id) }}"
            ),
            "path": "worker-private/python-worker-registry-receipt.json",
            "if-no-files-found": "error",
            "retention-days": 3,
        },
    )


def validate_tagged_python(
    owner: dict[Any, Any],
    worker: dict[Any, Any],
    *,
    draft: bool,
) -> list[str]:
    errors = []
    checks: tuple[tuple[str, Callable[[], None]], ...] = (
        (OWNER, lambda: _validate_owner(owner)),
        (WORKER, lambda: _validate_worker(worker, draft=draft)),
    )
    for filename, check in checks:
        try:
            check()
        except ValueError as exc:
            errors.append(f"{filename}: tagged Python: {exc}")
    return errors
