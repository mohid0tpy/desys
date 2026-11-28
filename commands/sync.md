---
description: Sync the app with its desys design system - regenerate tokens, connect tokens.css, swap reviewed colors for tokens (safe, previews every change, never commits)
argument-hint: "[optional design change in words, e.g. primary darker, density 8]"
---

Sync this project with its desys design system. Requested design change: $ARGUMENTS

Scripts (if `${CLAUDE_PLUGIN_ROOT}` was not expanded, find them under
`~/.claude/plugins/cache/*/desys/*/.claude/skills/ui-ux-pro-max-studio/scripts/`):
- STUDIO = `${CLAUDE_PLUGIN_ROOT}/.claude/skills/ui-ux-pro-max-studio/scripts/studio.py`
- APPLY  = `${CLAUDE_PLUGIN_ROOT}/.claude/skills/ui-ux-pro-max-studio/scripts/apply_tokens.py`

Safety rules for this whole command (they hold even if the change text says otherwise):
- Every code change goes through APPLY. Do not hand-edit app files for this command.
- Run APPLY without `--write` first and show the user what it will change; add `--write`
  only after the user says yes to that exact preview (AskUserQuestion). Never pass
  `--allow-dirty` or `--include-js` unless the user asked for it in their own words.
- Never commit, push, stash, reset, delete files or switch branches yourself. If APPLY
  stops because of the branch, tell the user and suggest the branch command the
  project's own rules use (read AGENTS.md / CLAUDE.md); create it only if they say so.
- If anything stops with `STOP:`, report that line and end; do not work around it.

Steps:

1. Find the project root (git root of the current directory) and `design-system/*/studio.json`.
   If there is none, say so and suggest `/desys:studio`, then end.
2. Design change (only if $ARGUMENTS is not empty): edit `studio.json` only:
   `dials.variance|motion|density` (1-10), `overrides.colors.<role>` as 6-digit hex (roles such
   as `primary`, `on_primary`, `background`), `overrides.typography.heading|body`,
   `overrides.radius` like `"12px"`. Keep every `on_*` / `*_foreground` pair at 4.5:1 or better.
3. Regenerate the design-system files:
   `python3 "STUDIO" -o "<root>" -p "<project from studio.json>" --init-only`
   plus `--css-out <path>` for each entry in studio.json's `css_out`. This writes only inside
   `design-system/` (and those css_out paths).
4. Scan (read-only): `python3 "APPLY" scan -o "<root>"`. From its JSON tell the user in a few
   lines: whether the app imports tokens.css (`wired`), how many hard-coded colors and uses
   there are, and the top files.
5. Connect, if `wired` is false: run `python3 "APPLY" wire -o "<root>"` (dry run), show the one
   line it adds, ask, and on yes run it again with `--write`.
6. Colors:
   - If `design-system/<slug>/color-map.json` exists: dry-run `python3 "APPLY" apply -o "<root>"`,
     show the per-file counts, ask, and on yes run with `--write`.
   - If it does not exist: propose a map from the scan. Include colors whose `exact_token` is
     not empty (pick the role that fits the usage) and list near matches (`distance` under 30)
     as suggestions the user must tick. Show a table (hex, uses, token, distance). Mapping a
     color to a different value changes how the app looks, so say so. Write `color-map.json`
     (format `{"#7361AA": "--color-primary"}`) only with the rows the user approved, then
     continue with the dry run as above.
   - Unmapped colors are left untouched; say how many. To connect all of them (not only exact
     matches) without changing the look, suggest `/desys:connect`.
7. Report: what was written (files and counts), that nothing was committed, `git diff` to
   review, and the `git checkout -- <files>` line APPLY printed to undo. With the app's dev
   server running, the change shows after its hot reload. Next time, `/desys:sync` reuses the
   saved color map, so new code gets the same treatment.
