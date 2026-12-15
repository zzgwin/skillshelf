#!/usr/bin/env python3
"""Return confirmation metadata without exposing a Skill's instructions.

Usage: python scripts/inspect_skill.py <skill-name>
Uses only the Python standard library, not a general-purpose YAML parser.
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path


NAME_FIELD = re.compile(r'''^(name_cn|name|'name_cn'|'name'|"name_cn"|"name")\s*:(?:[ \t]+(.*)|[ \t]*)$''')


def read_name_scalar(value: str) -> str:
    """Extract a single-line literal name; reject ambiguous YAML features."""
    value = value.strip()
    if not value or value.startswith("#") or value in {"~", "null", "Null", "NULL"}:
        return ""

    if value.startswith('"'):
        # JSON string syntax is also valid YAML and covers the quoted names
        # emitted by skill-creator, including Unicode and backslash escapes.
        name, end = json.JSONDecoder().raw_decode(value)
        tail = value[end:]
    elif value.startswith("'"):
        match = re.fullmatch(r"'((?:[^']|'')*)'(.*)", value)
        if not match:
            raise ValueError("Skill names must use complete single-line quotes")
        name = match.group(1).replace("''", "'")
        tail = match.group(2)
    else:
        value = re.split(r"[ \t]+#", value, maxsplit=1)[0].rstrip()
        if value in {"~", "null", "Null", "NULL"}:
            return ""
        if value[0] in "&*!|>{[}%@`" or re.search(r":(?:[ \t]|$)|^[?:-](?:[ \t]|$)", value):
            raise ValueError("Skill names must be literal single-line text, not YAML blocks, tags, or aliases")
        return value

    if tail and (not tail[0].isspace() or (tail.strip() and not tail.lstrip().startswith("#"))):
        raise ValueError("Unexpected content after a quoted Skill name")
    if any(char in name for char in "\r\n\x00"):
        raise ValueError("Skill names must not contain line breaks or NUL")
    return name.strip()


def read_name_fields(lines: list) -> dict:
    """Extract only top-level name/name_cn, ignoring unrelated metadata."""
    metadata = {}
    after_name = False
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line[0].isspace():
            if after_name:
                raise ValueError("Multiline Skill names are unsupported; use a single-line name")
            continue
        if re.match(r"^<<\s*:", line):
            raise ValueError("Inherited YAML name fields are unsupported; write name/name_cn directly")
        match = NAME_FIELD.fullmatch(line.rstrip("\r\n"))
        after_name = match is not None
        if match:
            key = match.group(1).strip("'\"")
            metadata[key] = read_name_scalar(match.group(2) or "")
    return metadata


def read_display_name(skill_file: Path) -> str:
    """Read only leading YAML blocks, including an optional AIGC block."""

    with skill_file.open(encoding="utf-8-sig") as source:
        line = source.readline()
        while line.rstrip() == "---":
            lines = []
            for line in source:
                if line.rstrip() == "---":
                    break
                lines.append(line)
            else:
                raise ValueError("Skill frontmatter has no closing delimiter")

            metadata = read_name_fields(lines)
            if "name" in metadata:
                for key in ("name_cn", "name"):
                    value = metadata.get(key)
                    if isinstance(value, str) and value.strip():
                        return value.strip()
                raise ValueError("Skill frontmatter has no usable name")

            line = source.readline()
            while line and not line.strip():
                line = source.readline()

    raise ValueError("Skill metadata with a name field was not found")


def inspect_skill(skill_name: str) -> dict:
    """Resolve the active account's directory on every invocation."""
    if (
        not skill_name
        or skill_name != skill_name.strip()
        or skill_name.startswith(".")
        or any(char in skill_name for char in '/\\:\x00\r\n')
    ):
        raise ValueError("skill-name must be a single Skill directory name")

    config_dir = os.environ.get("TELEAGENT_CONFIG_DIR", "").strip()
    if not config_dir:
        raise ValueError("TELEAGENT_CONFIG_DIR must be set and non-empty")
    config_path = Path(config_dir).expanduser()
    if not config_path.is_absolute():
        raise ValueError("TELEAGENT_CONFIG_DIR must be an absolute path")
    skills_root = (config_path / "skills").resolve()
    if not skills_root.is_dir():
        raise ValueError("The current account's Skill directory is unavailable")

    live_dir = skills_root / skill_name
    staged_dir = skills_root / ".cache" / skill_name
    for path in (live_dir, staged_dir):
        if not path.resolve().is_relative_to(skills_root):
            raise ValueError("Skill directory resolves outside the current account")

    installed = live_dir.is_dir()
    if live_dir.exists() and not installed:
        raise ValueError("The installed Skill path is not a directory")
    # Cache entries are candidates, not installed Skills. Use live metadata for
    # updates and staged metadata for new Skills; never return the body.
    metadata_path = (live_dir if installed else staged_dir) / "SKILL.md"
    summary_path = staged_dir / ".review_summary.txt"
    for path in (metadata_path, summary_path):
        if not path.resolve().is_relative_to(skills_root):
            raise ValueError("Skill metadata resolves outside the current account")

    return {
        "skillName": skill_name,
        "installed": installed,
        "changeType": "patch" if installed else "create",
        "displayName": read_display_name(metadata_path),
        "reviewSummary": summary_path.read_text(encoding="utf-8-sig"),
        "registrationPath": str(live_dir / "SKILL.md"),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("skill_name", help="Exact Skill identifier from the injected message")
    args = parser.parse_args()
    try:
        result = inspect_skill(args.skill_name)
    except Exception as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
