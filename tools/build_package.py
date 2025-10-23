#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Anki 插件打包脚本（.ankiaddon）

功能概述：
- 按 Anki 官方规范打包（.ankiaddon 本质是 zip，且不包含顶层目录）
- 打包前清理：__pycache__、*.pyc、.DS_Store 等
- 仅打包必需内容：入口文件/核心代码/配置/清单/运行时资源
- 校验必需文件是否存在：__init__.py、manifest.json、config.json
- 支持生成带版本号的文件名，例如 myaddon-v1.0.0.ankiaddon
- 输出位置：项目根目录

参考文档：
- 官方文档（Sharing outside AnkiWeb）：https://addon-docs.ankiweb.net/sharing.html
  核心要点：
  * .ankiaddon 是 zip；
  * 压缩包内不应含顶层目录；
  * 在 AnkiWeb 外分发必须包含 manifest.json，至少包含 keys: package, name；可选 conflicts, mod；

使用示例：
- python3 tools/build_package.py --version 1.0.0
- python3 tools/build_package.py --name ai_english_reading_optimizer --version 1.2.3
- 指定输出名（不含扩展名）：python3 tools/build_package.py --output ai_optimizer --version 0.9.0

注意：
- 本项目不存在 src/ 目录，脚本将默认打包 core/、ui/、utils/ 作为源代码目录。
- 如需额外包含资源（例如 assets/、resources/），可使用 --extra-dirs 参数添加。
"""

from __future__ import annotations
import argparse
import json
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INCLUDE_FILES = [
    "__init__.py",        # 插件入口
    "manifest.json",      # 插件清单（AnkiWeb 之外分发时必须）
    "config.json",        # 运行时配置
]
# 本仓库不存在 src/，因此默认包含核心代码目录
DEFAULT_INCLUDE_DIRS = [
    "core",
    "ui",
    "utils",
]
EXCLUDE_DIRS = {
    "tools", "test", "tests", "docs", "logs", ".git", "__pycache__"
}
EXCLUDE_FILE_PATTERNS = [
    r"\.pyc$",
    r"\.pyo$",
    r"\.DS_Store$",
    r"^README(\..*)?$",
    r"^LICENSE(\..*)?$",
    r"^\.gitignore$",
    r"^requirements-.*\.txt$",
]


def _matches_any_pattern(name: str, patterns: list[str]) -> bool:
    for pat in patterns:
        if re.search(pat, name):
            return True
    return False


def clean_tree_for_packaging(root: Path) -> None:
    """删除常见临时文件/目录。只在 staging 目录内操作，安全。"""
    for p in list(root.rglob("*")):
        try:
            if p.is_dir() and p.name == "__pycache__":
                shutil.rmtree(p, ignore_errors=True)
            elif p.is_file() and _matches_any_pattern(p.name, EXCLUDE_FILE_PATTERNS):
                p.unlink(missing_ok=True)
        except Exception:
            # 清理失败不应中断打包
            pass


def validate_required_files(repo_root: Path, includes_files: list[str]) -> None:
    missing = []
    for fname in ["__init__.py", "manifest.json", "config.json"]:
        if fname in includes_files:
            if not (repo_root / fname).exists():
                missing.append(fname)
        else:
            # 即使调用者移除了默认包含，仍建议提示
            if not (repo_root / fname).exists():
                missing.append(fname)
    if missing:
        raise FileNotFoundError(
            "缺少必需文件: " + ", ".join(missing) + "\n"
            "请创建上述文件后再打包（manifest.json 至少包含 'package' 与 'name'）。\n"
            "参考: https://addon-docs.ankiweb.net/sharing.html"
        )


def read_manifest(repo_root: Path) -> dict:
    mpath = repo_root / "manifest.json"
    if not mpath.exists():
        return {}
    try:
        return json.loads(mpath.read_text(encoding="utf-8"))
    except Exception:
        return {}


def infer_dist_name(manifest: dict, cli_name: str | None) -> str:
    # 规范：优先使用 CLI --name，其次 manifest.package，其次 manifest.name，最后用目录名
    if cli_name:
        return cli_name
    if isinstance(manifest, dict):
        pkg = manifest.get("package")
        if isinstance(pkg, str) and pkg.strip():
            return pkg.strip()
        nm = manifest.get("name")
        if isinstance(nm, str) and nm.strip():
            # name 通常包含空格，尽量转为下划线
            return re.sub(r"\s+", "_", nm.strip())
    return REPO_ROOT.name


def infer_version(cli_version: str | None, manifest: dict) -> str:
    # 官方 manifest 未强制 version 字段，若 CLI 未提供：
    # 1) 尝试 manifest.version；2) 尝试 config.json 中 version；3) 使用日期版本
    if cli_version:
        return cli_version

    if isinstance(manifest, dict):
        v = manifest.get("version")
        if isinstance(v, str) and v.strip():
            return v.strip()

    # 尝试从 config.json 提取
    cfg = REPO_ROOT / "config.json"
    if cfg.exists():
        try:
            j = json.loads(cfg.read_text(encoding="utf-8"))
            v = j.get("version")
            if isinstance(v, str) and v.strip():
                return v.strip()
        except Exception:
            pass

    # 退化为日期型
    import datetime as _dt
    return _dt.datetime.now().strftime("%Y%m%d%H%M%S")


def copy_includes_to_staging(repo_root: Path, staging: Path, include_files: list[str], include_dirs: list[str], extra_dirs: list[str]) -> None:
    # 文件
    for fname in include_files:
        src = repo_root / fname
        if src.exists():
            dst = staging / fname
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
    # 目录（合并默认 + 额外）
    dir_list = list(dict.fromkeys(include_dirs + extra_dirs))
    for dname in dir_list:
        src_dir = repo_root / dname
        if not src_dir.exists():
            continue
        # 过滤排除目录名
        if src_dir.name in EXCLUDE_DIRS:
            continue
        dst_dir = staging / dname
        shutil.copytree(src_dir, dst_dir, dirs_exist_ok=True)

    # 清理 staging 内的多余内容
    clean_tree_for_packaging(staging)


def zip_as_ankiaddon(staging_root: Path, out_path: Path) -> None:
    """将 staging_root 内部的内容（不含根目录）直接写入 zip 顶层。"""
    with ZipFile(out_path, "w", compression=ZIP_DEFLATED) as zf:
        for p in staging_root.rglob("*"):
            if p.is_dir():
                continue
            # 归档名为相对 staging 根的路径，确保不含顶层目录
            arc = p.relative_to(staging_root)
            zf.write(p, arcname=str(arc))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Anki 插件打包工具（.ankiaddon）")
    parser.add_argument("--name", help="包名（默认取 manifest.package 或 manifest.name）")
    parser.add_argument("--version", help="版本号（默认取 manifest.version 或 config.json.version，找不到则用时间戳）")
    parser.add_argument("--output", help="输出文件前缀名（默认使用包名）")
    parser.add_argument("--extra-dirs", nargs="*", default=[], help="额外要包含的目录（空格分隔）")
    parser.add_argument("--dry-run", action="store_true", help="仅打印将要打包的内容，不生成文件")

    args = parser.parse_args(argv)

    repo_root = REPO_ROOT
    manifest = read_manifest(repo_root)

    # 校验必需文件
    validate_required_files(repo_root, DEFAULT_INCLUDE_FILES)

    name = infer_dist_name(manifest, args.name)
    version = infer_version(args.version, manifest)
    out_prefix = args.output or name
    out_filename = f"{out_prefix}-v{version}.ankiaddon"
    out_path = repo_root / out_filename

    # 建立 staging 目录
    build_root = repo_root / "build"
    staging = build_root / "package_staging"
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)

    # 复制文件/目录
    copy_includes_to_staging(
        repo_root,
        staging,
        include_files=DEFAULT_INCLUDE_FILES,
        include_dirs=DEFAULT_INCLUDE_DIRS,
        extra_dirs=args.extra_dirs,
    )

    # 打印拟打包内容
    if args.dry_run:
        print("即将打包以下文件/目录（相对于项目根）：")
        for p in sorted(staging.rglob("*")):
            if p.is_file():
                print(" -", p.relative_to(staging))
        return 0

    # 生成 .ankiaddon（Zip）
    out_path.parent.mkdir(parents=True, exist_ok=True)
    zip_as_ankiaddon(staging, out_path)

    # 清理 staging
    try:
        shutil.rmtree(staging, ignore_errors=True)
    except Exception:
        pass

    print(f"✅ 打包完成：{out_path}")
    print("提示：.ankiaddon 本质是 zip，压缩包内不应包含顶层目录（已处理）")
    print("说明：在 AnkiWeb 之外分发时，需要 manifest.json 至少包含 'package' 与 'name'")
    return 0


if __name__ == "__main__":
    sys.exit(main())

