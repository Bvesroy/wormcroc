#!/usr/bin/env python3
"""Amalgamate the modular wormcroc package into a single-file executable.

Generates:
  - /Users/bves/wormcroc/wormcroc.py
  - /Users/bves/wormcroc/SHA256SUMS

Usage:
  python3 scripts/build_single.py          # build wormcroc.py and SHA256SUMS
  python3 scripts/build_single.py --check  # verify both are up to date and runnable
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PKG_DIR = ROOT / "wormcroc"
OUTPUT_PY = ROOT / "wormcroc.py"
OUTPUT_SUMS = ROOT / "SHA256SUMS"

MODULE_ORDER = [
    "utils.py",
    "config.py",
    "store.py",
    "chunking.py",
    "security.py",
    "engines.py",
    "shortlink.py",
    "receive.py",
    "deeplink.py",
    "qr.py",
    "connectivity.py",
    "adapters/base.py",
    "adapters/croc.py",
    "adapters/wormhole.py",
    "adapters/fsend.py",
    "adapters/lightning.py",
    "adapters/localsend.py",
    "adapters/syncthing.py",
    "adapters/filepizza.py",
    "adapters/__init__.py",
    "routing.py",
    "benchmark.py",
    "queue_mgr.py",
    "daemon.py",
    "dashboard.py",
    "updater.py",
    "cli.py",
]

CHECKSUM_FILES = [
    "wormcroc.py",
    "install.sh",
    "install.ps1",
]


def read_version() -> str:
    """Extract __version__ from wormcroc/__init__.py."""
    init_path = PKG_DIR / "__init__.py"
    tree = ast.parse(init_path.read_text(encoding="utf-8"), filename=str(init_path))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "__version__":
                    if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                        return node.value.value
    raise RuntimeError(f"Could not find __version__ in {init_path}")


def _is_main_guard(node: ast.stmt) -> bool:
    """Return True if AST node is `if __name__ == '__main__':`."""
    if not isinstance(node, ast.If):
        return False
    test = node.test
    if not isinstance(test, ast.Compare) or len(test.ops) != 1 or len(test.comparators) != 1:
        return False
    left, op, right = test.left, test.ops[0], test.comparators[0]
    if not isinstance(op, ast.Eq):
        return False
    return (
        isinstance(left, ast.Name)
        and left.id == "__name__"
        and isinstance(right, ast.Constant)
        and right.value == "__main__"
    )


def _is_docstring(node: ast.stmt) -> bool:
    """Return True if AST node is a standalone string expression."""
    return (
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    )


def _format_import(name: str, asname: str | None) -> str:
    return f"import {name} as {asname}" if asname else f"import {name}"


def _format_from_import(module: str, names: list[tuple[str, str | None]]) -> str:
    parts = [f"{n} as {a}" if a else n for n, a in names]
    return f"from {module} import {', '.join(parts)}"


def process_module(
    path: Path,
    plain_imports: dict[tuple[str, str | None], None],
    from_imports: dict[str, dict[tuple[str, str | None], None]],
) -> str:
    """Strip module docstring/imports/__main__ guard and return remaining source."""
    source = path.read_text(encoding="utf-8")
    lines = source.splitlines()
    tree = ast.parse(source, filename=str(path))

    skip_ranges: list[tuple[int, int]] = []

    for idx, node in enumerate(tree.body):
        if idx == 0 and _is_docstring(node):
            skip_ranges.append((node.lineno, node.end_lineno or node.lineno))
            continue

        if isinstance(node, ast.Import):
            skip = False
            for alias in node.names:
                if alias.name == "wormcroc" or alias.name.startswith("wormcroc."):
                    skip = True
                else:
                    plain_imports[(alias.name, alias.asname)] = None
            if skip or True:
                skip_ranges.append((node.lineno, node.end_lineno or node.lineno))
            continue

        if isinstance(node, ast.ImportFrom):
            skip_ranges.append((node.lineno, node.end_lineno or node.lineno))
            if node.module == "__future__":
                continue
            if node.level > 0:
                continue
            if node.module and (node.module == "wormcroc" or node.module.startswith("wormcroc.")):
                continue
            if node.module:
                bucket = from_imports.setdefault(node.module, {})
                for alias in node.names:
                    bucket[(alias.name, alias.asname)] = None
            continue

        if _is_main_guard(node):
            skip_ranges.append((node.lineno, node.end_lineno or node.lineno))
            continue

    skip_lines: set[int] = set()
    for start, end in skip_ranges:
        for ln in range(start, end + 1):
            skip_lines.add(ln)

    # Replace any nested relative imports (`from .foo import ...` inside functions)
    # since all module symbols live in the single-file global namespace.
    nested_replacements: dict[int, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level > 0:
            start_ln = node.lineno
            end_ln = node.end_lineno or start_ln
            if start_ln in skip_lines:
                continue
            indent = lines[start_ln - 1][: len(lines[start_ln - 1]) - len(lines[start_ln - 1].lstrip())]
            if node.module is None:
                stmts = [
                    f"{indent}{alias.asname or alias.name} = sys.modules[__name__]"
                    for alias in node.names
                    if alias.name != "*"
                ]
                nested_replacements[start_ln] = "\n".join(stmts) if stmts else f"{indent}pass"
            else:
                stmts = [
                    f"{indent}{alias.asname} = {alias.name}"
                    for alias in node.names
                    if alias.asname
                ]
                nested_replacements[start_ln] = "\n".join(stmts) if stmts else f"{indent}pass"
            for ln in range(start_ln + 1, end_ln + 1):
                skip_lines.add(ln)

    kept: list[str] = []
    for idx, line in enumerate(lines, start=1):
        if idx in skip_lines:
            continue
        if idx in nested_replacements:
            kept.append(nested_replacements[idx])
        else:
            kept.append(line)
    body = "\n".join(kept).strip("\n")
    return body


def _find_colliding_private_defs(mod_paths: list[tuple[str, Path]]) -> dict[str, set[str]]:
    """Find top-level `_private` defs/classes that appear in multiple modules."""
    owners: dict[str, list[str]] = {}
    for mod_name, path in mod_paths:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if node.name.startswith("_") and not node.name.startswith("__"):
                    owners.setdefault(node.name, []).append(mod_name)
    per_mod: dict[str, set[str]] = {}
    for sym, mods in owners.items():
        if len(mods) > 1:
            for mod_name in mods:
                per_mod.setdefault(mod_name, set()).add(sym)
    return per_mod


def _mangle_private_defs(mod_name: str, body: str, symbols: set[str]) -> str:
    """Rename colliding `_private` top-level symbols uniquely for *mod_name*."""
    if not symbols:
        return body
    tag = re.sub(r"[^a-zA-Z0-9]+", "_", mod_name.removesuffix(".py")).strip("_")
    for sym in sorted(symbols, key=len, reverse=True):
        body = re.sub(rf"(?<!\.)\b{re.escape(sym)}\b", f"_{tag}_{sym.lstrip('_')}", body)
    return body


def build_amalgamation() -> str:
    """Build the complete single-file wormcroc.py content."""
    version = read_version()
    plain_imports: dict[tuple[str, str | None], None] = {}
    from_imports: dict[str, dict[tuple[str, str | None], None]] = {}

    mod_paths: list[tuple[str, Path]] = []
    for mod_name in MODULE_ORDER:
        mod_path = PKG_DIR / mod_name
        if not mod_path.is_file():
            raise FileNotFoundError(f"Missing module: {mod_path}")
        mod_paths.append((mod_name, mod_path))

    collisions = _find_colliding_private_defs(mod_paths)

    sections: list[tuple[str, str]] = []
    for mod_name, mod_path in mod_paths:
        body = process_module(mod_path, plain_imports, from_imports)
        body = _mangle_private_defs(mod_name, body, collisions.get(mod_name, set()))
        sections.append((mod_name, body))

    # Deterministic, deduplicated import block
    import_lines: list[str] = []
    for name, asname in sorted(plain_imports.keys()):
        import_lines.append(_format_import(name, asname))
    for module in sorted(from_imports.keys()):
        names = sorted(from_imports[module].keys())
        import_lines.append(_format_from_import(module, names))

    header = [
        "#!/usr/bin/env python3",
        "# -*- coding: utf-8 -*-",
        '"""',
        "wormcroc - one command for croc and magic-wormhole.",
        "",
        "  https://github.com/Bvesroy/wormcroc",
        "",
        "Single-file build generated by scripts/build_single.py from wormcroc/.",
        "Needs Python 3.8+ and at least one of `croc` / `wormhole` installed.",
        'Optional `segno` package enables QR code generation. MIT licensed.',
        '"""',
        "",
        "from __future__ import annotations",
        "",
        *import_lines,
        "",
        f'__version__ = "{version}"',
        "",
    ]

    parts = ["\n".join(header)]
    for mod_name, body in sections:
        banner = f"# {'=' * 74}\n# {mod_name}\n# {'=' * 74}\n\n"
        parts.append(banner + body + "\n")

    footer = (
        "\nif __name__ == \"__main__\":\n"
        "    try:\n"
        "        sys.exit(main())\n"
        "    except KeyboardInterrupt:\n"
        "        print(\"\\n  interrupted\", file=sys.stderr)\n"
        "        sys.exit(130)\n"
    )
    parts.append(footer)

    return "\n".join(parts)


def compute_sha256(path: Path) -> str:
    """Return hex SHA-256 digest of a file."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def build_checksums(single_bytes: bytes | None = None) -> str:
    """Generate SHA256SUMS content for wormcroc.py, install.sh, and install.ps1."""
    lines: list[str] = []
    for name in CHECKSUM_FILES:
        path = ROOT / name
        if name == "wormcroc.py" and single_bytes is not None:
            digest = hashlib.sha256(single_bytes).hexdigest()
            lines.append(f"{digest}  {name}")
        elif path.is_file():
            lines.append(f"{compute_sha256(path)}  {name}")
    return "\n".join(lines) + "\n"


def run_check() -> int:
    """Verify wormcroc.py and SHA256SUMS are up to date and runnable."""
    expected_py = build_amalgamation()
    expected_bytes = expected_py.encode("utf-8")

    if not OUTPUT_PY.is_file():
        print(f"ERROR: {OUTPUT_PY} does not exist. Run scripts/build_single.py.", file=sys.stderr)
        return 1

    actual_py = OUTPUT_PY.read_text(encoding="utf-8")
    if actual_py != expected_py:
        print(
            f"ERROR: {OUTPUT_PY} is out of date with wormcroc/. Run scripts/build_single.py.",
            file=sys.stderr,
        )
        return 1

    expected_sums = build_checksums(expected_bytes)
    if not OUTPUT_SUMS.is_file():
        print(f"ERROR: {OUTPUT_SUMS} does not exist. Run scripts/build_single.py.", file=sys.stderr)
        return 1

    actual_sums = OUTPUT_SUMS.read_text(encoding="utf-8")
    if actual_sums != expected_sums:
        print(
            f"ERROR: {OUTPUT_SUMS} is out of date. Run scripts/build_single.py.",
            file=sys.stderr,
        )
        return 1

    compile(expected_py, str(OUTPUT_PY), "exec")
    proc = subprocess.run(
        [sys.executable, str(OUTPUT_PY), "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        print(
            f"ERROR: `{OUTPUT_PY} --version` failed ({proc.returncode}): {proc.stderr}",
            file=sys.stderr,
        )
        return 1

    print(f"OK: {OUTPUT_PY.name} and {OUTPUT_SUMS.name} are up to date ({proc.stdout.strip()}).")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build single-file wormcroc.py and SHA256SUMS.")
    parser.add_argument(
        "--check",
        action="store_true",
        help="Verify wormcroc.py and SHA256SUMS are up to date without modifying them.",
    )
    args = parser.parse_args(argv)

    if args.check:
        return run_check()

    content = build_amalgamation()
    compile(content, str(OUTPUT_PY), "exec")
    content_bytes = content.encode("utf-8")
    OUTPUT_PY.write_bytes(content_bytes)
    if os.name != "nt":
        OUTPUT_PY.chmod(0o755)

    sums = build_checksums(content_bytes)
    OUTPUT_SUMS.write_text(sums, encoding="utf-8")

    proc = subprocess.run(
        [sys.executable, str(OUTPUT_PY), "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        print(
            f"ERROR: `{OUTPUT_PY} --version` failed ({proc.returncode}): {proc.stderr}",
            file=sys.stderr,
        )
        return 1

    print(f"Built {OUTPUT_PY} ({len(content_bytes)} bytes) and {OUTPUT_SUMS} ({proc.stdout.strip()})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
