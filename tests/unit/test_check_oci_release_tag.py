"""Exact fixed-host OCI index readback, before and after promotion."""

from __future__ import annotations

import hashlib

import pytest

from scripts import check_oci_release_tag as module

RAW = b'{"schemaVersion":2,"mediaType":"application/vnd.oci.image.index.v1+json","manifests":[{}]}'
PIN = "sha256:" + hashlib.sha256(RAW).hexdigest()


@pytest.mark.parametrize("phase", ["before", "after"])
@pytest.mark.parametrize(
    "fault",
    [
        None,
        "missing",
        "wrong_digest",
        "header",
        "denied",
        "redirect",
        "unknown404",
        "encoding",
        "media",
        "oversize",
    ],
)
def test_exact_index(monkeypatch: pytest.MonkeyPatch, phase: str, fault: str | None) -> None:
    calls = []

    class Response:
        def __init__(self, *, token: bool) -> None:
            self.status = (
                200
                if token
                else {"missing": 404, "unknown404": 404, "denied": 403, "redirect": 302}.get(
                    fault, 200
                )
            )
            self.headers = {
                "Content-Type": "application/json"
                if token or fault == "media"
                else "application/vnd.oci.image.index.v1+json",
                "Docker-Content-Digest": "sha256:" + "0" * 64 if fault == "header" else PIN,
                "Content-Encoding": "gzip" if not token and fault == "encoding" else "identity",
            }
            self.raw = (
                b'{"token":"fixture-token"}'
                if token
                else {
                    "missing": b'{"errors":[{"code":"MANIFEST_UNKNOWN"}]}',
                    "unknown404": b'{"errors":[{"code":"NAME_UNKNOWN"}]}',
                    "oversize": b"x" * (4 * 1024 * 1024 + 1),
                }.get(fault, RAW)
            )

        def __enter__(self) -> Response:
            return self

        def __exit__(self, *_args: object) -> None:
            pass

        def read(self, size: int) -> bytes:
            return self.raw[:size]

    class Pool:
        def request(self, method: str, path: str, **kw: object) -> Response:
            assert method == "GET"
            assert kw["redirect"] is False and kw["retries"] is False
            assert kw["preload_content"] is False and kw["decode_content"] is False
            assert kw["headers"]["Accept-Encoding"] == "identity"
            calls.append(path)
            if len(calls) == 1:
                assert (
                    path
                    == "/token?service=ghcr.io&scope=repository%3Aoaslananka%2Fkicad-mcp-pro%3Apull"
                )
                assert "Authorization" not in kw["headers"]
            else:
                assert path == "/v2/oaslananka/kicad-mcp-pro/manifests/4.26.0"
                assert kw["headers"]["Authorization"] == "Bearer fixture-token"
            return Response(token=len(calls) == 1)

        def close(self) -> None:
            calls.append("closed")

    def connect(host: str, **kw: object) -> Pool:
        assert host == "ghcr.io" and kw["port"] == 443 and kw["cert_reqs"] == "CERT_REQUIRED"
        return Pool()

    monkeypatch.setattr(module.urllib3, "HTTPSConnectionPool", connect)
    expected = "sha256:" + "a" * 64 if fault == "wrong_digest" else PIN
    if fault is None or (fault == "missing" and phase == "before"):
        assert module.check_tag("4.26.0", expected, phase=phase) == (
            "missing" if fault else "matched"
        )
    else:
        with pytest.raises(ValueError):
            module.check_tag("4.26.0", expected, phase=phase)
    assert calls[-1] == "closed"


@pytest.mark.parametrize(
    ("tag", "pin", "phase"),
    [
        ("latest", PIN, "before"),
        ("04.26.0", PIN, "before"),
        ("4.26.0/other", PIN, "after"),
        ("4.26.0", "sha256:bad", "after"),
        ("4.26.0", PIN, "unknown"),
    ],
)
def test_invalid_identity_before_network(
    monkeypatch: pytest.MonkeyPatch, tag: str, pin: str, phase: str
) -> None:
    monkeypatch.setattr(
        module.urllib3, "HTTPSConnectionPool", lambda *a, **k: pytest.fail("network forbidden")
    )
    with pytest.raises(ValueError):
        module.check_tag(tag, pin, phase=phase)
