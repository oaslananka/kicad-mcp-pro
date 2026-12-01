"""Check an exact public GHCR release tag against a scanned/signed OCI index digest.

A before-promotion check accepts only the same digest or explicit MANIFEST_UNKNOWN.
An after-promotion check requires the exact digest. This is not an atomic tag lock,
cryptographic signature verification, or publication authority.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from typing import Any, NoReturn

import urllib3

_HOST = "ghcr.io"
_INDEX = "application/vnd.oci.image.index.v1+json"
_VERSION = re.compile(r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)", re.ASCII)
_DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
_PULL_AUTH_ENDPOINT = "/token?service=ghcr.io&scope=repository%3Aoaslananka%2Fkicad-mcp-pro%3Apull"
_MANIFEST_PATH = "/v2/oaslananka/kicad-mcp-pro/manifests/"


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    value = dict(pairs)
    if len(value) != len(pairs):
        raise ValueError("duplicate GHCR JSON key")
    return value


def _reject_constant(_value: str) -> NoReturn:
    raise ValueError("invalid GHCR JSON constant")


def _object(raw: bytes) -> dict[str, Any]:
    try:
        value = json.loads(raw, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    except (ValueError, RecursionError) as exc:
        raise ValueError("invalid GHCR JSON") from exc
    if not isinstance(value, dict):
        raise ValueError("expected GHCR JSON object")
    return value


def _read(
    pool: urllib3.HTTPSConnectionPool, path: str, *, limit: int, headers: dict[str, str]
) -> tuple[int, str, str, bytes]:
    with pool.request(
        "GET",
        path,
        headers={"Accept-Encoding": "identity", **headers},
        preload_content=False,
        redirect=False,
        retries=False,
        decode_content=False,
    ) as response:
        if response.headers.get("Content-Encoding", "identity").lower() != "identity":
            raise ValueError("unexpected GHCR content encoding")
        raw = response.read(limit + 1)
        if len(raw) > limit:
            raise ValueError("GHCR response exceeds size limit")
        return (
            response.status,
            response.headers.get("Content-Type", ""),
            response.headers.get("Docker-Content-Digest", ""),
            raw,
        )


def _pull_token(pool: urllib3.HTTPSConnectionPool) -> str:
    status, _, _, raw = _read(
        pool, _PULL_AUTH_ENDPOINT, limit=65536, headers={"Accept": "application/json"}
    )
    if status != 200:
        raise ValueError(f"GHCR pull authorization HTTP {status}")
    token = _object(raw).get("token")
    if not isinstance(token, str) or re.fullmatch(r"[A-Za-z0-9._~+/=-]+", token) is None:
        raise ValueError("invalid GHCR pull authorization response")
    return token


def _manifest_unknown(raw: bytes) -> bool:
    errors = _object(raw).get("errors")
    return (
        isinstance(errors, list)
        and len(errors) == 1
        and isinstance(errors[0], dict)
        and errors[0].get("code") == "MANIFEST_UNKNOWN"
    )


def _check_response(
    status: int, media_type: str, header: str, raw: bytes, *, expected: str, phase: str
) -> str:
    if phase == "before" and status == 404 and _manifest_unknown(raw):
        return "missing"
    if status != 200:
        raise ValueError(f"GHCR tag readback HTTP {status}")
    actual = "sha256:" + hashlib.sha256(raw).hexdigest()
    if header != actual or actual != expected:
        raise ValueError("GHCR tag digest differs from the approved image index")
    if media_type.split(";", 1)[0].strip() != _INDEX:
        raise ValueError("GHCR tag is not an OCI image index")
    index = _object(raw)
    if (
        index.get("schemaVersion") != 2
        or index.get("mediaType") != _INDEX
        or not isinstance(index.get("manifests"), list)
        or not index["manifests"]
    ):
        raise ValueError("invalid OCI image index")
    return "matched"


def check_tag(tag: str, expected: str, *, phase: str) -> str:
    """Read only the approved public repository; missing is never inferred from transport errors."""
    if (
        phase not in {"before", "after"}
        or _DIGEST.fullmatch(expected) is None
        or not (len(tag) <= 32 and _VERSION.fullmatch(tag) or phase == "after" and tag == "latest")
    ):
        raise ValueError("invalid OCI release tag or digest")
    pool = urllib3.HTTPSConnectionPool(
        _HOST,
        port=443,
        cert_reqs="CERT_REQUIRED",
        timeout=urllib3.Timeout(connect=10, read=15, total=30),
    )
    try:
        token = _pull_token(pool)
        response = _read(
            pool,
            _MANIFEST_PATH + tag,
            limit=4 * 1024 * 1024,
            headers={"Authorization": f"Bearer {token}", "Accept": _INDEX},
        )
    except urllib3.exceptions.HTTPError:
        raise ValueError("GHCR read-only transport failed") from None
    finally:
        pool.close()
    return _check_response(*response, expected=expected, phase=phase)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", required=True)
    parser.add_argument("--digest", required=True)
    parser.add_argument("--phase", choices=("before", "after"), required=True)
    args = parser.parse_args()
    try:
        print(check_tag(args.tag, args.digest, phase=args.phase))
    except (ValueError, OSError) as exc:
        print(f"OCI release tag denied: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
