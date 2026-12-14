"""Native DNP variant authoring: exact write, preservation and fail-closed refusals."""

import pytest

from kicad_mcp.tools.native_variant_authoring import set_native_dnp_override
from kicad_mcp.utils.sexpr import iter_root_children

ROOT = "10000000-0000-4000-8000-000000000001"
SHEET = "10000000-0000-4000-8000-000000000002"
SHEET_B = "10000000-0000-4000-8000-000000000004"
SYMBOL = "10000000-0000-4000-8000-000000000003"
LITE = '(variant (name "lite") (dnp yes))'


def _path(ref: str, sheet: str = SHEET, extra: str = "") -> str:
    tail = f" {extra}" if extra else ""
    return f'(path "/{ROOT}/{sheet}" (reference "{ref}") (unit 1){tail})'


def _schematic(*paths: str, project: str = "main", symbols: int = 1) -> str:
    body = ""
    for index in range(symbols):
        body += (
            f'(symbol (lib_id "Device:R") (uuid "{SYMBOL[:-1]}{index}") (at 1 2 0) (unit 1)'
            f' (dnp no) (property "Reference" "R1") (instances (project "{project}" '
            f"{' '.join(paths)})))"
        )
    return f"(kicad_sch (version 20260101) {body})"


def _overrides(content: str, project: str = "main") -> dict[str, dict[str, str]]:
    found: dict[str, dict[str, str]] = {}
    for kind, symbol in iter_root_children(content):
        if kind != "symbol":
            continue
        for tag, instances in iter_root_children(symbol):
            if tag != "instances":
                continue
            for _p, proj in iter_root_children(instances):
                for _q, path in iter_root_children(proj):
                    ref = next(
                        text.split('"')[1]
                        for tag2, text in iter_root_children(path)
                        if tag2 == "reference"
                    )
                    found[ref] = {
                        text.split('"')[1]: text
                        for tag2, text in iter_root_children(path)
                        if tag2 == "variant"
                    }
    return found


def test_writes_only_the_requested_instance_path() -> None:
    source = _schematic(_path("R1"), _path("R2", SHEET_B))
    updated = set_native_dnp_override(
        source, project_name="main", reference="R1", variant="lite", dnp=True
    )
    expected = source.replace(_path("R1"), _path("R1")[:-1].rstrip() + f" {LITE})")
    assert updated == expected
    assert _overrides(updated)["R2"] == {}


def test_explicit_populate_override_is_written_and_replaces_existing() -> None:
    source = _schematic(_path("R1", extra=LITE))
    updated = set_native_dnp_override(
        source, project_name="main", reference="R1", variant="LITE", dnp=False
    )
    assert updated.count("(variant") == 1
    assert "(dnp no)" in updated and "(dnp yes)" not in updated


def test_is_idempotent() -> None:
    once = set_native_dnp_override(
        _schematic(_path("R1")), project_name="main", reference="R1", variant="lite", dnp=True
    )
    twice = set_native_dnp_override(
        once, project_name="main", reference="R1", variant="lite", dnp=True
    )
    assert twice == once


@pytest.mark.parametrize("variant", ["", "default", "Default", "a(b", 'x"y', "-lite", "a" * 129])
def test_unsupported_variant_names_refused(variant: str) -> None:
    with pytest.raises(ValueError, match="variant name"):
        set_native_dnp_override(
            _schematic(_path("R1")), project_name="main", reference="R1", variant=variant, dnp=True
        )


def test_unknown_reference_refused() -> None:
    with pytest.raises(ValueError, match="exactly one"):
        set_native_dnp_override(
            _schematic(_path("R1")), project_name="main", reference="R9", variant="lite", dnp=True
        )


def test_multiunit_reference_refused() -> None:
    with pytest.raises(ValueError, match="exactly one"):
        set_native_dnp_override(
            _schematic(_path("R1"), symbols=2),
            project_name="main",
            reference="R1",
            variant="lite",
            dnp=True,
        )


def test_other_project_instance_is_not_touched() -> None:
    with pytest.raises(ValueError, match="exactly one"):
        set_native_dnp_override(
            _schematic(_path("R1"), project="other"),
            project_name="main",
            reference="R1",
            variant="lite",
            dnp=True,
        )


@pytest.mark.parametrize(
    "extra",
    [
        '(variant (name "lite") (dnp yes) (value "1k"))',
        '(variant (name "lite") (dnp maybe))',
        f"{LITE} {LITE}",
        f'{LITE} (variant (name "Lite") (dnp no))',
    ],
)
def test_unsupported_or_ambiguous_existing_state_refused(extra: str) -> None:
    with pytest.raises(ValueError):
        set_native_dnp_override(
            _schematic(_path("R1", extra=extra)),
            project_name="main",
            reference="R1",
            variant="other",
            dnp=True,
        )


def test_duplicate_instance_record_refused() -> None:
    with pytest.raises(ValueError, match="exactly one|Ambiguous"):
        set_native_dnp_override(
            _schematic(_path("R1"), _path("R1")),
            project_name="main",
            reference="R1",
            variant="lite",
            dnp=True,
        )


def test_other_content_is_preserved_byte_for_byte() -> None:
    source = _schematic(_path("R1"), _path("R2", SHEET_B))
    updated = set_native_dnp_override(
        source, project_name="main", reference="R2", variant="lite", dnp=True
    )
    assert updated.replace(f" {LITE}", "", 1) == source


def test_reapplying_first_of_multiple_variants_preserves_bytes() -> None:
    source = _schematic(_path("R1", extra=f'{LITE} (variant (name "full") (dnp no))'))
    assert (
        set_native_dnp_override(
            source, project_name="main", reference="R1", variant="lite", dnp=True
        )
        == source
    )


def test_changing_first_variant_preserves_other_override_position() -> None:
    source = _schematic(_path("R1", extra=f'{LITE} (variant (name "full") (dnp no))'))
    assert set_native_dnp_override(
        source, project_name="main", reference="R1", variant="lite", dnp=False
    ) == source.replace(LITE, '(variant (name "lite") (dnp no))')
