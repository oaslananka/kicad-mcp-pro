"""Read-only npm family registry evidence bound to the signed package digest."""

from __future__ import annotations

import base64
import hashlib
import json
import re
from typing import Any, NoReturn

import urllib3

_PACKAGES = {"npm": "kicad-mcp-pro", "schemas": "@oaslananka/kicad-protocol-schemas"}
_HOST = "registry.npmjs.org"
_VERSION = re.compile(r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)", re.ASCII)
_MAX_METADATA = 4 * 1024 * 1024
_MAX_TARBALL = 32 * 1024 * 1024


def _require_version(version: str) -> None:
    if len(version) > 32 or _VERSION.fullmatch(version) is None:
        raise ValueError("expected exact stable npm release version")


def _package(kind: str) -> str:
    package = _PACKAGES.get(kind)
    if package is None:
        raise ValueError("unapproved npm registry family")
    return package


def _tarball_path(package: str, version: str) -> str:
    return f"/{package}/-/{package.rsplit('/', 1)[-1]}-{version}.tgz"


def _fetch(version: str, *, tarball: bool, kind: str = "npm") -> bytes:
    _require_version(version)
    package = _package(kind)
    path = (
        _tarball_path(package, version) if tarball else f"/{package.replace('/', '%2f')}/{version}"
    )
    limit = _MAX_TARBALL if tarball else _MAX_METADATA
    pool = urllib3.HTTPSConnectionPool(
        _HOST,
        port=443,
        cert_reqs="CERT_REQUIRED",
        timeout=urllib3.Timeout(connect=10, read=15, total=30),
    )
    try:
        with pool.request(
            "GET",
            path,
            headers={"Accept-Encoding": "identity"},
            preload_content=False,
            redirect=False,
            retries=False,
            decode_content=False,
        ) as response:
            if response.status != 200:
                raise ValueError(f"npm registry HTTP {response.status}")
            if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                raise ValueError("unexpected npm registry content encoding")
            raw = response.read(limit + 1)
    except urllib3.exceptions.HTTPError as exc:
        raise ValueError("npm registry transport failed") from exc
    finally:
        pool.close()
    if len(raw) > limit:
        raise ValueError("npm registry response exceeds size limit")
    return raw


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate npm registry JSON key")
    return result


def _reject_constant(value: str) -> NoReturn:
    raise ValueError(f"invalid npm registry JSON constant: {value}")


def _metadata_integrity(raw: bytes, *, package: str, version: str, url: str) -> str:
    try:
        metadata = json.loads(
            raw, object_pairs_hook=_unique_object, parse_constant=_reject_constant
        )
    except (ValueError, RecursionError) as exc:
        raise ValueError("invalid npm registry metadata") from exc
    if (
        not isinstance(metadata, dict)
        or metadata.get("name") != package
        or metadata.get("version") != version
    ):
        raise ValueError("npm registry package identity mismatch")
    dist = metadata.get("dist")
    if not isinstance(dist, dict) or dist.get("tarball") != url:
        raise ValueError("npm registry tarball identity mismatch")
    integrity = dist.get("integrity")
    if (
        not isinstance(integrity, str)
        or re.fullmatch(r"sha512-[A-Za-z0-9+/]{86}==", integrity) is None
    ):
        raise ValueError("invalid npm registry SHA-512 integrity")
    return integrity


def read_npm_receipt(version: str, expected_sha256: str, *, kind: str = "npm") -> bytes:
    """Verify exact official version and bytes, never follow metadata URLs."""
    _require_version(version)
    if re.fullmatch(r"[0-9a-f]{64}", expected_sha256) is None:
        raise ValueError("expected signed npm SHA-256 digest")
    package = _package(kind)
    url = f"https://{_HOST}{_tarball_path(package, version)}"
    integrity = _metadata_integrity(
        _fetch(version, tarball=False, kind=kind), package=package, version=version, url=url
    )
    raw = _fetch(version, tarball=True, kind=kind)
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("published npm tarball SHA-256 mismatch")
    actual = "sha512-" + base64.b64encode(hashlib.sha512(raw).digest()).decode("ascii")
    if actual != integrity:
        raise ValueError("published npm tarball SHA-512 integrity mismatch")
    return (
        json.dumps(
            {"package": package, "version": version, "tarball": url, "sha256": expected_sha256},
            indent=2,
        )
        + "\n"
    ).encode()
