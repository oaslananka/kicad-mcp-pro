"""Native bounded read-only npm registry evidence; no executable dependency."""

from __future__ import annotations

import base64
import hashlib
import json

import pytest

from scripts import check_npm_registry_receipt as receipt

VERSION = "4.26.0"
PACKAGE = f"kicad-mcp-pro-{VERSION}.tgz"
URL = f"https://registry.npmjs.org/kicad-mcp-pro/-/{PACKAGE}"
PAYLOAD = b"sample signed tarball"
SHA = hashlib.sha256(PAYLOAD).hexdigest()


def metadata() -> dict:
    return {
        "name": "kicad-mcp-pro",
        "version": VERSION,
        "dist": {
            "tarball": URL,
            "integrity": "sha512-"
            + base64.b64encode(hashlib.sha512(PAYLOAD).digest()).decode("ascii"),
        },
    }


@pytest.mark.parametrize(
    "fault", [None, "name", "version", "url", "integrity", "bytes", "duplicate", "missing"]
)
def test_exact_registry_receipt(monkeypatch: pytest.MonkeyPatch, fault: str | None) -> None:
    meta = metadata()
    if fault in {"name", "version"}:
        meta[fault] = "different"
    if fault == "url":
        meta["dist"]["tarball"] = "https://example.invalid/other.tgz"
    if fault == "integrity":
        meta["dist"]["integrity"] = "sha512-invalid"
    raw = json.dumps(meta).encode()
    if fault == "duplicate":
        raw = b'{"name":"other",' + raw[1:]
    calls = []

    def fetch(version: str, *, tarball: bool, kind: str) -> bytes:
        assert version == VERSION and kind == "npm"
        calls.append(tarball)
        if fault == "missing":
            raise ValueError("npm registry HTTP 404")
        return (b"different" if fault == "bytes" else PAYLOAD) if tarball else raw

    monkeypatch.setattr(receipt, "_fetch", fetch)
    if fault is not None:
        with pytest.raises(ValueError):
            receipt.read_npm_receipt(VERSION, SHA)
    else:
        assert json.loads(receipt.read_npm_receipt(VERSION, SHA)) == {
            "package": "kicad-mcp-pro",
            "version": VERSION,
            "tarball": URL,
            "sha256": SHA,
        }
        assert calls == [False, True]


@pytest.mark.parametrize(
    "version",
    [
        "latest",
        "../4.26.0",
        "04.26.0",
        "4.26.0?x=y",
        "4.26.0/extra",
        "9" * 33,
        "4.2\u0666.0",
        "4.26.1\uff12",
        "1\u0662.0.0",
    ],
)
def test_bad_version_before_network(monkeypatch: pytest.MonkeyPatch, version: str) -> None:
    monkeypatch.setattr(receipt, "_fetch", lambda *args, **kwargs: pytest.fail("network forbidden"))
    with pytest.raises(ValueError):
        receipt.read_npm_receipt(version, SHA)


class Response:
    def __init__(self, status: int, encoding: str, payload: bytes) -> None:
        self.status = status
        self.headers = {"Content-Encoding": encoding}
        self.payload = payload

    def __enter__(self) -> Response:
        return self

    def __exit__(self, *_args: object) -> None:
        pass

    def read(self, size: int) -> bytes:
        assert size in {receipt._MAX_METADATA + 1, receipt._MAX_TARBALL + 1}
        return self.payload[:size]


class Pool:
    def __init__(self, response: Response, *, tarball: bool, kind: str) -> None:
        self.response = response
        self.kind = kind
        self.tarball = tarball
        self.closed = False

    def request(self, method: str, path: str, **kwargs: object) -> Response:
        assert method == "GET"
        expected = {
            ("npm", True): f"/kicad-mcp-pro/-/{PACKAGE}",
            ("npm", False): f"/kicad-mcp-pro/{VERSION}",
            (
                "schemas",
                True,
            ): f"/@oaslananka/kicad-protocol-schemas/-/kicad-protocol-schemas-{VERSION}.tgz",
            ("schemas", False): f"/@oaslananka%2fkicad-protocol-schemas/{VERSION}",
        }
        assert path == expected[self.kind, self.tarball]
        assert kwargs == {
            "headers": {"Accept-Encoding": "identity"},
            "preload_content": False,
            "redirect": False,
            "retries": False,
            "decode_content": False,
        }
        return self.response

    def close(self) -> None:
        self.closed = True


@pytest.mark.parametrize("kind", ["npm", "schemas"])
@pytest.mark.parametrize("tarball", [False, True])
@pytest.mark.parametrize("fault", [None, "redirect", "missing", "encoding", "oversize"])
def test_fixed_https_transport(
    monkeypatch: pytest.MonkeyPatch, tarball: bool, fault: str | None, kind: str
) -> None:
    limit = receipt._MAX_TARBALL if tarball else receipt._MAX_METADATA
    payload = b"x" * (limit + 1) if fault == "oversize" else PAYLOAD
    pool = Pool(
        Response(
            302 if fault == "redirect" else 404 if fault == "missing" else 200,
            "gzip" if fault == "encoding" else "identity",
            payload,
        ),
        tarball=tarball,
        kind=kind,
    )

    def connect(host: str, **kwargs: object) -> Pool:
        assert host == "registry.npmjs.org"
        assert kwargs["port"] == 443
        assert kwargs["cert_reqs"] == "CERT_REQUIRED"
        assert isinstance(kwargs["timeout"], receipt.urllib3.Timeout)
        return pool

    monkeypatch.setattr(receipt.urllib3, "HTTPSConnectionPool", connect)
    if fault is not None:
        with pytest.raises(ValueError):
            receipt._fetch(VERSION, tarball=tarball, kind=kind)
    else:
        assert receipt._fetch(VERSION, tarball=tarball, kind=kind) == PAYLOAD
    assert pool.closed


@pytest.mark.parametrize("fault", [None, "name", "url", "integrity", "bytes", "missing"])
def test_scoped_schema_registry_receipt(monkeypatch: pytest.MonkeyPatch, fault: str | None) -> None:
    package = "@oaslananka/kicad-protocol-schemas"
    url = "https://registry.npmjs.org/@oaslananka/kicad-protocol-schemas/-/kicad-protocol-schemas-4.26.0.tgz"
    meta = metadata()
    meta["name"] = "kicad-mcp-pro" if fault == "name" else package
    meta["dist"]["tarball"] = URL if fault == "url" else url
    if fault == "integrity":
        meta["dist"]["integrity"] = (
            "sha512-" + base64.b64encode(hashlib.sha512(b"other").digest()).decode()
        )
    calls = []

    def fetch(version: str, *, tarball: bool, kind: str) -> bytes:
        assert version == VERSION and kind == "schemas"
        calls.append(tarball)
        if fault == "missing":
            raise ValueError("npm registry HTTP 404")
        return (
            (b"different" if fault == "bytes" else PAYLOAD)
            if tarball
            else json.dumps(meta).encode()
        )

    monkeypatch.setattr(receipt, "_fetch", fetch)
    if fault:
        with pytest.raises(ValueError):
            receipt.read_npm_receipt(VERSION, SHA, kind="schemas")
    else:
        assert json.loads(receipt.read_npm_receipt(VERSION, SHA, kind="schemas")) == {
            "package": package,
            "version": VERSION,
            "tarball": url,
            "sha256": SHA,
        }
        assert calls == [False, True]


def test_unknown_package_family_before_network(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(receipt, "_fetch", lambda *args, **kwargs: pytest.fail("network forbidden"))
    with pytest.raises(ValueError):
        receipt.read_npm_receipt(VERSION, SHA, kind="../other")
