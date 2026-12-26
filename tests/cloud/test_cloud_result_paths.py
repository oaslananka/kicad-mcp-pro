"""Folder names on the owner's computer must not reach Cloud or the AI client."""

from __future__ import annotations

import json
from pathlib import PurePosixPath, PureWindowsPath

import pytest

from kicad_mcp.cloud_result_paths import LOCAL_PATH, hide_local_paths

WINDOWS_HOME = PureWindowsPath(r"C:\Users\Zoë Müller")
POSIX_HOME = PurePosixPath("/home/Zoë Müller")
PRIVATE = ("müller", r"m\u00fcller", "m%c3%bcller", "secret", "customer")


@pytest.mark.parametrize("home", [WINDOWS_HOME, POSIX_HOME])
@pytest.mark.parametrize("inside", ["project", "home"])
def test_every_spelling_of_a_folder_with_a_space_is_hidden(home, inside: str) -> None:
    project = home / "boards" / "secret customer (v1.2)"
    target = (project if inside == "project" else home) / "demo.kicad_pcb"
    once = json.dumps({"file": str(target)}, ensure_ascii=False)
    spellings = [
        str(target),
        target.as_posix(),
        once,
        json.dumps({"file": str(target)}),
        json.dumps(once, ensure_ascii=False),
        target.as_uri(),
        str(target).replace("Users", "USERS"),
        f"Read {project}.",
    ]
    for spelling in spellings:
        shown = hide_local_paths(spelling, str(project), str(home)).lower()
        assert LOCAL_PATH in shown, spelling
        assert not any(name in shown for name in PRIVATE), (spelling, shown)


def test_the_file_name_and_json_stay_readable() -> None:
    project = WINDOWS_HOME / "demo"
    text = json.dumps({"file": str(project / "demo.kicad_pcb"), "nets": 3})
    shown = json.loads(hide_local_paths(text, str(project), str(WINDOWS_HOME)))
    assert shown == {"file": rf"{LOCAL_PATH}\demo.kicad_pcb", "nets": 3}


def test_design_text_and_similar_names_stay_as_they_are() -> None:
    project, home = str(POSIX_HOME / "demo"), str(POSIX_HOME)
    for text in ("", "R1 10k @ (1.00, 2.00)", "GND/+3V3", "demo", f"{POSIX_HOME}2/x"):
        assert hide_local_paths(text, project, home) == text


@pytest.mark.parametrize("folder", ["", "/", "C:\\", "C:/"])
def test_an_empty_or_whole_drive_folder_is_never_a_pattern(folder: str) -> None:
    text = "+3V3 / GND, C: 100nF"
    assert hide_local_paths(text, folder, folder) == text


def test_words_before_an_escaped_line_break_are_not_drive_letters() -> None:
    project, home = str(WINDOWS_HOME / "demo"), str(WINDOWS_HOME)
    for text in ("Diagnostics:\n- Source: file", "Project next action:\n- Status: PASS"):
        assert hide_local_paths(json.dumps(text), project, home) == json.dumps(text)


def test_a_drive_path_after_an_escaped_line_break_stays_hidden() -> None:
    project, home = str(WINDOWS_HOME / "demo"), str(WINDOWS_HOME)
    for before in ("\n", "\t", "\r", " ", "=", "(", ""):
        shown = hide_local_paths(json.dumps(before + r"D:\Work\secret.txt"), project, home)
        assert "secret" not in shown and "Work" not in shown
