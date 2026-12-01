"""Read-only official MCP Registry installation-contract check for #1179.

A matching record proves discovery metadata, not artifact provenance, registry
writer identity, or authority to publish a release.
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from pathlib import Path
from typing import Any, NoReturn
from urllib.parse import quote

import urllib3

from scripts.validate_mcp_manifest import (
    DEFAULT_MANIFEST,
    ManifestValidationError,
    validate_manifest,
    validate_manifest_file,
)

_NAME = "io.github.oaslananka/kicad-mcp-pro"
_IMAGE = "ghcr.io/oaslananka/kicad-mcp-pro"
_REPOSITORY = "https://github.com/oaslananka/kicad-mcp-pro"
_OFFICIAL_META = "io.modelcontextprotocol.registry/official"
_REGISTRY = "https://registry.modelcontextprotocol.io/v0.1/servers"
_VERSION = re.compile(r"\d+\.\d+\.\d+", re.ASCII)
_MAX_BYTES = 1024 * 1024
_ARGUMENT_FIELDS = ("packageArguments", "runtimeArguments", "environmentVariables")


def _release_version(manifest: dict[str, Any]) -> str:
    errors = validate_manifest(manifest)
    if errors:
        raise ManifestValidationError(errors)
    version = manifest.get("version")
    if (
        manifest.get("name") != _NAME
        or not isinstance(version, str)
        or len(version) > 32
        or not _VERSION.fullmatch(version)
    ):
        raise ValueError("expected the canonical stable server release")
    repository = manifest.get("repository")
    if (
        not isinstance(repository, dict)
        or repository.get("url") != _REPOSITORY
        or repository.get("source") != "github"
    ):
        raise ValueError("expected canonical source repository")
    _verify_release_packages(manifest.get("packages"), version)
    return version


def _verify_release_packages(packages: object, version: str) -> None:
    expected = {
        "pypi": ("kicad-mcp-pro", version, "https://pypi.org"),
        "npm": ("kicad-mcp-pro", version, "https://registry.npmjs.org"),
        "oci": (f"{_IMAGE}:{version}", None, None),
    }
    for package in _package_projection(packages):
        kind = package.get("registryType")
        if not isinstance(kind, str) or kind not in expected:
            raise ValueError("unexpected release package identities")
        identity = (
            package.get("identifier"),
            package.get("version"),
            package.get("registryBaseUrl"),
        )
        if identity != expected.pop(kind):
            raise ValueError("unexpected release package identities")
    if expected:
        raise ValueError("missing release package identities")


def _normalize_oci(package: dict[str, Any]) -> None:
    if package.get("registryType") != "oci":
        return
    for field, value in (("image", _IMAGE), ("registry", "container")):
        if field in package:
            if package[field] != value:
                raise ValueError("unexpected legacy OCI field")
            del package[field]


def _normalize_arguments(package: dict[str, Any]) -> None:
    for field in _ARGUMENT_FIELDS:
        entries = package.get(field, [])
        if not isinstance(entries, list):
            raise ValueError("invalid registry argument list")
        for item in entries:
            if not isinstance(item, dict):
                raise ValueError("invalid registry argument")
            if item.get("isRequired") is False:
                del item["isRequired"]


def _package_projection(packages: object) -> list[dict[str, Any]]:
    """Normalize only the observed v0.1 optional and legacy field omissions."""
    if not isinstance(packages, list) or len(packages) != 3:
        raise ValueError("expected exactly three published packages")
    result = copy.deepcopy(packages)
    for package in result:
        if not isinstance(package, dict):
            raise ValueError("invalid registry package")
        _normalize_oci(package)
        _normalize_arguments(package)
    return result


def _canonical(value: object) -> str:
    """Keep JSON boolean and numeric values distinct when comparing."""
    return json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))


def verify_installation_contract(
    manifest: dict[str, Any], response: dict[str, Any]
) -> dict[str, Any]:
    """Check the active exact-version discovery record against reviewed metadata."""
    version = _release_version(manifest)
    if not isinstance(response, dict):
        raise ValueError("invalid registry response")
    server = response.get("server")
    meta = response.get("_meta")
    official = meta.get(_OFFICIAL_META) if isinstance(meta, dict) else None
    if not isinstance(server, dict) or not isinstance(official, dict):
        raise ValueError("missing registry server or status")
    if official.get("status") != "active":
        raise ValueError("registry version is not active")
    for field in ("name", "version", "repository"):
        if _canonical(server.get(field)) != _canonical(manifest.get(field)):
            raise ValueError(f"registry {field} differs from the reviewed manifest")
    expected = _package_projection(manifest.get("packages"))
    actual = _package_projection(server.get("packages"))
    if _canonical(expected) != _canonical(actual):
        raise ValueError("registry package installation contract differs")
    return {
        "serverName": _NAME,
        "version": version,
        "packageCount": len(actual),
        "packageReadbackVerified": True,
        "publicationAuthorized": False,
    }


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate registry JSON key")
        result[key] = value
    return result


def _reject_constant(value: str) -> NoReturn:
    raise ValueError(f"invalid JSON constant: {value}")


class RegistryVersionMissingError(ValueError):
    """The official exact-version resource explicitly reported absence."""


def _decode_response(raw: bytes) -> dict[str, Any]:
    if len(raw) > _MAX_BYTES:
        raise ValueError("registry JSON exceeds size limit")
    try:
        result = json.loads(raw, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    except (ValueError, RecursionError) as exc:
        raise ValueError("invalid registry JSON") from exc
    if not isinstance(result, dict):
        raise ValueError("invalid registry response")
    return result


def _require_success(status: int, media: str, raw: bytes) -> None:
    if status == 404 and media.split(";", 1)[0].strip() == "application/problem+json":
        problem = _decode_response(raw)
        if _canonical(problem) == _canonical(
            {"title": "Not Found", "status": 404, "detail": "Server not found"}
        ):
            raise RegistryVersionMissingError(
                "registry readback returned HTTP 404: Server not found"
            )
    if status != 200:
        raise ValueError(f"registry readback returned HTTP {status}")


def fetch_release(version: str) -> dict[str, Any]:
    """Fetch only the canonical official registry exact-version resource."""
    if len(version) > 32 or not _VERSION.fullmatch(version):
        raise ValueError("expected a stable release version")
    url = f"{_REGISTRY}/{quote(_NAME, safe='')}/versions/{quote(version, safe='')}"
    pool = urllib3.PoolManager(cert_reqs="CERT_REQUIRED", timeout=15.0)
    try:
        with pool.request(
            "GET",
            url,
            headers={"Accept": "application/json", "Accept-Encoding": "identity"},
            preload_content=False,
            redirect=False,
            retries=False,
            decode_content=False,
        ) as response:
            if response.headers.get("Content-Encoding", "identity").lower() != "identity":
                raise ValueError("unexpected registry content encoding")
            raw = response.read(_MAX_BYTES + 1)
            _require_success(response.status, response.headers.get("Content-Type", ""), raw)
    finally:
        pool.clear()
    return _decode_response(raw)


def before_publish(manifest: dict[str, Any]) -> str:
    """Return an explicit absence or matching discovery record; never authorize writes."""
    version = _release_version(manifest)
    try:
        response = fetch_release(version)
    except RegistryVersionMissingError:
        return "missing"
    verify_installation_contract(manifest, response)
    return "matched"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--before-publish", action="store_true")
    args = parser.parse_args(argv)
    try:
        manifest = validate_manifest_file(args.manifest)
        if args.before_publish:
            print(before_publish(manifest))
            return 0
        result = verify_installation_contract(manifest, fetch_release(_release_version(manifest)))
    except (OSError, ValueError, RecursionError, urllib3.exceptions.HTTPError) as exc:
        print(f"MCP Registry readback failed: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
