# desys: UI/UX Pro Max Studio

`desys` (short for **de**sign **sys**tem) is a fork of
[ui-ux-pro-max](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill) that adds a
visual, editable view of the design system. It shows the palette (with contrast
checks), typography, components, spacing, motion and the three design dials, and
writes every edit back into the project as design tokens.

![Studio](../../../screenshots/studio.jpg)

## Install

The plugin brings every ui-ux-pro-max skill, the studio skill, its commands and its
SessionStart hook:

```
/plugin marketplace add <owner>/desys
/plugin install desys@desys
```

## Commands

| Command | What it does |
|---------|--------------|
| `/desys:studio [keywords] [--rtl] [--css-out PATH]` | Open the studio for the current project |
| `/desys:sync [change in words]` | Regenerate tokens, connect `tokens.css` to the app and swap reviewed colors for tokens. Previews every change, writes only after you approve, refuses on main/master/develop or on files with uncommitted work, never commits |

Without the plugin (no commands or hook), copy both `ui-ux-pro-max` and `ui-ux-pro-max-studio` into
`~/.claude/skills/` (or a project's `.claude/skills/`), side by side.

Needs Python 3. No other dependencies.

## Use

Ask Claude to "open the design studio", or run it yourself from the project root:

```bash
python3 <path-to>/ui-ux-pro-max-studio/scripts/studio.py -o . -p "My App" -q "music learning app"
```

It opens `http://127.0.0.1:4545/` (local only). Options:

| Flag | Meaning |
|------|---------|
| `-q` | Product keywords for a new design system |
| `--css-out PATH` | Also write `tokens.css` where the app imports it (repeatable) |
| `--direction rtl --lang fa` | Preview right-to-left |
| `--init-only` | Write files once, no server |
| `--write-rules [FILE]` | Bare-skill installs: keep agent rules in `CLAUDE.md` (or FILE) |
| `--port`, `--no-open` | Server port, do not open a browser |

## Connecting the app (`scripts/apply_tokens.py`)

- `scan`: read-only report (is tokens.css imported, hard-coded colors, nearest token)
- `wire`: add one import of tokens.css to the app entry
- `apply`: replace hex colors listed in `design-system/<slug>/color-map.json` with `var(--color-*)`, style files only unless `--include-js`

`wire` and `apply` are dry runs without `--write`.

## Files

`design-system/<slug>/` in the project:

- `studio.json`: source of truth (query, dials, overrides)
- `tokens.css`, `tokens.json`: generated tokens (`--color-*`, `--font-*`, `--space-*`,
  `--motion-*`, `--radius-md`, `--dial-*`)
- `MASTER.md`: rewritten only when missing or studio-owned

## How agents follow it

- Plugin install: `hooks/hooks.json` runs `scripts/agent_rules.py` at session start.
  When the project has `design-system/*/studio.json`, it adds the token rules to the
  session's context. Otherwise it does nothing. No project file is changed.
- Bare-skill install: `--write-rules` keeps the same rules in `CLAUDE.md`.

The app changes with the studio only if its styles use the CSS variables and import
`tokens.css` once.

## Files this adds to the repository

Only new paths, so syncing with upstream never conflicts:

- `.claude/skills/ui-ux-pro-max-studio/` (picked up by the plugin's `"skills": "./.claude/skills/"`)
- `hooks/hooks.json` (auto-discovered at the plugin root)
