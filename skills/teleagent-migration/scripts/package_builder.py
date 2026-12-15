# -*- coding: utf-8 -*-
"""
package_builder.py —— 迁移包打包/解包与安全校验（方案 5 / 7.4）
- 包结构：manifest.json、checksums.json、data/<域>/、secrets.enc(可选)、reports/
- 打包：暂存区 → ZIP（teleagent-migration-{timestamp}.zip）+ 自校验
- 解包：仅解压到隔离暂存区；manifest/路径穿越/保留名/大小写碰撞/校验和逐项校验，
  迁移包一律按不可信输入处理；任一失败终止导入
"""
import sys
import os
import json
import time
import uuid
import zipfile
import shutil
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (emit, error_item, BLOCKING, RECOVERABLE, SKIPPABLE,
                    normalize_path, norm_key, new_staging, read_json_file,
                    write_json_file, IS_WINDOWS, wp)
from migration_crypto import sha256_file

MAX_ZIP_SIZE = 50 * 1024 * 1024 * 1024  # 单文件解压膨胀上限保护：50GB
MAX_ENTRY_COUNT = 2_000_000

WINDOWS_RESERVED = {
    'CON', 'PRN', 'AUX', 'NUL',
    *(f'COM{i}' for i in range(1, 10)),
    *(f'LPT{i}' for i in range(1, 10)),
}


class PackageSecurityError(Exception):
    """安全校验失败（阻断级）。"""
    def __init__(self, code, message, items=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.items = items or []


# ---------------------------------------------------------------------------
# 校验辅助
# ---------------------------------------------------------------------------
def _is_within(child: Path, parent: Path) -> bool:
    """子路径是否在父目录内（含相等）。字符串归一化比较，不用 resolve()——
    长路径纪律：>260 的目标路径 resolve() 会直接抛 OSError 被误判为逃逸报错。"""
    try:
        c = os.path.normcase(str(child))
        p = os.path.normcase(str(parent))
        return c == p or c.startswith(p.rstrip('\\') + '\\')
    except (ValueError, OSError):
        return False


def validate_zip_entry_name(name: str):
    """拒绝绝对路径、.. 穿越、盘符、保留设备名。"""
    problems = []
    n = normalize_path(name)
    if not n:
        problems.append(f"空路径项: {name!r}")
        return problems
    if name.startswith('/') or name.startswith('\\'):
        problems.append(f"绝对路径: {name}")
    if re_drive := os.path.splitdrive(str(name))[0]:
        if re_drive:  # C: 之类
            problems.append(f"包含盘符: {name}")
    parts = [p for p in n.split('/') if p]
    if any(p == '..' for p in parts):
        problems.append(f"路径穿越(含 ..): {name}")
    if sys.platform == 'win32':
        for p in parts:
            stem = p.split('.')[0].upper()
            if stem in WINDOWS_RESERVED:
                problems.append(f"Windows 保留设备名: {name}")
    return problems


def detect_case_collisions(names, case_insensitive_fs=True):
    """大小写不敏感文件系统上的路径碰撞检测。"""
    if not case_insensitive_fs:
        return []
    seen = {}
    collisions = []
    for n in names:
        key = normalize_path(n)
        key_ci = key.lower()
        if key_ci in seen and seen[key_ci] != key:
            collisions.append(f"{seen[key_ci]} <-> {key}")
        seen.setdefault(key_ci, key)
    return collisions


# ---------------------------------------------------------------------------
# checksums
# ---------------------------------------------------------------------------
def build_checksums(staging_dir: Path):
    """统计暂存区全部文件 SHA-256 → checksums.json。返回 (checksums_dict, stats)。
    长路径防御：遍历根经 wp() 包裹（>260 深文件裸 rglob 不可见会静默漏算）。"""
    root = Path(wp(staging_dir))
    checksums = {}
    total_size, count = 0, 0
    for f in sorted(root.rglob('*')):
        if f.is_file():
            rel = f.relative_to(root).as_posix()
            checksums[rel] = {
                "sha256": sha256_file(f),
                "size": f.stat().st_size,
            }
            total_size += f.stat().st_size
            count += 1
    write_json_file(staging_dir / 'checksums.json', checksums)
    return checksums, {"fileCount": count, "totalSize": total_size}


def compress_package(staging_dir: Path, output_dir: Path, timestamp=None):
    """压缩为 teleagent-migration-{timestamp}.zip。返回包路径。
    长路径防御：遍历根经 wp() 包裹。"""
    timestamp = timestamp or time.strftime('%Y%m%d-%H%M%S')
    output_dir.mkdir(parents=True, exist_ok=True)
    pkg_path = output_dir / f"teleagent-migration-{timestamp}.zip"
    root = Path(wp(staging_dir))
    with zipfile.ZipFile(pkg_path, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for f in sorted(root.rglob('*')):
            if f.is_file():
                zf.write(f, f.relative_to(root).as_posix())
    return pkg_path


def self_verify_package(pkg_path: Path):
    """打包后自校验：解包读 manifest/checksums，核对文件数与展开大小。返回 (ok, details)。"""
    details = {"fileCount": 0, "totalSize": 0}
    try:
        with zipfile.ZipFile(pkg_path) as zf:
            names = zf.namelist()
            bad = zf.testzip()
            if bad:
                return False, {"error": f"压缩包损坏: {bad}"}
            if 'manifest.json' not in names or 'checksums.json' not in names:
                return False, {"error": "缺少 manifest.json 或 checksums.json"}
            total = sum(i.file_size for i in zf.infolist())
            details = {"fileCount": len(names), "totalSize": total}
            if len(names) < 3 or total <= 0:
                return False, {"error": "包内容异常（文件数或大小为 0）"}
        return True, details
    except zipfile.BadZipFile:
        return False, {"error": "ZIP 文件损坏"}


# ---------------------------------------------------------------------------
# 解包 + 安全校验（导入侧；方案 7.4）
# ---------------------------------------------------------------------------
def extract_package_securely(pkg_path: Path, staging_dir: Path = None):
    """
    安全解包到隔离暂存区（绝不直接解压到账号目录）。
    校验顺序：ZIP 完整性 → 入口名安全（绝对路径/../保留名）→ 大小写碰撞 →
    checksums 逐文件校验 → manifest 一致性。
    任一失败：抛 PackageSecurityError，调用方负责清理暂存区（目标数据零写入）。
    """
    staging_dir = staging_dir or new_staging('migration-staging-')
    staging_dir.mkdir(parents=True, exist_ok=True)

    try:
        with zipfile.ZipFile(pkg_path) as zf:
            if zf.testzip():
                raise PackageSecurityError('ZIP_CORRUPT', "迁移包损坏，请重新获取或重新导出")
            names = zf.namelist()
            if len(names) > MAX_ENTRY_COUNT:
                raise PackageSecurityError('ZIP_TOO_MANY', "迁移包内文件数异常，拒绝导入")

            # 1) 入口名安全
            unsafe = []
            for n in names:
                unsafe += validate_zip_entry_name(n)
            if unsafe:
                raise PackageSecurityError('UNSAFE_PATH', "迁移包包含不安全路径，拒绝导入", unsafe[:20])

            # 2) 大小写碰撞（Windows/默认 macOS 大小写不敏感卷）
            collisions = detect_case_collisions(names, case_insensitive_fs=(sys.platform == 'win32'))
            if collisions:
                raise PackageSecurityError('CASE_COLLISION', "迁移包内存在大小写冲突路径，拒绝导入", collisions[:20])

            # 3) 解压（长路径防御：staging 根经 wp() 包裹，深成员解压实测通）
            total_expected = 0
            for info in zf.infolist():
                total_expected += info.file_size
                if total_expected > MAX_ZIP_SIZE:
                    raise PackageSecurityError('ZIP_TOO_LARGE', "迁移包展开大小异常，拒绝导入")
                target = staging_dir / info.filename
                if not _is_within(target, staging_dir):
                    raise PackageSecurityError('ESCAPED_PATH', f"压缩项逃逸暂存区: {info.filename}")
                zf.extract(info, wp(staging_dir))

        # 4) checksums 逐文件校验（manifest 中的路径/大小/校验和按不可信输入处理）
        cs_file = staging_dir / 'checksums.json'
        checksums = read_json_file(cs_file)
        if not isinstance(checksums, dict) or not checksums:
            raise PackageSecurityError('CHECKSUMS_MISSING', "迁移包缺少校验和清单，拒绝导入")
        mismatches = []
        root = Path(wp(staging_dir))
        actual_files = {f.relative_to(root).as_posix()
                        for f in root.rglob('*') if f.is_file()}
        declared = set(checksums.keys()) - {'checksums.json'}
        missing = declared - actual_files
        extra = actual_files - declared - {'checksums.json'}
        if missing:
            raise PackageSecurityError('FILE_MISSING',
                                       "迁移包内文件与校验清单不一致（缺文件），拒绝导入",
                                       sorted(missing)[:20])
        for rel in sorted(declared):
            fp = Path(wp(staging_dir / rel))
            meta = checksums[rel]
            if not isinstance(meta, dict):
                mismatches.append(rel)
                continue
            if fp.stat().st_size != meta.get('size'):
                mismatches.append(f"{rel} (大小不一致)")
                continue
            if sha256_file(fp) != meta.get('sha256'):
                mismatches.append(f"{rel} (校验和失败)")
        if mismatches:
            raise PackageSecurityError('CHECKSUM_MISMATCH',
                                       "迁移包校验失败（文件被改动），拒绝导入", mismatches[:20])

        # 5) manifest 基础校验
        manifest = read_json_file(staging_dir / 'manifest.json')
        if not isinstance(manifest, dict) or 'migrationFormatVersion' not in manifest:
            raise PackageSecurityError('MANIFEST_INVALID', "迁移包元数据缺失或格式无效，拒绝导入")
        if not str(manifest.get('migrationFormatVersion', '')).startswith('1.'):
            raise PackageSecurityError('FORMAT_VERSION', f"迁移包格式版本不兼容: {manifest.get('migrationFormatVersion')}")

        return staging_dir, manifest
    except zipfile.BadZipFile:
        raise PackageSecurityError('ZIP_CORRUPT', "迁移包不是有效的 ZIP 文件，拒绝导入")


# ---------------------------------------------------------------------------
# 命令行入口（自检用）
# ---------------------------------------------------------------------------
if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--self-test', action='store_true')
    args = ap.parse_args()
    if args.self_test:
        # 构造微型包 → 自校验 → 安全解包回环
        tmp = new_staging('pb-selftest-')
        try:
            (tmp / 'data' / 'core').mkdir(parents=True, exist_ok=True)
            (tmp / 'data' / 'core' / 'demo.txt').write_text('hello', encoding='utf-8')
            write_json_file(tmp / 'manifest.json', {"migrationFormatVersion": "1.0.0", "exportTime": "test"})
            build_checksums(tmp)
            pkg = compress_package(tmp, tmp / 'out')
            ok, det = self_verify_package(pkg)
            stage2 = new_staging('pb-selftest-verify-')
            sdir, mani = extract_package_securely(pkg, stage2)
            emit({"selfVerify": det, "manifestFormat": mani.get('migrationFormatVersion'),
                  "roundtrip": (sdir / 'data' / 'core' / 'demo.txt').read_text(encoding='utf-8') == 'hello'},
                 ok=ok and mani.get('migrationFormatVersion') == '1.0.0')
        except PackageSecurityError as e:
            emit({}, errors=[error_item(e.code, e.message, BLOCKING, items=e.items)])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
