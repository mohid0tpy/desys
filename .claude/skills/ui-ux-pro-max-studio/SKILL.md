---
name: ui-ux-pro-max-studio
description: "Visual, editable view of a ui-ux-pro-max design system. Use when the user wants to SEE or TWEAK their design system visually: the color palette, typography, components, spacing, motion, or the three design dials (variance, motion intensity, visual density), and have those edits written back into the project's tokens. ALSO use before writing or changing any UI code, styles or components in a project that has a design-system/*/studio.json file, so the code follows its tokens. Requires the ui-ux-pro-max skill."
---

## Rules for UI code in a studio project

If the project has `design-system/<slug>/studio.json`, these rules apply to every UI change:

- Take colors, fonts, spacing, radius and motion only from `design-system/<slug>/tokens.css`
  (`var(--color-*)`, `var(--font-*)`, `var(--space-*)`, `var(--radius-md)`,
  `var(--motion-duration-*)`, `var(--motion-ease)`). Never hard-code them.
- Change the design system only through `studio.json` (then `--init-only`, below) or the studio page.
- Installed as the plugin, a SessionStart hook (`hooks/hooks.json` → `scripts/agent_rules.py`)
  gives every session these rules whenever the project has a `studio.json`, without changing
  any project file. Installed as a bare skill (no hooks), pass `--write-rules` (default
  `CLAUDE.md`, or `--write-rules AGENTS.md`) to keep the rules in a block between
  `ui-ux-pro-max-studio:rules` markers; re-runs update only that block. Tell the user when
  a file outside `design-system/` was changed.

# UI/UX Pro Max Studio

A local page that shows a project's design system and lets the user edit it.
Every edit is saved straight into the project, so code that reads the CSS
variables changes with it. It builds on `ui-ux-pro-max` (same data, same
generator) and only adds files next to it.

## What the page shows

- **Design system**: chosen style, effects, page pattern, best-for, anti-patterns
- **Color palette**: all 16 semantic roles as swatches, with WCAG contrast for each
  foreground/background pair (fails under 4.5 are flagged red)
- **Typography**: heading/body specimen and a size scale; pick a pairing from
  `typography.csv` or any Google Font family
- **Components**: buttons (all variants and states), badges, progress, switch,
  form with error state, tabs, alerts, card, all drawn with the project tokens
- **Dials**: sliders for variance (layout sample changes from centered to bento),
  motion (live timing demo + GSAP snippet) and density (spacing scale bars)
- **Shape**: corner radius; **Direction**: LTR / RTL preview

## Running it

The studio runs a small local server (127.0.0.1 only, Python 3, no dependencies).
Start it in the background so the conversation can continue, and give the user the URL:

```bash
python3 "<this-skill>/scripts/studio.py" --output-dir "<project-root>" -p "<Project Name>" \
    --query "<product type> <industry> <keywords>" [--css-out <path/inside/project/tokens.css>] \
    [--direction rtl --lang fa] [--port 4545] [--no-open]
```

- `--query` seeds a new design system; once `studio.json` exists the saved query wins.
- `--css-out` (repeatable) also writes `tokens.css` to a path the app imports, e.g.
  `src/styles/tokens.css`. Only add it when the user wants the app itself wired up;
  it must stay inside `--output-dir`.
- `--init-only` writes the files once without starting the server.
- Locate `ui-ux-pro-max` automatically when installed side by side; otherwise set
  `UIPRO_SCRIPTS` to its `scripts/` folder.

## Files it owns

In `<project-root>/design-system/<slug>/`:

| File | Role |
|------|------|
| `studio.json` | Source of truth: query, dials, color/font/radius overrides |
| `tokens.json` | W3C DTCG tokens (colors, fonts, spacing, motion, radius) |
| `tokens.css` | `:root` variables: `--color-*`, `--font-*`, `--space-*`, `--motion-*`, `--radius-md`, `--dial-*` |
| `MASTER.md` | Rewritten only if missing or already studio-owned (first line marker); a hand-written MASTER.md is never overwritten |

## Changing the design system from chat

When the user asks for a change in words ("make the primary darker", "density 8"),
edit `studio.json` (fields `dials`, `overrides.colors` with 6-digit hex keyed by
role such as `primary` or `on_primary`, `overrides.typography.heading|body`,
`overrides.radius` like `"12px"`), then run the script with `--init-only` to
regenerate the files. An open studio page reloads within two seconds.

Check contrast after color edits: every `on_*` / `*_foreground` pair should
stay at 4.5:1 or higher; the page shows the ratios.

## Making the app follow the tokens

The studio only writes tokens. For the app to change, its styles must use the
variables and load `tokens.css` once. `/desys:connect` (or
`scripts/connect_tokens.py -o <root> --write`) does both for any CSS-based app: it
connects colors, fonts, spacing (density), corner radius and motion durations to their
tokens (nothing but the fonts changes until a token changes), adds
the one import if missing, and rebuilds a Docker service that serves a built copy.
Do not refactor an app's styles onto these variables by hand unless the user asks.

Dev servers with hot reload pick up each save immediately; built images and static
builds do not. The README's "Seeing changes live" section covers each setup, with and
without Docker.
