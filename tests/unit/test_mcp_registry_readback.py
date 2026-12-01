"""Exact installation-contract readback, not publication authorization."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from scripts import check_mcp_registry_readback as readback

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def manifest() -> dict:
    return json.loads((ROOT / "server.json").read_text(encoding="utf-8"))


@pytest.fixture
def registry_response(manifest: dict) -> dict:
    """Represent the observed official v0.1 projection, not the full input manifest."""
    server = copy.deepcopy(manifest)
    for field in ("license", "remotes", "_meta"):
        server.pop(field, None)
    for package in server["packages"]:
        if package["registryType"] == "oci":
            del package["image"]
            del package["registry"]
        for field in ("packageArguments", "runtimeArguments", "environmentVariables"):
            for item in package.get(field, []):
                if item.get("isRequired") is False:
                    del item["isRequired"]
    return {
        "server": server,
        "_meta": {"io.modelcontextprotocol.registry/official": {"status": "active"}},
    }


def test_active_exact_package_contract_without_legacy_fields(manifest, registry_response) -> None:
    result = readback.verify_installation_contract(manifest, registry_response)
    assert result["packageReadbackVerified"] is True
    assert result["publicationAuthorized"] is False
    assert result["version"] == manifest["version"]
    assert result["packageCount"] == 3


def test_reject_matching_but_stale_python_package_version(manifest, registry_response) -> None:
    manifest["packages"][0]["version"] = "0.0.1"
    registry_response["server"]["packages"][0]["version"] = "0.0.1"
    with pytest.raises(ValueError, match="release package identities"):
        readback.verify_installation_contract(manifest, registry_response)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("name", "io.github.other/kicad-mcp-pro"),
        ("version", "0.0.1"),
        ("repository", {"url": "https://github.com/other/kicad-mcp-pro"}),
    ],
)
def test_registry_identity_must_match(manifest, registry_response, field, value) -> None:
    registry_response["server"][field] = value
    with pytest.raises(ValueError, match=f"registry {field} differs"):
        readback.verify_installation_contract(manifest, registry_response)


@pytest.mark.parametrize("status", ["deprecated", "deleted", "pending", None, True])
def test_registry_record_must_be_active(manifest, registry_response, status) -> None:
    registry_response["_meta"]["io.modelcontextprotocol.registry/official"]["status"] = status
    with pytest.raises(ValueError, match="not active"):
        readback.verify_installation_contract(manifest, registry_response)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("identifier", "another-package"),
        ("registryBaseUrl", "https://example.test"),
        ("version", "0.0.1"),
        ("transport", {"type": "streamable-http"}),
        ("runtimeHint", "another-executable"),
    ],
)
def test_registry_installation_drift_is_rejected(manifest, registry_response, field, value) -> None:
    registry_response["server"]["packages"][0][field] = value
    with pytest.raises(ValueError, match="installation contract differs"):
        readback.verify_installation_contract(manifest, registry_response)


@pytest.mark.parametrize("value", [True, 0, "false", None])
def test_optional_argument_normalization_is_strict(manifest, registry_response, value) -> None:
    registry_response["server"]["packages"][0]["packageArguments"][0]["isRequired"] = value
    with pytest.raises(ValueError, match="installation contract differs"):
        readback.verify_installation_contract(manifest, registry_response)


def test_registry_cannot_omit_required_argument(manifest, registry_response) -> None:
    manifest["packages"][0]["packageArguments"][0]["isRequired"] = True
    with pytest.raises(ValueError, match="installation contract differs"):
        readback.verify_installation_contract(manifest, registry_response)


def test_unexpected_legacy_oci_image_rejected(manifest, registry_response) -> None:
    registry_response["server"]["packages"][2]["image"] = "ghcr.io/other/other"
    with pytest.raises(ValueError, match="unexpected legacy OCI field"):
        readback.verify_installation_contract(manifest, registry_response)


@pytest.mark.parametrize("count", [0, 2, 4])
def test_registry_package_inventory_must_be_complete(manifest, registry_response, count) -> None:
    packages = registry_response["server"]["packages"]
    registry_response["server"]["packages"] = (packages + packages)[:count]
    with pytest.raises(ValueError, match="exactly three"):
        readback.verify_installation_contract(manifest, registry_response)


def test_registry_duplicate_family_rejected(manifest, registry_response) -> None:
    packages = registry_response["server"]["packages"]
    packages[1] = packages[0]
    with pytest.raises(ValueError, match="installation contract differs"):
        readback.verify_installation_contract(manifest, registry_response)


@pytest.mark.parametrize("version", ["latest", "../4.26.0", "4.26.0?x=y", "4.26.0/extra"])
def test_fetch_rejects_nonrelease_versions_before_network(monkeypatch, version) -> None:
    def unexpected_pool(**kwargs: object) -> None:
        pytest.fail("invalid version must never reach the network")

    monkeypatch.setattr(readback.urllib3, "PoolManager", unexpected_pool)
    with pytest.raises(ValueError, match="stable release version"):
        readback.fetch_release(version)


class FakeResponse:
    def __init__(
        self,
        payload: bytes,
        status: int = 200,
        encoding: str = "identity",
        media: str = "application/json",
    ) -> None:
        self.payload = payload
        self.status = status
        self.headers = {"Content-Encoding": encoding, "Content-Type": media}

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *_args: object) -> None:
        pass

    def read(self, size: int) -> bytes:
        assert size == 1024 * 1024 + 1
        return self.payload[:size]


class FakePool:
    def __init__(self, response: FakeResponse) -> None:
        self.response = response
        self.cleared = False

    def request(self, method: str, url: str, **kwargs: object) -> FakeResponse:
        assert method == "GET"
        assert url == (
            "https://registry.modelcontextprotocol.io/v0.1/servers/"
            "io.github.oaslananka%2Fkicad-mcp-pro/versions/4.26.0"
        )
        assert kwargs == {
            "headers": {"Accept": "application/json", "Accept-Encoding": "identity"},
            "preload_content": False,
            "redirect": False,
            "retries": False,
            "decode_content": False,
        }
        return self.response

    def clear(self) -> None:
        self.cleared = True


def install_pool(monkeypatch, response: FakeResponse) -> FakePool:
    pool = FakePool(response)

    def create_pool(**kwargs: object) -> FakePool:
        assert kwargs == {"cert_reqs": "CERT_REQUIRED", "timeout": 15.0}
        return pool

    monkeypatch.setattr(readback.urllib3, "PoolManager", create_pool)
    return pool


def test_fetch_exact_registry_resource(monkeypatch) -> None:
    pool = install_pool(monkeypatch, FakeResponse(b'{"server":{}}'))
    assert readback.fetch_release("4.26.0") == {"server": {}}
    assert pool.cleared


@pytest.mark.parametrize(
    ("payload", "status", "encoding", "message"),
    [
        (b"{}", 302, "identity", "HTTP 302"),
        (b"{}", 404, "identity", "HTTP 404"),
        (b"{}", 200, "gzip", "content encoding"),
        (b"x" * (1024 * 1024 + 1), 200, "identity", "size limit"),
        (b'{"server":{},"server":{}}', 200, "identity", "invalid registry JSON"),
        (b'{"version":NaN}', 200, "identity", "invalid registry JSON"),
        (b"[]", 200, "identity", "invalid registry response"),
        (b"{", 200, "identity", "invalid registry JSON"),
    ],
)
def test_fetch_fails_closed(monkeypatch, payload, status, encoding, message) -> None:
    pool = install_pool(monkeypatch, FakeResponse(payload, status, encoding))
    with pytest.raises(ValueError, match=message):
        readback.fetch_release("4.26.0")
    assert pool.cleared


def test_cli_reports_readback_not_publication(monkeypatch, capsys, registry_response) -> None:
    monkeypatch.setattr(readback, "fetch_release", lambda _version: registry_response)
    assert readback.main(["--manifest", str(ROOT / "server.json")]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["packageReadbackVerified"] is True
    assert result["publicationAuthorized"] is False


def test_cli_rejects_bad_registry_response(monkeypatch, capsys) -> None:
    monkeypatch.setattr(readback, "fetch_release", lambda _version: {})
    assert readback.main(["--manifest", str(ROOT / "server.json")]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "readback failed" in captured.err


_MISSING = b'{"title":"Not Found","status":404,"detail":"Server not found"}'


@pytest.mark.parametrize(
    ("payload", "status", "media", "encoding"),
    [
        (_MISSING, 404, "application/problem+json", "identity"),
        (_MISSING, 404, "application/json", "identity"),
        (_MISSING, 403, "application/problem+json", "identity"),
        (_MISSING, 302, "application/problem+json", "identity"),
        (_MISSING, 404, "application/problem+json", "gzip"),
        (b"{}", 404, "application/problem+json", "identity"),
        (
            b'{"title":"Not Found","status":404,"detail":"Other"}',
            404,
            "application/problem+json",
            "identity",
        ),
    ],
)
def test_before_publish_requires_explicit_missing_record(
    monkeypatch, manifest, payload, status, media, encoding
) -> None:
    pool = install_pool(monkeypatch, FakeResponse(payload, status, encoding, media))
    if (payload, status, media, encoding) == (
        _MISSING,
        404,
        "application/problem+json",
        "identity",
    ):
        assert readback.before_publish(manifest) == "missing"
        with pytest.raises(ValueError, match="HTTP 404"):
            readback.fetch_release("4.26.0")
    else:
        with pytest.raises(ValueError):
            readback.before_publish(manifest)
    assert pool.cleared


def test_before_publish_matching_record_is_noop(monkeypatch, manifest, registry_response) -> None:
    monkeypatch.setattr(readback, "fetch_release", lambda _version: registry_response)
    assert readback.before_publish(manifest) == "matched"
    registry_response["server"]["packages"][0]["identifier"] = "different"
    with pytest.raises(ValueError, match="installation contract differs"):
        readback.before_publish(manifest)
