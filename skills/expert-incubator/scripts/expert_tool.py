#!/usr/bin/env python3
"""Deterministic helper for the expert-creator skill.

The fingerprint command mirrors AIS canonical-v1 exactly. AIS hashes the
private staged copy, which skips junk paths and excludes only the exact
skills-metadata.json file AIS derives from the skill layout. Keep this file in
sync with teleagent-ais/internal/filesystem and expert/default/manifest.go.

Commands:
  detect-root
  init --root ROOT --name NAME [--operation ID]
  validate PACKAGE [--categories FILE]
  fingerprint PACKAGE
  avatar --input IMAGE --output PACKAGE/assets/avatar.png
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import posixpath
import re
import stat
import sys
import tempfile
import time
from pathlib import Path

MANIFEST_REL = ".teleagent-plugin/plugin.json"
SKILL_MD = "SKILL.md"
AVATAR_SIZE = 512
AVATAR_MAX_BYTES = 500 * 1024
MAX_TEXT_BYTES = 1 << 20
MAX_ENTRIES = 3000
MAX_TOTAL_BYTES = 150 << 20
MAX_ENTRY_BYTES = 100 << 20
NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
VERSION_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:[-+][0-9A-Za-z.-]+)?$")
STAGING_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
SKILL_ROOT = Path(__file__).resolve().parent.parent

JUNK_SEGMENTS = {".git", ".temp", ".cache", "__MACOSX", "__pycache__"}
JUNK_BASENAMES = {".DS_Store", "Thumbs.db"}
JUNK_SUFFIXES = (".swp", ".pyc", ".pyo")
PLACEHOLDERS = ("{{", "}}", "待补充", "待填写", "占位符", "PLACEHOLDER")


class ToolError(Exception):
    def __init__(self, code: str, message: str, **details):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details


def emit(payload: dict, exit_code: int = 0) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    raise SystemExit(exit_code)


def command_error(exc: ToolError) -> None:
    payload = {"ok": False, "errors": [{"code": exc.code, "message": exc.message}]}
    if exc.details:
        payload["details"] = exc.details
    emit(payload, 1)


def is_junk(rel: str) -> bool:
    parts = [part for part in rel.replace(os.sep, "/").split("/") if part]
    if any(part in JUNK_SEGMENTS or part in JUNK_BASENAMES for part in parts):
        return True
    return bool(parts) and parts[-1].endswith(JUNK_SUFFIXES)


def safe_relative(value) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ToolError("PATH_INVALID", "manifest path must be a non-empty string")
    normalized = value.strip().replace("\\", "/")
    if normalized.startswith("/") or ":" in normalized:
        raise ToolError("PATH_INVALID", f"not a package-relative path: {value!r}")
    cleaned = posixpath.normpath(normalized)
    if cleaned in ("", ".", "..") or cleaned.startswith("../"):
        raise ToolError("PATH_INVALID", f"path escapes the package: {value!r}")
    return cleaned


def config_root() -> Path:
    configured = os.environ.get("TELEAGENT_CONFIG_DIR", "").strip()
    return Path(configured).expanduser() if configured else Path.home() / ".config" / "TeleAgent"


def detect_experts_root(explicit: str | None) -> Path:
    if explicit:
        root = Path(explicit).expanduser()
        if not root.is_dir():
            raise ToolError("EXPERTS_ROOT_NOT_FOUND", f"experts root does not exist: {root}")
        return root.resolve()
    for key in ("EXPERT_CREATOR_ROOT", "TELEAGENT_EXPERTS_ROOT", "AIS_EXPERT_ROOT"):
        value = os.environ.get(key, "").strip()
        if value:
            root = Path(value).expanduser()
            if not root.is_dir():
                raise ToolError("EXPERTS_ROOT_NOT_FOUND", f"{key} does not point to a directory: {root}")
            return root.resolve()
    base = config_root()
    users = base / "users"
    candidates = []
    if users.is_dir():
        candidates = sorted(
            child / "experts"
            for child in users.iterdir()
            if child.is_dir() and (child / "experts").is_dir()
        )
    if len(candidates) == 1:
        return candidates[0].resolve()
    if len(candidates) > 1:
        raise ToolError(
            "EXPERTS_ROOT_AMBIGUOUS",
            "multiple account expert roots found; pass --root or set EXPERT_CREATOR_ROOT",
            candidates=[str(path) for path in candidates],
        )
    direct = base / "experts"
    if direct.is_dir():
        return direct.resolve()
    raise ToolError(
        "EXPERTS_ROOT_NOT_FOUND",
        f"no experts root found under {base}; pass --root or set EXPERT_CREATOR_ROOT",
    )


def load_manifest(pkg: Path) -> dict:
    path = pkg / MANIFEST_REL
    if not path.is_file() or path.is_symlink():
        raise ToolError("MANIFEST_MISSING", f"missing regular file {MANIFEST_REL}")
    if path.stat().st_size > MAX_TEXT_BYTES:
        raise ToolError("MANIFEST_INVALID", f"{MANIFEST_REL} exceeds {MAX_TEXT_BYTES} bytes")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ToolError("MANIFEST_INVALID", f"cannot parse {MANIFEST_REL}: {exc}") from exc
    if not isinstance(data, dict):
        raise ToolError("MANIFEST_INVALID", f"{MANIFEST_REL} must be a JSON object")
    return data


def localized(value, field: str, errors: list[dict]) -> tuple[str, str]:
    if not isinstance(value, dict):
        errors.append({"code": "FIELD_INVALID", "message": f"{field} must be an object with en and zh"})
        return "", ""
    en = value.get("en")
    zh = value.get("zh")
    if not isinstance(en, str) or not en.strip():
        errors.append({"code": "FIELD_INVALID", "message": f"{field}.en must be a non-empty string"})
        en = ""
    if not isinstance(zh, str) or not zh.strip():
        errors.append({"code": "FIELD_INVALID", "message": f"{field}.zh must be a non-empty string"})
        zh = ""
    return en.strip(), zh.strip()


def parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    trimmed = text.lstrip(" \t\r\n")
    if not trimmed.startswith("---"):
        return {}, trimmed.strip()
    rest = trimmed[3:]
    end = rest.find("\n---")
    if end < 0:
        return {}, trimmed.strip()
    frontmatter: dict[str, str] = {}
    for line in rest[:end].splitlines():
        if ":" not in line or line.lstrip().startswith("#"):
            continue
        key, value = line.split(":", 1)
        value = value.strip().strip("\"'")
        if key.strip():
            frontmatter[key.strip()] = value
    return frontmatter, rest[end + len("\n---") :].strip()


def image_info(path: Path) -> tuple[str, int, int]:
    raw = path.read_bytes()
    if raw.startswith(b"\x89PNG\r\n\x1a\n") and len(raw) >= 24:
        return "png", int.from_bytes(raw[16:20], "big"), int.from_bytes(raw[20:24], "big")
    if raw.startswith(b"\xff\xd8"):
        index = 2
        while index + 9 < len(raw):
            if raw[index] != 0xFF:
                index += 1
                continue
            marker = raw[index + 1]
            index += 2
            if marker in (0xD8, 0xD9):
                continue
            if index + 2 > len(raw):
                break
            length = int.from_bytes(raw[index : index + 2], "big")
            if length < 2:
                break
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                if index + 7 > len(raw):
                    break
                height = int.from_bytes(raw[index + 3 : index + 5], "big")
                width = int.from_bytes(raw[index + 5 : index + 7], "big")
                return "jpeg", width, height
            index += length
    raise ToolError("AVATAR_INVALID", "avatar must be a PNG or JPEG image")


def walk_package(pkg: Path) -> tuple[list[str], int, int, list[dict], list[dict]]:
    """Return regular file paths, non-junk entry count, bytes, errors, warnings."""
    files: list[str] = []
    errors: list[dict] = []
    warnings: list[dict] = []
    entries = 1  # AIS counts the package root as one entry.
    total_bytes = 0
    junk: list[str] = []
    for root, dirs, names in os.walk(pkg, followlinks=False):
        root_path = Path(root)
        for dirname in list(dirs):
            path = root_path / dirname
            rel = path.relative_to(pkg).as_posix()
            if is_junk(rel):
                dirs.remove(dirname)
                junk.append(rel)
                continue
            entries += 1
            if path.is_symlink():
                errors.append({"code": "SYMLINK", "message": f"symlink is not allowed: {rel}"})
                dirs.remove(dirname)
        for name in names:
            path = root_path / name
            rel = path.relative_to(pkg).as_posix()
            if is_junk(rel):
                junk.append(rel)
                continue
            entries += 1
            if path.is_symlink():
                errors.append({"code": "SYMLINK", "message": f"symlink is not allowed: {rel}"})
                continue
            try:
                info = path.lstat()
            except OSError as exc:
                errors.append({"code": "READ_FAILED", "message": f"cannot stat {rel}: {exc}"})
                continue
            if not stat.S_ISREG(info.st_mode):
                errors.append({"code": "SPECIAL_FILE", "message": f"special file is not allowed: {rel}"})
                continue
            if info.st_size > MAX_ENTRY_BYTES:
                errors.append({"code": "ENTRY_TOO_LARGE", "message": f"{rel} exceeds {MAX_ENTRY_BYTES} bytes"})
            total_bytes += info.st_size
            files.append(rel)
    if entries > MAX_ENTRIES:
        errors.append({"code": "ENTRY_LIMIT", "message": f"package has {entries} entries, limit is {MAX_ENTRIES}"})
    if total_bytes > MAX_TOTAL_BYTES:
        errors.append({"code": "BYTE_LIMIT", "message": f"package has {total_bytes} bytes, limit is {MAX_TOTAL_BYTES}"})
    if junk:
        warnings.append({"code": "JUNK_IGNORED", "message": f"{len(junk)} junk path(s) are ignored by AIS staging"})
    files.sort()
    return files, entries, total_bytes, errors, warnings


def skills_base_dir(skill_dirs: list[str]) -> str:
    if not skill_dirs:
        return ""
    if len(skill_dirs) == 1:
        return posixpath.dirname(skill_dirs[0]) or "."
    first = skill_dirs[0].split("/")
    common: list[str] = []
    for index, segment in enumerate(first):
        if all(index < len(other.split("/")) and other.split("/")[index] == segment for other in skill_dirs[1:]):
            common.append(segment)
        else:
            break
    if not common:
        return posixpath.dirname(skill_dirs[0]) or "."
    return "/".join(common)


def metadata_rel(skill_dirs: list[str]) -> str:
    base = skills_base_dir(skill_dirs)
    if not base:
        return ""
    return posixpath.join(posixpath.dirname(base), "skills-metadata.json")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fingerprint(pkg: Path, skill_dirs: list[str]) -> tuple[str, int]:
    exclude = metadata_rel(skill_dirs)
    entries: list[tuple[str, int, str]] = []
    for root, dirs, names in os.walk(pkg, followlinks=False):
        root_path = Path(root)
        for dirname in list(dirs):
            path = root_path / dirname
            rel = path.relative_to(pkg).as_posix()
            if is_junk(rel):
                dirs.remove(dirname)
                continue
            if path.is_symlink():
                raise ToolError("SYMLINK", f"symlink is not allowed: {rel}")
        for name in names:
            path = root_path / name
            rel = path.relative_to(pkg).as_posix()
            if is_junk(rel) or rel == exclude:
                continue
            if path.is_symlink():
                raise ToolError("SYMLINK", f"symlink is not allowed: {rel}")
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode):
                raise ToolError("SPECIAL_FILE", f"special file is not allowed: {rel}")
            entries.append((rel, info.st_size, sha256_file(path)))
    entries.sort(key=lambda item: item[0])
    lines = "".join(f"f\x00{rel}\x00{size}\x00{digest}\n" for rel, size, digest in entries)
    return "sha256:" + hashlib.sha256(lines.encode("utf-8")).hexdigest(), len(entries)


def check_text(value: str, field: str, errors: list[dict]) -> None:
    for marker in PLACEHOLDERS:
        if marker in value:
            errors.append({"code": "PLACEHOLDER", "message": f"{field} contains placeholder {marker!r}"})


def validate(pkg: Path, categories: set[str] | None) -> dict:
    errors: list[dict] = []
    warnings: list[dict] = []
    metrics = {"entries": 0, "files": 0, "bytes": 0}
    if not pkg.is_dir() or pkg.is_symlink():
        raise ToolError("PACKAGE_INVALID", f"package is not a regular directory: {pkg}")
    name = pkg.name
    if not NAME_RE.match(name):
        errors.append({"code": "NAME_INVALID", "message": f"package name is not lowercase kebab-case: {name}"})
    try:
        manifest = load_manifest(pkg)
    except ToolError as exc:
        errors.append({"code": exc.code, "message": exc.message})
        manifest = {}
    files, entries, total_bytes, walk_errors, walk_warnings = walk_package(pkg)
    errors.extend(walk_errors)
    warnings.extend(walk_warnings)
    metrics.update(entries=entries, files=len(files), bytes=total_bytes)
    file_set = set(files)

    manifest_name = manifest.get("name")
    if not isinstance(manifest_name, str) or not manifest_name.strip():
        errors.append({"code": "NAME_INVALID", "message": "manifest.name must be a non-empty string"})
    elif manifest_name.strip() != name:
        errors.append({"code": "NAME_MISMATCH", "message": f"manifest.name {manifest_name!r} must equal directory {name!r}"})
    version = manifest.get("version")
    if not isinstance(version, str) or not VERSION_RE.match(version.strip()):
        errors.append({"code": "VERSION_INVALID", "message": "manifest.version must be semver, e.g. 1.0.0"})
    if manifest.get("create_source") != "user_created":
        errors.append({"code": "CREATE_SOURCE", "message": "manifest.create_source must be user_created"})

    description = manifest.get("description")
    if not isinstance(description, str) or not description.strip():
        errors.append({"code": "DESCRIPTION_INVALID", "message": "manifest.description must be non-empty"})
    else:
        check_text(description, "manifest.description", errors)
    display_name_en, display_name_zh = localized(manifest.get("displayName"), "displayName", errors)
    profession_en, profession_zh = localized(manifest.get("profession"), "profession", errors)
    display_en, display_zh = localized(manifest.get("displayDescription"), "displayDescription", errors)
    for value, field in (
        (display_name_en, "displayName.en"),
        (display_name_zh, "displayName.zh"),
        (profession_en, "profession.en"),
        (profession_zh, "profession.zh"),
        (display_en, "displayDescription.en"),
        (display_zh, "displayDescription.zh"),
    ):
        check_text(value, field, errors)
    chinese_length = len(re.sub(r"\s", "", display_zh))
    if display_zh and not 40 <= chinese_length <= 50:
        errors.append({
            "code": "DESCRIPTION_LENGTH",
            "message": f"displayDescription.zh must be 40-50 Chinese characters, got {chinese_length}",
        })

    for field in ("tags", "quickPrompts"):
        values = manifest.get(field)
        if not isinstance(values, list) or len(values) != 3:
            errors.append({"code": "FIELD_INVALID", "message": f"manifest.{field} must contain exactly 3 items"})
            continue
        for index, item in enumerate(values):
            en, zh = localized(item, f"{field}[{index}]", errors)
            check_text(en, f"{field}[{index}].en", errors)
            check_text(zh, f"{field}[{index}].zh", errors)

    category_id = manifest.get("categoryId")
    if not isinstance(category_id, str) or not category_id.strip():
        errors.append({"code": "CATEGORY_MISSING", "message": "manifest.categoryId must be a non-empty string"})
    elif categories is not None and categories and category_id not in categories:
        errors.append({"code": "CATEGORY_UNKNOWN", "message": f"categoryId {category_id!r} is not in the platform enum"})
    if categories is not None and not categories:
        warnings.append({
            "code": "CATEGORY_ENUM_UNAVAILABLE",
            "message": "references/categories.json has no categories; only non-empty categoryId was checked",
        })

    skill_dirs: list[str] = []
    skill_names: list[str] = []
    declared_skills = manifest.get("skills", [])
    if not isinstance(declared_skills, list):
        errors.append({"code": "FIELD_INVALID", "message": "manifest.skills must be an array"})
        declared_skills = []
    for declared in declared_skills:
        try:
            rel = safe_relative(declared)
        except ToolError as exc:
            errors.append({"code": "SKILL_PATH_INVALID", "message": f"{declared!r}: {exc.message}"})
            continue
        if not any(path == rel or path.startswith(rel + "/") for path in files):
            errors.append({"code": "SKILL_MISSING", "message": f"skill directory does not exist: {rel}"})
            continue
        skill_md = posixpath.join(rel, SKILL_MD)
        if skill_md not in file_set:
            errors.append({"code": "SKILL_MD_MISSING", "message": f"missing {skill_md}"})
        elif (pkg / skill_md).stat().st_size > MAX_TEXT_BYTES:
            errors.append({"code": "SKILL_MD_INVALID", "message": f"{skill_md} exceeds {MAX_TEXT_BYTES} bytes"})
        else:
            try:
                content = (pkg / skill_md).read_text(encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                errors.append({"code": "SKILL_MD_INVALID", "message": f"cannot read {skill_md}: {exc}"})
                content = ""
            frontmatter, _ = parse_frontmatter(content)
            skill_name = frontmatter.get("name", "").strip()
            if not skill_name:
                errors.append({"code": "SKILL_NAME_INVALID", "message": f"{skill_md} frontmatter must declare name"})
            elif skill_name in skill_names:
                errors.append({"code": "SKILL_NAME_DUPLICATE", "message": f"duplicate skill name {skill_name!r}"})
            else:
                skill_names.append(skill_name)
        skill_dirs.append(rel)

    agents = manifest.get("agents")
    if not isinstance(agents, list) or len(agents) != 1:
        errors.append({"code": "AGENT_COUNT", "message": "manifest.agents must contain exactly one path"})
        agent_rel = ""
    else:
        try:
            agent_rel = safe_relative(agents[0])
        except ToolError as exc:
            errors.append({"code": "AGENT_PATH_INVALID", "message": exc.message})
            agent_rel = ""
    if agent_rel:
        if posixpath.splitext(posixpath.basename(agent_rel))[0] != name or not agent_rel.endswith(".md"):
            errors.append({"code": "AGENT_NAME", "message": f"agent file must be agents/{name}.md"})
        if agent_rel not in file_set:
            errors.append({"code": "AGENT_MISSING", "message": f"missing agent file {agent_rel}"})
        elif (pkg / agent_rel).stat().st_size > MAX_TEXT_BYTES:
            errors.append({"code": "AGENT_INVALID", "message": f"{agent_rel} exceeds {MAX_TEXT_BYTES} bytes"})
        else:
            try:
                content = (pkg / agent_rel).read_text(encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                errors.append({"code": "AGENT_INVALID", "message": f"cannot read {agent_rel}: {exc}"})
                content = ""
            frontmatter, body = parse_frontmatter(content)
            if "tools" in frontmatter:
                errors.append({"code": "AGENT_TOOLS", "message": "agent frontmatter must not declare tools"})
            if not body.strip():
                errors.append({"code": "AGENT_EMPTY", "message": f"{agent_rel} has no persona body"})
            check_text(body, "agent body", errors)

    avatar = manifest.get("avatar")
    avatar_rel = ""
    if not isinstance(avatar, str) or not avatar.strip():
        errors.append({"code": "AVATAR_MISSING", "message": "manifest.avatar must point to a PNG/JPEG file"})
    else:
        try:
            avatar_rel = safe_relative(avatar)
        except ToolError as exc:
            errors.append({"code": "AVATAR_INVALID", "message": exc.message})
    if avatar_rel:
        avatar_path = pkg / avatar_rel
        if avatar_rel not in file_set:
            errors.append({"code": "AVATAR_MISSING", "message": f"missing avatar file {avatar_rel}"})
        else:
            size = avatar_path.stat().st_size
            if size > AVATAR_MAX_BYTES:
                errors.append({"code": "AVATAR_BYTES", "message": f"avatar is {size} bytes, limit is {AVATAR_MAX_BYTES}"})
            try:
                kind, width, height = image_info(avatar_path)
                if (width, height) != (AVATAR_SIZE, AVATAR_SIZE):
                    errors.append({"code": "AVATAR_DIMENSIONS", "message": f"avatar is {width}x{height}, must be 512x512"})
                if kind not in ("png", "jpeg"):
                    errors.append({"code": "AVATAR_INVALID", "message": f"avatar format {kind} is not supported"})
            except (OSError, ToolError) as exc:
                errors.append({"code": "AVATAR_INVALID", "message": str(exc)})

    derived_metadata = metadata_rel(skill_dirs)
    if derived_metadata:
        if (pkg / derived_metadata).is_dir():
            errors.append({"code": "PATH_COLLISION", "message": f"{derived_metadata} must be a file, not a directory"})
        if agent_rel == derived_metadata or avatar_rel == derived_metadata:
            errors.append({"code": "PATH_COLLISION", "message": f"agent or avatar points at AIS-derived {derived_metadata}"})
        if derived_metadata in file_set:
            warnings.append({
                "code": "MANAGED_METADATA_PRESENT",
                "message": f"{derived_metadata} is AIS-managed and is excluded from the fingerprint; it will be replaced on publish",
            })

    if errors:
        return {"ok": False, "package": str(pkg), "errors": errors, "warnings": warnings, "metrics": metrics}
    try:
        digest, hashed = fingerprint(pkg, skill_dirs)
    except ToolError as exc:
        return {
            "ok": False,
            "package": str(pkg),
            "errors": [{"code": exc.code, "message": exc.message}],
            "warnings": warnings,
            "metrics": metrics,
        }
    return {
        "ok": True,
        "package": str(pkg),
        "fingerprint": digest,
        "hashed_files": hashed,
        "errors": [],
        "warnings": warnings,
        "metrics": metrics,
    }


def load_categories(path: str | None) -> set[str] | None:
    candidate = Path(path).expanduser() if path else SKILL_ROOT / "references" / "categories.json"
    if not candidate.is_file():
        return None
    try:
        data = json.loads(candidate.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ToolError("CATEGORIES_INVALID", f"cannot read categories file {candidate}: {exc}") from exc
    categories = data.get("categories") if isinstance(data, dict) else None
    if not isinstance(categories, list):
        raise ToolError("CATEGORIES_INVALID", "categories file must contain a categories array")
    return {str(item).strip() for item in categories if str(item).strip()}


def cmd_detect_root(args: argparse.Namespace) -> None:
    root = detect_experts_root(args.root)
    emit({"ok": True, "root": str(root)})


def cmd_init(args: argparse.Namespace) -> None:
    root = detect_experts_root(args.root)
    name = args.name.strip()
    if not NAME_RE.match(name):
        raise ToolError("NAME_INVALID", f"name must be lowercase kebab-case: {name!r}")
    operation = (args.operation or f"op-{time.strftime('%Y%m%d-%H%M%S')}-{os.urandom(4).hex()}").strip()
    if not STAGING_ID_RE.match(operation) or operation in (".", ".."):
        raise ToolError("STAGING_ID_INVALID", f"invalid operation id: {operation!r}")
    staging_root = root / ".creator-staging"
    if staging_root.is_symlink():
        raise ToolError("STAGING_ROOT_INVALID", f"staging root must not be a symlink: {staging_root}")
    try:
        staging_root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ToolError("STAGING_ROOT_INVALID", f"cannot create staging root {staging_root}: {exc}") from exc
    if staging_root.is_symlink() or not staging_root.is_dir():
        raise ToolError("STAGING_ROOT_INVALID", f"staging root is not a directory: {staging_root}")
    operation_root = staging_root / operation
    if operation_root.is_symlink() or (operation_root.exists() and not operation_root.is_dir()):
        raise ToolError("STAGING_ROOT_INVALID", f"operation path is not a directory: {operation_root}")
    target = operation_root / name
    if target.exists() or target.is_symlink():
        raise ToolError("STAGING_EXISTS", f"staging target already exists: {target}")
    try:
        (target / ".teleagent-plugin").mkdir(parents=True, mode=0o700)
        (target / "agents").mkdir(mode=0o700)
        (target / "assets").mkdir(mode=0o700)
    except OSError as exc:
        raise ToolError("STAGING_ROOT_INVALID", f"cannot create candidate package {target}: {exc}") from exc
    if not target.resolve().is_relative_to(staging_root.resolve()):
        raise ToolError("STAGING_ROOT_INVALID", f"candidate resolved outside the staging root: {target}")
    manifest = {
        "name": name,
        "version": "1.0.0",
        "description": "",
        "create_source": "user_created",
        "agents": [f"agents/{name}.md"],
        "skills": [],
        "displayName": {"en": "", "zh": ""},
        "profession": {"en": "", "zh": ""},
        "displayDescription": {"en": "", "zh": ""},
        "categoryId": "",
        "tags": [],
        "quickPrompts": [],
        "avatar": "assets/avatar.png",
    }
    (target / MANIFEST_REL).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (target / "agents" / f"{name}.md").write_text("---\ndescription: \"\"\n---\n\n", encoding="utf-8")
    emit({"ok": True, "package": str(target), "operation": operation, "root": str(root)})


def cmd_validate(args: argparse.Namespace) -> None:
    raw = Path(args.package).expanduser()
    if raw.is_symlink():
        raise ToolError("PACKAGE_INVALID", f"package must not be a symlink: {raw}")
    pkg = raw.resolve()
    categories = load_categories(args.categories or os.environ.get("EXPERT_CREATOR_CATEGORIES") or None)
    result = validate(pkg, categories)
    emit(result, 0 if result["ok"] else 1)


def cmd_fingerprint(args: argparse.Namespace) -> None:
    raw = Path(args.package).expanduser()
    if raw.is_symlink():
        raise ToolError("PACKAGE_INVALID", f"package must not be a symlink: {raw}")
    pkg = raw.resolve()
    if not pkg.is_dir():
        raise ToolError("PACKAGE_INVALID", f"package is not a directory: {pkg}")
    manifest = load_manifest(pkg)
    skill_dirs = []
    for declared in manifest.get("skills", []) if isinstance(manifest.get("skills"), list) else []:
        try:
            skill_dirs.append(safe_relative(declared))
        except ToolError as exc:
            raise ToolError("SKILL_PATH_INVALID", f"{declared!r}: {exc.message}") from exc
    digest, hashed = fingerprint(pkg, skill_dirs)
    emit({"ok": True, "fingerprint": digest, "hashed_files": hashed})


def cmd_avatar(args: argparse.Namespace) -> None:
    try:
        from PIL import Image, ImageOps
    except ImportError as exc:
        raise ToolError("PILLOW_MISSING", "Pillow is required to resize avatars; install it or resize the image externally") from exc
    source_raw = Path(args.input).expanduser()
    if source_raw.is_symlink() or not source_raw.is_file():
        raise ToolError("AVATAR_INVALID", f"input image is not a regular file: {source_raw}")
    source = source_raw.resolve()
    output_raw = Path(args.output).expanduser()
    if output_raw.is_symlink() or output_raw.parent.is_symlink():
        raise ToolError("AVATAR_INVALID", f"output must not be a symlink: {output_raw}")
    output = output_raw.resolve()
    if output.exists() and not output.is_file():
        raise ToolError("AVATAR_INVALID", f"output is not a regular file: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    temp_paths: list[Path] = []

    def save_temp(image, suffix: str, **kwargs) -> Path:
        handle = tempfile.NamedTemporaryFile(
            prefix=".expert-avatar-", suffix=suffix, dir=output.parent, delete=False
        )
        handle.close()
        path = Path(handle.name)
        temp_paths.append(path)
        image.save(path, **kwargs)
        return path

    try:
        with Image.open(source) as image:
            rgba = image.mode in ("RGBA", "LA") or "transparency" in image.info
            image = image.convert("RGBA" if rgba else "RGB")
            square = ImageOps.fit(image, (AVATAR_SIZE, AVATAR_SIZE), method=Image.LANCZOS)
            png = save_temp(square, ".png", format="PNG", optimize=True)
            if png.stat().st_size <= AVATAR_MAX_BYTES:
                os.replace(png, output)
                emit({"ok": True, "path": str(output), "format": "png", "bytes": output.stat().st_size})
            jpeg_output = output.with_suffix(".jpg")
            rgb = square
            if rgba:
                rgb = Image.new("RGB", square.size, (255, 255, 255))
                rgb.paste(square, mask=square.getchannel("A"))
            for quality in (92, 85, 78):
                jpeg = save_temp(rgb, ".jpg", format="JPEG", quality=quality, optimize=True)
                if jpeg.stat().st_size <= AVATAR_MAX_BYTES:
                    os.replace(jpeg, jpeg_output)
                    if output != jpeg_output and output != source and output.is_file():
                        try:
                            output.unlink()
                        except OSError:
                            pass
                    emit({"ok": True, "path": str(jpeg_output), "format": "jpeg", "bytes": jpeg_output.stat().st_size})
            raise ToolError("AVATAR_BYTES", "resized avatar still exceeds 500 KB; use a simpler image")
    except ToolError:
        raise
    except (OSError, ValueError) as exc:
        raise ToolError("AVATAR_INVALID", f"cannot process avatar: {exc}") from exc
    finally:
        for path in temp_paths:
            try:
                path.unlink()
            except FileNotFoundError:
                pass


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    detect = subparsers.add_parser("detect-root")
    detect.add_argument("--root", help="explicit experts root")
    detect.set_defaults(func=cmd_detect_root)

    init = subparsers.add_parser("init")
    init.add_argument("--root", help="experts root; auto-detected when omitted")
    init.add_argument("--name", required=True)
    init.add_argument("--operation", help="staging operation id; generated when omitted")
    init.set_defaults(func=cmd_init)

    validate_parser = subparsers.add_parser("validate")
    validate_parser.add_argument("package")
    validate_parser.add_argument("--categories", help="platform category JSON file")
    validate_parser.set_defaults(func=cmd_validate)

    fingerprint_parser = subparsers.add_parser("fingerprint")
    fingerprint_parser.add_argument("package")
    fingerprint_parser.set_defaults(func=cmd_fingerprint)

    avatar = subparsers.add_parser("avatar")
    avatar.add_argument("--input", required=True)
    avatar.add_argument("--output", required=True)
    avatar.set_defaults(func=cmd_avatar)

    args = parser.parse_args()
    try:
        args.func(args)
    except ToolError as exc:
        command_error(exc)


if __name__ == "__main__":
    main()
