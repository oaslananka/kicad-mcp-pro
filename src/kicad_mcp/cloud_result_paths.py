"""Find the owner's folders in a tool result, however the result spells them."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import PureWindowsPath
from urllib.parse import quote

LOCAL_PATH = "[local-path]"

_SEPARATOR = r"[\\/]+"
# "demo" must not match inside "demo2", but a full stop may end a sentence.
_NAME_END = r"(?![\w-]|\.\w)"
# A drive letter stands alone or follows an escaped line break. Without this, the
# "s:" of "Diagnostics:" followed by an escaped line break looks like a drive.
_DRIVE = r"(?:(?<![a-z0-9])|(?<=\\[nrt]))[a-z]:[\\/]"
_ANY_WINDOWS_PATH = re.compile(rf"(?i)(?:file://|{_DRIVE}|(?<!\])\\\\[^\s\"<>]+)[^\s\"<>]*")


def _name_pattern(name: str) -> str:
    """Match one folder name as plain text, inside JSON text, or in a file URI."""
    spellings = {name, json.dumps(name)[1:-1], quote(name, safe=":")}
    return "(?:" + "|".join(sorted(map(re.escape, spellings), key=len, reverse=True)) + ")"


@lru_cache(maxsize=32)
def _folder_pattern(folder: str) -> re.Pattern[str] | None:
    """Match one folder with either separator, repeated or not; never a whole drive."""
    names = [name for name in re.split(_SEPARATOR, folder) if name]
    if not names or (len(names) == 1 and PureWindowsPath(names[0]).drive):
        return None
    root = _SEPARATOR if folder[0] in "\\/" else ""
    pattern = root + _SEPARATOR.join(map(_name_pattern, names)) + _NAME_END
    return re.compile(pattern, re.IGNORECASE)


def hide_local_paths(text: str, project_dir: str, home: str) -> str:
    """Replace the project folder, the home folder and any other Windows path.

    The known folders go first and as a whole: a general pattern has to stop at
    a space, so it would let through the rest of a name such as ``Ada Lovelace``.
    """
    for folder in (project_dir, home):
        pattern = _folder_pattern(folder)
        if pattern is not None:
            text = pattern.sub(LOCAL_PATH, text)
    return _ANY_WINDOWS_PATH.sub(LOCAL_PATH, text)
