---
description: Open the visual design studio for this project (palette, typography, components, design dials)
argument-hint: "[product keywords, e.g. music learning app] [--rtl] [--css-out path/to/tokens.css]"
---

Open the ui-ux-pro-max design studio for the current project. Arguments: $ARGUMENTS

1. Script: `${CLAUDE_PLUGIN_ROOT}/.claude/skills/ui-ux-pro-max-studio/scripts/studio.py`.
   If that placeholder was not expanded, find it with
   `ls ~/.claude/plugins/cache/*/desys/*/.claude/skills/ui-ux-pro-max-studio/scripts/studio.py`.
2. Project root: the current working directory (the git root if inside a repository).
   Project name: an existing `design-system/*/studio.json` "project" value, else the root folder name.
3. If `design-system/*/studio.json` does not exist yet and no product keywords were given, ask
   the user in one short question what the product is; otherwise pass the keywords as `-q`.
   `--rtl` in the arguments means `--direction rtl --lang fa`. Pass `--css-out` through as given.
4. Start it in the background (it is a long-running local server on 127.0.0.1):
   `python3 "<script>" -o "<project-root>" -p "<project name>" [-q "..."] [flags] --no-open --port 4545`
   If port 4545 is taken, use the next free port.
5. Open `http://127.0.0.1:<port>/` in the browser pane (or tell the user the URL if there is none).
6. Tell the user in two lines: the URL, and which files in `design-system/<slug>/` it writes
   (plus the `css_out` copies saved in studio.json). If the app does not load tokens.css or its
   styles still use hard-coded colors, say that `/desys:connect` connects it in one step.
