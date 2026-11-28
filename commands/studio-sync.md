---
description: Regenerate tokens.css, tokens.json and MASTER.md from this project's studio.json
argument-hint: "[optional change in words, e.g. primary darker, density 8]"
---

Sync this project's design system from `design-system/<slug>/studio.json`. Requested change: $ARGUMENTS

1. Find `design-system/*/studio.json` under the project root. If there is none, say so and
   suggest `/ui-ux-pro-max:studio`.
2. If a change was given, apply it to `studio.json` only: `dials.variance|motion|density` (1-10),
   `overrides.colors.<role>` as 6-digit hex (roles such as `primary`, `on_primary`, `background`),
   `overrides.typography.heading|body`, `overrides.radius` like `"12px"`. Keep every
   `on_*` / `*_foreground` pair at 4.5:1 contrast or better.
3. Run once (no server):
   `python3 "${CLAUDE_PLUGIN_ROOT}/.claude/skills/ui-ux-pro-max-studio/scripts/studio.py" -o "<project-root>" -p "<project name from studio.json>" --init-only`
   plus `--css-out <path>` for each entry in studio.json's `css_out`.
4. Report in two lines what changed and which files were written. An open studio page reloads by itself.
