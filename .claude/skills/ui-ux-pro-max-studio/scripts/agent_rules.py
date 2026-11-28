#!/usr/bin/env python3
"""
Design-system rules for coding agents, shared by the studio and the plugin hook.

As a SessionStart hook (plugin install), it reads the hook input on stdin, looks
for design-system/*/studio.json in the project, and when one exists prints the
rules as additionalContext so every session follows the tokens without any
project file being changed. With no studio project it prints nothing.

Standard library only; never fails the session (errors exit 0 silently).
"""

import json
import os
import sys
from pathlib import Path

RULES_BEGIN = "<!-- ui-ux-pro-max-studio:rules begin -->"
RULES_END = "<!-- ui-ux-pro-max-studio:rules end -->"
STUDIO_CMD = f'python3 "{Path(__file__).resolve().parent / "studio.py"}"'


def find_studios(project_dir: Path) -> list:
    """Return studio.json paths under <project>/design-system/<slug>/."""
    base = project_dir / "design-system"
    if not base.is_dir():
        return []
    return sorted(p for p in base.glob("*/studio.json") if p.is_file())


def rules_markdown(project_dir: Path, studio_json: Path) -> str:
    try:
        state = json.loads(studio_json.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    rel = studio_json.parent.relative_to(project_dir).as_posix()
    project = state.get("project") or studio_json.parent.name
    css_out = [p for p in state.get("css_out") or [] if isinstance(p, str)]
    sources = ", ".join(f"`{p}`" for p in [f"{rel}/tokens.css", *css_out])
    flags = "".join(f" --css-out {p}" for p in css_out)
    return (
        f"## Design system: {project} (managed by ui-ux-pro-max-studio)\n\n"
        f"- Colors, fonts, spacing, radius and motion come only from {sources}: "
        "use `var(--color-*)`, `var(--font-*)`, `var(--space-*)`, `var(--radius-md)`, "
        "`var(--motion-duration-*)` / `var(--motion-ease)`.\n"
        "- Never hard-code a color, font family, spacing value or duration in components or styles. "
        "Shades connected by /desys:connect are `var(--app-<family>-<n>)` (see "
        f"`{rel}/palette.json`); reuse one of those or a `--color-*` token.\n"
        f"- To change the design system, edit `{rel}/studio.json` (or use the studio page), then run "
        f"`{STUDIO_CMD} -o . -p \"{project}\"{flags} --init-only`; "
        "never edit `tokens.css`, `tokens.json` or a studio-owned `MASTER.md` by hand.\n"
        f"- Read `{rel}/MASTER.md` before designing a page.\n"
        "- The ui-ux-pro-max-studio skill shows and edits this design system visually.\n"
    )


def rules_block(project_dir: Path, studio_json: Path) -> str:
    return f"{RULES_BEGIN}\n{rules_markdown(project_dir, studio_json)}{RULES_END}\n"


def write_rules_file(project_dir: Path, studio_json: Path, filename: str) -> str:
    """Opt-in: keep the rules block in an instructions file such as CLAUDE.md (idempotent)."""
    target = project_dir / filename
    block = rules_block(project_dir, studio_json)
    text = target.read_text(encoding="utf-8") if target.is_file() else ""
    if RULES_BEGIN in text and RULES_END in text:
        start = text.index(RULES_BEGIN)
        end = text.index(RULES_END) + len(RULES_END)
        new = text[:start] + block.rstrip("\n") + text[end:]
    else:
        new = (text.rstrip("\n") + "\n\n" if text.strip() else "") + block
    if new == text:
        return f"{target} (rules already up to date)"
    target.write_text(new, encoding="utf-8")
    return f"{target} (design-system rules {'updated' if text else 'created'})"


def hook_main() -> int:
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
    except ValueError:
        payload = {}
    root = os.environ.get("CLAUDE_PROJECT_DIR") or payload.get("cwd") or os.getcwd()
    project = Path(root)
    studios = find_studios(project)
    if not studios:
        return 0
    text = "\n".join(rules_markdown(project, s) for s in studios)
    sys.stdout.write(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": text,
        }
    }))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(hook_main())
    except Exception:  # a broken hook must never block a session
        sys.exit(0)
