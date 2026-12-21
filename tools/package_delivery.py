"""生成干净可迁移的交付压缩包 dist/desk-safety-delivery.zip（纯标准库）。

自动排除临时构建目录与私有测试素材（build/、__pycache__/、*.pyc、DeskSafety.spec、
批处理图片/、dist/*.zip），保留完整源码、数据、测试、文档、脚本及独立 dist/DeskSafety.exe。
"""
import argparse
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

EXCLUDED_DIRS = {"build", "__pycache__", ".git", ".venv", "venv", ".pytest_cache", "批处理图片"}
EXCLUDED_FILES = {"DeskSafety.spec"}
EXCLUDED_SUFFIXES = {".pyc", ".pyo", ".zip"}


def should_include(rel_path: Path, include_extra: set[str]) -> bool:
    parts = rel_path.parts
    for part in parts[:-1]:
        if part in EXCLUDED_DIRS and part not in include_extra:
            return False
    name = rel_path.name
    if name in EXCLUDED_FILES:
        return False
    if rel_path.suffix.lower() in EXCLUDED_SUFFIXES:
        return False
    # dist/ 目录下只打包 DeskSafety.exe
    if parts[0] == "dist" and name != "DeskSafety.exe":
        return False
    return True


def build_delivery_zip(output_zip: Path, include_extra: set[str] | None = None) -> tuple[int, int]:
    extra = include_extra or set()
    output_zip.parent.mkdir(parents=True, exist_ok=True)
    if output_zip.exists():
        output_zip.unlink()

    files = []
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT)
        if should_include(rel, extra):
            files.append((path, rel))

    with zipfile.ZipFile(output_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for abs_path, rel in files:
            arcname = Path("desk-safety") / rel
            zf.write(abs_path, arcname.as_posix())

    return len(files), output_zip.stat().st_size


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="生成干净的 desk-safety 交付压缩包")
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT / "dist" / "desk-safety-delivery.zip",
        help="输出 ZIP 路径（默认 dist/desk-safety-delivery.zip）",
    )
    parser.add_argument(
        "--include-extra",
        nargs="*",
        default=[],
        help="额外包含的顶层目录名（默认排除 批处理图片 等私有目录）",
    )
    args = parser.parse_args(argv)

    exe_path = ROOT / "dist" / "DeskSafety.exe"
    if not exe_path.is_file():
        print("警告：未找到 dist/DeskSafety.exe，交付包将不含独立 EXE！", file=sys.stderr)

    count, size_bytes = build_delivery_zip(args.output, set(args.include_extra))
    print(f"打包完成：{args.output}")
    print(f"包含文件数：{count} 个，压缩包大小：{size_bytes / (1024 * 1024):.2f} MB")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    raise SystemExit(main())
