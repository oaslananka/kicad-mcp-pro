"""Fail-closed generation from registered tools into reviewed Cloud pilot metadata."""

import json
import re
import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
generator = runpy.run_path(str(ROOT / "scripts" / "build_cloud_direct_tools.py"))
build = generator["build"]
render = generator["render"]
PILOT_NAMES = generator["PILOT_NAMES"]
REVIEWED_WRITES = generator["REVIEWED_WRITES"]
REVIEWED_EXPERIMENTAL_READS = generator["REVIEWED_EXPERIMENTAL_READS"]
PROJECT_ID_SCHEMA = generator["PROJECT_ID_SCHEMA"]


def fixture() -> dict[str, object]:
    return {
        "tools": [
            {
                "name": name,
                "description": f"Tool {name}",
                "inputSchema": {"type": "object", "properties": {}},
                "capability": {
                    "tier": "write" if name in REVIEWED_WRITES else "read",
                    "maturity": "beta" if name in REVIEWED_WRITES else "stable",
                    "human_gate_required": False,
                    "requires_human_confirmation": False,
                    "writes_files": name in REVIEWED_WRITES,
                    "writes_kicad_gui_state": name == "pcb_save",
                },
                "remoteCallable": False,
            }
            for name in PILOT_NAMES
        ]
    }


def test_canonical_generated_pilot_is_reviewable_and_deterministic() -> None:
    source = json.loads((ROOT / "integrations/common/capability-catalog.json").read_text("utf-8"))
    tools = build(source)
    assert len(tools) == len(PILOT_NAMES)
    assert [tool["name"] for tool in tools] == sorted(PILOT_NAMES)
    assert {tool["name"] for tool in tools if tool["accessMode"] == "write"} == REVIEWED_WRITES
    for tool in tools:
        if tool["accessMode"] == "readonly" and tool["maturity"] != "stable":
            assert tool["name"] in REVIEWED_EXPERIMENTAL_READS
    titles = [tool["title"] for tool in tools]
    assert all(titles) and len(set(titles)) == len(titles)
    assert [t["name"] for t in source["tools"] if t["remoteCallable"]] == []
    for tool in tools:
        is_read = tool["accessMode"] == "readonly"
        assert tool["annotations"]["readOnlyHint"] is is_read
        assert tool["securitySchemes"] == [
            {
                "type": "oauth2",
                "scopes": ["projects:read"] if is_read else ["projects:read", "projects:write"],
            }
        ]
    generated = (ROOT / "apps/cloud/src/cloud-direct-tool-contracts.generated.ts").read_text(
        encoding="utf-8"
    )
    assert generated == render(tools)
    assert render(tools) == render(build(source))


def test_preview_tools_stay_apart_from_the_published_list() -> None:
    source = json.loads((ROOT / "integrations/common/capability-catalog.json").read_text("utf-8"))
    preview = generator["build_preview"](source)
    names = {tool["name"] for tool in preview}
    assert names == set(generator["PREVIEW_NAMES"])
    assert not names & set(PILOT_NAMES)
    titles = [tool["title"] for tool in [*preview, *build(source)]]
    assert len(set(titles)) == len(titles)
    published = (ROOT / "apps/cloud/src/cloud-direct-tool-contracts.generated.ts").read_text(
        encoding="utf-8"
    )
    assert not [name for name in names if f'"name": "{name}"' in published]
    generated = (ROOT / "apps/cloud/src/cloud-preview-tool-contracts.generated.ts").read_text(
        encoding="utf-8"
    )
    assert generated == generator["render_preview"](preview)


def test_preview_texts_are_complete_and_do_not_steer_the_model() -> None:
    source = json.loads((ROOT / "integrations/common/capability-catalog.json").read_text("utf-8"))
    every = {str(tool["name"]) for tool in source["tools"]}
    for tool in generator["build_preview"](source):
        assert "allow_open_board" not in tool["inputSchema"]["properties"], tool["name"]
        texts = [tool["description"]]
        texts += [value["description"] for value in tool["inputSchema"]["properties"].values()]
        for text in texts:
            assert text and text.isascii(), (tool["name"], text)
            assert not every & set(re.findall(r"[a-z]+(?:_[a-z0-9]+)+", text)), (tool["name"], text)
            assert not re.search(r"(?i)\b(you must|always call|call this|first call)\b", text), text


def test_new_unreviewed_local_tools_do_not_auto_publish() -> None:
    source = fixture()
    baseline = render(build(source))
    source["tools"].append(
        {
            "name": "manufacturing_release_gate",
            "description": "Must not appear",
            "inputSchema": {"type": "object", "properties": {}},
            "capability": {"tier": "human_only", "human_gate_required": True},
        }
    )
    assert render(build(source)) == baseline


def test_missing_human_gated_or_experimental_selected_tools_fail_closed() -> None:
    source = fixture()
    source["tools"] = source["tools"][1:]
    try:
        build(source)
    except ValueError:
        pass
    else:
        raise AssertionError("Missing selected tool must fail")
    source = fixture()
    source["tools"][0]["capability"]["human_gate_required"] = True
    try:
        build(source)
    except ValueError:
        pass
    else:
        raise AssertionError("Human-gated selected tool must fail")
    source = fixture()
    next(i for i in source["tools"] if i["name"] == "sch_get_symbols")["capability"]["maturity"] = (
        "experimental"
    )
    try:
        build(source)
    except ValueError:
        pass
    else:
        raise AssertionError("Experimental selected tool must fail")


def test_reviewed_beta_tools_must_remain_mutating_tools() -> None:
    source = fixture()
    next(item for item in source["tools"] if item["name"] == "sch_move_symbol")["capability"][
        "tier"
    ] = "read"
    try:
        build(source)
    except ValueError:
        pass
    else:
        raise AssertionError("Reviewed beta write must not be silently downgraded")


def test_selected_name_collision_fails_closed() -> None:
    source = fixture()
    source["tools"].append(dict(source["tools"][0]))
    try:
        build(source)
    except ValueError:
        pass
    else:
        raise AssertionError("Duplicate registry name must fail")


def test_remote_exposure_and_read_side_effects_fail_closed() -> None:
    for modification in ("remoteCallable", "writes_files"):
        source = fixture()
        item = source["tools"][0]
        if modification == "remoteCallable":
            item["remoteCallable"] = True
        else:
            item["capability"]["writes_files"] = True
        try:
            build(source)
        except ValueError:
            pass
        else:
            raise AssertionError(f"Unreviewed exposure or read side effects: {modification}")


def test_contract_revision_includes_cloud_project_selector_and_local_schemas() -> None:
    tools = build(fixture())
    baseline = render(tools)
    changed_project = {**PROJECT_ID_SCHEMA, "description": "Different selector contract"}
    assert render(tools, changed_project) != baseline
    changed_tools = json.loads(json.dumps(tools))
    changed_tools[0]["inputSchema"]["properties"]["new"] = {"type": "string"}
    assert render(changed_tools) != baseline


def test_report_schema_properties_shared_only_when_identical() -> None:
    source = fixture()
    reports = [item for item in source["tools"] if item["name"] in {"run_erc", "run_drc"}]
    for item in reports:
        item["inputSchema"]["properties"] = {
            "detail_limit": {"type": "integer", "minimum": 0, "maximum": 20}
        }
    shared = render(build(source))
    assert shared.count("const VALIDATION_REPORT_PROPERTIES =") == 1
    assert shared.count('"properties": VALIDATION_REPORT_PROPERTIES') == 2
    assert shared.count('"detail_limit":') == 1
    reports[0]["inputSchema"]["properties"]["detail_limit"]["maximum"] = 10
    different = render(build(source))
    assert "VALIDATION_REPORT_PROPERTIES" not in different
    assert different.count('"detail_limit":') == 2


if __name__ == "__main__":
    for name, candidate in sorted(globals().items()):
        if name.startswith("test_") and callable(candidate):
            candidate()
    print("Cloud direct tool generator tests passed")


def test_published_texts_are_complete_and_name_only_published_tools() -> None:
    source = json.loads(generator["LOCAL"].read_text("utf-8"))
    texts = json.loads(generator["TEXTS"].read_text("utf-8"))
    local = {tool["name"]: tool["inputSchema"].get("properties", {}) for tool in source["tools"]}
    assert set(texts["tools"]) == set(PILOT_NAMES)
    used_shared = set()
    for tool in build(source):
        name, text = tool["name"], texts["tools"][tool["name"]]
        properties = tool["inputSchema"]["properties"]
        own = set(text.get("parameters", {}))
        omitted = set(text.get("omit", []))
        assert own <= set(properties), name
        assert omitted <= set(local[name]), name
        assert set(properties) == set(local[name]) - omitted, name
        assert set(tool["inputSchema"].get("required", [])) <= set(properties), name
        used_shared |= set(properties) - own
        shown = [tool["description"], *(item["description"] for item in properties.values())]
        for sentence in shown:
            assert sentence.endswith("."), sentence
            assert "``" not in sentence and "EDA automation workflows" not in sentence
            named = set(re.findall(r"\b[a-z]+(?:_[a-z0-9]+)+\b", sentence))
            other = {"next_offset", "left_to_right", "kicad_sch"}
            assert named <= {*PILOT_NAMES, *properties, *other}, sentence
    assert used_shared == set(texts["shared_parameters"])


def test_options_that_need_a_kept_report_are_not_published() -> None:
    source = json.loads(generator["LOCAL"].read_text("utf-8"))
    for tool in build(source):
        assert not {"save_report", "report_token"} & set(tool["inputSchema"]["properties"])


def test_a_parameter_without_reviewed_text_stops_generation() -> None:
    source = fixture()
    schema = next(t for t in source["tools"] if t["name"] == "sch_get_symbols")["inputSchema"]
    schema["properties"]["surprise"] = {"type": "string"}
    try:
        build(source)
    except ValueError as error:
        assert "sch_get_symbols.surprise" in str(error)
    else:
        raise AssertionError("An undescribed parameter must fail")


def _catalog() -> dict[str, object]:
    return json.loads((ROOT / "integrations/common/capability-catalog.json").read_text("utf-8"))


def _changed(name: str, change) -> dict[str, object]:
    source = _catalog()
    change(next(item for item in source["tools"] if item["name"] == name))
    return source


def test_extra_tools_stay_apart_from_the_other_lists() -> None:
    source = _catalog()
    extra = generator["build_extra"](source)
    names = {tool["name"] for tool in extra}
    others = [*build(source), *generator["build_preview"](source)]
    assert not names & {tool["name"] for tool in others}
    titles = [tool["title"].casefold() for tool in [*extra, *others]]
    assert not {title for title in titles if titles.count(title) > 1}
    generated = ROOT / "apps/cloud/src/cloud-extra-tool-contracts.generated.ts"
    assert generated.read_text(encoding="utf-8") == generator["render_extra"](extra)


def test_extra_tools_that_save_a_file_are_edits_without_a_chosen_name() -> None:
    from kicad_mcp.cloud_generic_mcp_bridge import is_generic_cloud_tool_safe, remote_tool_mode

    for tool in generator["build_extra"](_catalog()):
        name = tool["name"]
        # What Cloud announces is what the program on the computer asks for.
        assert is_generic_cloud_tool_safe(name), name
        assert remote_tool_mode(name).value == tool["accessMode"], name
        assert not {"output_path", "output_file", "output_name"} & set(
            tool["inputSchema"]["properties"]
        ), name
        assert tool["annotations"]["readOnlyHint"] is (tool["accessMode"] == "readonly"), name


def test_extra_texts_are_complete_and_do_not_steer_the_model() -> None:
    source = _catalog()
    every = {str(tool["name"]) for tool in source["tools"]}
    for tool in generator["build_extra"](source):
        assert 2 <= len(tool["title"].split()) <= 8, tool["title"]
        says_online = re.search(r"(?i)\bquery an online parts service", tool["description"])
        assert tool["annotations"]["openWorldHint"] is bool(says_online), tool["name"]
        texts = [tool["title"], tool["description"]]
        texts += [value["description"] for value in tool["inputSchema"]["properties"].values()]
        for text in texts:
            assert text and text.isascii(), (tool["name"], text)
            assert not every & set(re.findall(r"[a-z]+(?:_[a-z0-9]+)+", text)), (tool["name"], text)
            assert not re.search(r"(?i)\b(you must|always call|call this|first call)\b", text), text
            assert "output_path" not in text and "output_file" not in text, (tool["name"], text)


@pytest.mark.parametrize(
    ("name", "change"),
    [
        ("export_bom", lambda item: item["capability"].update(human_gate_required=True)),
        ("export_bom", lambda item: item["capability"].update(requires_human_confirmation=True)),
        ("export_bom", lambda item: item["capability"].update(tier="manufacturing")),
        ("export_bom", lambda item: item["inputSchema"]["properties"].update(project_id={})),
        ("export_bom", lambda item: item.update(name="export_bom_renamed")),
        ("variant_list", lambda item: item["capability"].update(tier="write")),
        ("variant_list", lambda item: item["capability"].update(writes_files=True)),
        ("variant_list", lambda item: item["capability"].update(writes_kicad_gui_state=True)),
    ],
)
def test_an_extra_tool_that_changed_locally_stops_generation(name, change) -> None:
    with pytest.raises(ValueError, match=name):
        generator["build_extra"](_changed(name, change))
