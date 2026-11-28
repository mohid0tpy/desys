#!/usr/bin/env python3
"""
Connect an app's code to its desys design tokens, safely.

  scan   report only: is tokens.css imported, which hard-coded colors exist, and
         the nearest token for each (never writes)
  wire   add one import of tokens.css to the app entry file
  apply  replace hard-coded colors with var(--color-*) using a reviewed color map

Safety, enforced here (not left to the caller):
  - wire/apply are dry runs unless --write is given; the dry run prints every change
  - refuses to write on main, master or develop, or outside a git repository
  - refuses to write a file that already has uncommitted changes (--allow-dirty overrides)
  - apply changes only style files (.css .scss .sass .less) unless --include-js;
    in JS a color can feed a canvas or a calculation, where var() does not work
  - only exact hex values listed in the color map are replaced; nothing is guessed
  - never commits, pushes, deletes or renames anything; undo with `git checkout -- <files>`

Standard library only.
"""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

STYLE_EXT = {".css", ".scss", ".sass", ".less"}
JS_EXT = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte"}
SKIP_DIRS = {"node_modules", "dist", "build", ".git", ".next", "out", "coverage",
             "design-system", "vendor", ".cache"}
PROTECTED_BRANCHES = {"main", "master", "develop"}
HEX_RE = re.compile(r"(?<![\w&])#([0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3})(?![0-9a-zA-Z_-])")
ENTRY_CANDIDATES = [
    "src/index.js", "src/index.jsx", "src/index.ts", "src/index.tsx",
    "src/main.js", "src/main.jsx", "src/main.ts", "src/main.tsx",
    "app/layout.tsx", "app/layout.jsx", "app/layout.js",
    "src/app/layout.tsx", "src/app/layout.jsx",
    "pages/_app.tsx", "pages/_app.jsx", "pages/_app.js",
    "src/pages/_app.tsx", "src/pages/_app.jsx",
]


def die(msg: str, code: int = 2):
    print(f"STOP: {msg}", file=sys.stderr)
    sys.exit(code)


def git(root: Path, *args) -> str:
    res = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip())
    return res.stdout.strip()


def guard_write(root: Path, files: list, allow_dirty: bool):
    try:
        git(root, "rev-parse", "--is-inside-work-tree")
    except (RuntimeError, FileNotFoundError):
        die("not a git repository; changes could not be reviewed or undone")
    branch = git(root, "branch", "--show-current")
    if branch in PROTECTED_BRANCHES or not branch:
        die(f"on branch '{branch or 'detached HEAD'}'. Create a working branch first "
            "(for example: git switch -c chore/desys-tokens)")
    if allow_dirty:
        return
    dirty = []
    for f in files:
        rel = str(Path(f).relative_to(root))
        if git(root, "status", "--porcelain", "--", rel):
            dirty.append(rel)
    if dirty:
        die("these files have uncommitted changes, so an undo would lose your work: "
            + ", ".join(dirty) + " (commit or stash them, or pass --allow-dirty)")


def find_studio(root: Path) -> Path:
    found = sorted((root / "design-system").glob("*/studio.json"))
    if not found:
        die("no design-system/*/studio.json here; run /desys:studio first")
    if len(found) > 1:
        die("several design systems found: " + ", ".join(str(p.parent.name) for p in found)
            + "; pass --slug")
    return found[0].parent


def load_tokens(ds_dir: Path) -> dict:
    """Return {css var name: hex} for color tokens in tokens.css."""
    css = (ds_dir / "tokens.css").read_text(encoding="utf-8")
    return {m.group(1): m.group(2).upper()
            for m in re.finditer(r"(--color-[a-z0-9-]+):\s*(#[0-9A-Fa-f]{6})\s*;", css)}


def norm_hex(h: str):
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        return None  # 8-digit (alpha) colors are reported, never replaced
    return "#" + h.upper()


def rgb(h: str):
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


def distance(a: str, b: str) -> float:
    (r1, g1, b1), (r2, g2, b2) = rgb(a), rgb(b)
    rm = (r1 + r2) / 2  # "redmean" weighted RGB distance, 0..~765
    return ((2 + rm / 256) * (r1 - r2) ** 2 + 4 * (g1 - g2) ** 2 + (2 + (255 - rm) / 256) * (b1 - b2) ** 2) ** 0.5


def source_files(root: Path, include_js: bool):
    exts = STYLE_EXT | (JS_EXT if include_js else set())
    base = root / "src" if (root / "src").is_dir() else root
    for p in base.rglob("*"):
        if p.is_file() and p.suffix in exts and not (set(p.relative_to(root).parts) & SKIP_DIRS):
            yield p


def find_entry(root: Path):
    for rel in ENTRY_CANDIDATES:
        if (root / rel).is_file():
            return root / rel
    return None


def import_line(entry: Path, tokens_css: Path) -> str:
    rel = Path(os.path.relpath(tokens_css, entry.parent)).as_posix()
    if not rel.startswith("."):
        rel = "./" + rel
    return f"import '{rel}';"


def is_wired(entry: Path, tokens_css: Path, extra: list) -> bool:
    """True when the entry already imports this design system's tokens.css (or a --css-out copy)."""
    text = entry.read_text(encoding="utf-8")
    targets = [Path(os.path.relpath(tokens_css, entry.parent)).as_posix()]
    targets += [Path(p).name for p in extra]
    return any(re.search(r"""import\s+['"][^'"]*""" + re.escape(t.lstrip("./")) + r"""['"]""", text)
               for t in targets)


# ---------------------------------------------------------------- commands
def cmd_scan(root: Path, ds_dir: Path, args):
    tokens = load_tokens(ds_dir)
    by_hex = {}
    for var, hx in tokens.items():
        by_hex.setdefault(hx, []).append(var)
    entry = find_entry(root)
    tokens_css = ds_dir / "tokens.css"
    colors, alpha, files = {}, {}, {}
    for f in source_files(root, include_js=True):
        text = f.read_text(encoding="utf-8", errors="ignore")
        for m in HEX_RE.finditer(text):
            n = norm_hex(m.group(0))
            rel = f.relative_to(root).as_posix()
            if n is None:
                alpha[m.group(0)] = alpha.get(m.group(0), 0) + 1
                continue
            colors.setdefault(n, {"count": 0, "files": set()})
            colors[n]["count"] += 1
            colors[n]["files"].add(rel)
            files[rel] = files.get(rel, 0) + 1
    report = []
    for hx, info in sorted(colors.items(), key=lambda kv: -kv[1]["count"]):
        nearest = min(tokens.items(), key=lambda kv: distance(hx, kv[1])) if tokens else (None, None)
        style_only = all(Path(p).suffix in STYLE_EXT for p in info["files"])
        report.append({
            "hex": hx, "count": info["count"], "files": len(info["files"]),
            "in_js": not style_only,
            "exact_token": by_hex.get(hx, []),
            "nearest_token": nearest[0], "nearest_hex": nearest[1],
            "distance": round(distance(hx, nearest[1]), 1) if nearest[1] else None,
        })
    out = {
        "design_system": ds_dir.relative_to(root).as_posix(),
        "entry": entry.relative_to(root).as_posix() if entry else None,
        "wired": bool(entry and is_wired(entry, tokens_css, args.css_path)),
        "tokens": tokens,
        "distinct_colors": len(colors), "color_uses": sum(c["count"] for c in colors.values()),
        "alpha_colors_skipped": sum(alpha.values()),
        "top_files": sorted(files.items(), key=lambda kv: -kv[1])[:10],
        "colors": report[: args.limit],
        "color_map": (ds_dir / "color-map.json").relative_to(root).as_posix()
        if (ds_dir / "color-map.json").is_file() else None,
    }
    print(json.dumps(out, indent=2, ensure_ascii=False))


def cmd_wire(root: Path, ds_dir: Path, args):
    entry = Path(args.entry).resolve() if args.entry else find_entry(root)
    if not entry or not entry.is_file():
        die("could not find the app entry file; pass --entry path/to/index.js")
    if root not in entry.parents:
        die("--entry must be inside the project")
    tokens_css = ds_dir / "tokens.css"
    if is_wired(entry, tokens_css, args.css_path):
        print(f"Already wired: {entry.relative_to(root)} imports tokens.css. Nothing to do.")
        return
    line = import_line(entry, tokens_css)
    lines = entry.read_text(encoding="utf-8").split("\n")
    # Put it just above the first import: never inside a multi-line import, and after any
    # leading directive such as "use client". tokens.css only defines variables, so its
    # position among the imports does not change the look.
    first_import = next((i for i, l in enumerate(lines) if re.match(r"import\s", l)), None)
    if first_import is None:
        first_import = next((i + 1 for i, l in enumerate(lines)
                             if re.match(r"""\s*['"]use (client|strict)['"]""", l)), 0)
    at = first_import
    print(f"{entry.relative_to(root)}: insert at line {at + 1}:\n  + {line}")
    if not args.write:
        print("\nDry run. Nothing written. Re-run with --write to apply.")
        return
    guard_write(root, [entry], args.allow_dirty)
    lines.insert(at, line)
    entry.write_text("\n".join(lines), encoding="utf-8")
    print(f"\nWrote {entry.relative_to(root)}. Undo: git checkout -- {entry.relative_to(root)}")


def cmd_apply(root: Path, ds_dir: Path, args):
    map_path = Path(args.map) if args.map else ds_dir / "color-map.json"
    if not map_path.is_file():
        die(f"no color map at {map_path}; create it after reviewing `scan` "
            '(format: {"#1A2B3C": "--color-primary", ...})')
    raw = json.loads(map_path.read_text(encoding="utf-8"))
    tokens = load_tokens(ds_dir)
    mapping = {}
    for hx, var in raw.items():
        n = norm_hex(hx)
        if n is None:
            die(f"color map key is not a 3 or 6 digit hex: {hx}")
        if var not in tokens:
            die(f"color map value {var} is not a color token in tokens.css")
        mapping[n] = var
    changes = {}
    for f in source_files(root, include_js=args.include_js):
        text = f.read_text(encoding="utf-8", errors="ignore")
        count = 0

        def sub(m):
            nonlocal count
            n = norm_hex(m.group(0))
            if n in mapping:
                count += 1
                return f"var({mapping[n]})"
            return m.group(0)

        new = HEX_RE.sub(sub, text)
        if count:
            changes[f] = (new, count)
    if not changes:
        print("No mapped colors found in the files in scope. Nothing to do.")
        return
    total = sum(c for _, c in changes.values())
    print(f"{total} replacements in {len(changes)} files"
          f"{'' if args.include_js else ' (style files only)'}:")
    for f, (_, c) in sorted(changes.items(), key=lambda kv: -kv[1][1]):
        print(f"  {c:4d}  {f.relative_to(root)}")
    if not args.write:
        print("\nDry run. Nothing written. Re-run with --write to apply.")
        return
    guard_write(root, list(changes), args.allow_dirty)
    for f, (new, _) in changes.items():
        f.write_text(new, encoding="utf-8")
    rels = " ".join(str(f.relative_to(root)) for f in changes)
    print(f"\nWrote {len(changes)} files. Nothing committed. Review: git diff\nUndo: git checkout -- {rels}")


def main():
    ap = argparse.ArgumentParser(description="Connect app code to desys tokens, safely")
    ap.add_argument("command", choices=["scan", "wire", "apply"])
    ap.add_argument("-o", "--output-dir", default=".", help="Project root")
    ap.add_argument("--slug", help="design-system/<slug> when there are several")
    ap.add_argument("--entry", help="App entry file for wire (auto-detected)")
    ap.add_argument("--css-path", action="append", default=[],
                    help="Another tokens.css copy the entry may import (from studio --css-out)")
    ap.add_argument("--map", help="Color map JSON for apply (default design-system/<slug>/color-map.json)")
    ap.add_argument("--include-js", action="store_true", help="apply: also change JS/TS files")
    ap.add_argument("--write", action="store_true", help="Actually write (default is a dry run)")
    ap.add_argument("--allow-dirty", action="store_true", help="Write files that have uncommitted changes")
    ap.add_argument("--limit", type=int, default=60, help="scan: max colors listed")
    args = ap.parse_args()

    root = Path(args.output_dir).expanduser().resolve()
    ds_dir = root / "design-system" / args.slug if args.slug else find_studio(root)
    if not (ds_dir / "tokens.css").is_file():
        die(f"{ds_dir}/tokens.css is missing; run /desys:studio or studio.py --init-only first")
    {"scan": cmd_scan, "wire": cmd_wire, "apply": cmd_apply}[args.command](root, ds_dir, args)


if __name__ == "__main__":
    main()
