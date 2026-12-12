"""Minimal dependency-free config loader for the nested YAML used by the controller.

The deployment host has no PyYAML, and installing packages on a shared server is
avoidable, so this parser understands exactly the subset used by
controller_config.yaml: nested mappings by indentation and scalar values.
Anything else raises instead of being silently misread.
"""
from __future__ import annotations

import re

_SCALAR = re.compile(r"^(?P<key>[A-Za-z0-9_.-]+):\s*(?P<value>.*)$")


def _scalar(text: str):
    text = text.strip()
    if text and not text.startswith(('"', "'")) and " #" in text:
        text = text.split(" #", 1)[0].strip()
    if text == "" or text in ("null", "~"):
        return None
    if text in ("true", "True"):
        return True
    if text in ("false", "False"):
        return False
    if re.fullmatch(r"-?\d+", text):
        return int(text)
    if re.fullmatch(r"-?\d+\.\d*", text):
        return float(text)
    if (text.startswith('"') and text.endswith('"')) or (text.startswith("'") and text.endswith("'")):
        return text[1:-1]
    return text


def load(path: str) -> dict:
    root: dict = {}
    stack = [(-1, root)]
    for number, raw in enumerate(open(path, encoding="utf-8-sig"), 1):
        line = raw.rstrip("\n")
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if stripped.startswith("- "):
            raise ValueError(f"{path}:{number}: lists are not supported")
        match = _SCALAR.match(stripped)
        if not match:
            raise ValueError(f"{path}:{number}: unsupported YAML line: {stripped!r}")
        indent = len(line) - len(line.lstrip(" "))
        while stack and indent <= stack[-1][0]:
            stack.pop()
        if not stack:
            raise ValueError(f"{path}:{number}: bad indentation")
        parent = stack[-1][1]
        key, value = match.group("key"), match.group("value")
        if value == "":
            child: dict = {}
            parent[key] = child
            stack.append((indent, child))
        else:
            parent[key] = _scalar(value)
    return root
