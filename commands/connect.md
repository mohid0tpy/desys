---
description: Connect the whole app (colors, fonts, spacing, radius, motion) to its desys design system and show it in the running app right away (no questions)
argument-hint: "[--include-bw] [--skip fonts,motion,...] [--undo]"
---

Connect this app's stylesheets to every part of its desys design system (colors, fonts,
spacing/density, corner radius, motion), then make the running app show it. Arguments: $ARGUMENTS

The user wants this to just happen: do not ask anything, do not preview, do not explain how it
works. The script backs up every file before it writes (`--undo` restores the last run, with or
without git) and never commits.

Scripts (if `${CLAUDE_PLUGIN_ROOT}` was not expanded, look under
`~/.claude/plugins/cache/*/desys/*/.claude/skills/ui-ux-pro-max-studio/scripts/`):
- STUDIO  = `${CLAUDE_PLUGIN_ROOT}/.claude/skills/ui-ux-pro-max-studio/scripts/studio.py`
- CONNECT = `${CLAUDE_PLUGIN_ROOT}/.claude/skills/ui-ux-pro-max-studio/scripts/connect_tokens.py`

Steps:

1. Project root = git root of the current directory. If it has no `design-system/*/studio.json`,
   say "run /desys:studio first" and end.
2. `python3 "STUDIO" -o "<root>" -p "<project from studio.json>" --init-only` (it also rewrites
   every `css_out` copy saved in studio.json).
3. `python3 "CONNECT" -o "<root>" --write --refresh $ARGUMENTS`. Run it in the background when
   a Docker rebuild may take more than two minutes. Do not add `--include-bw`, `--skip` or
   `--undo` unless they are in the arguments (with `--undo`, skip step 2).
4. If it printed `STOP:`, give that line and its fix in one sentence and end. Do not work around
   it (for "could not find where the app loads its global styles", name the one line to add
   from the table in the studio README's "Loading tokens.css by hand").
5. Otherwise answer in at most three short lines, in the user's language:
   - how many values in how many files are now connected, by part (colors, fonts, spacing,
     radius, motion), or "already connected"; add the "Not connected" numbers in a few words,
   - the `App:` line (for example: rebuilt, reload the page; or: hot-reloads),
   - only if files changed: "Undo: `/desys:connect --undo`".
   Nothing else: no file lists, no explanations, no next steps. After a later change in the
   studio, a dev server shows it by itself; a built Docker image needs `/desys:connect` again
   (it rebuilds).
