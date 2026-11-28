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
/plugin marketplace add mohid0tpy/desys
/plugin install desys@desys
```

## Commands

| Command | What it does |
|---------|--------------|
| `/desys:studio [keywords] [--rtl] [--css-out PATH]` | Open the studio for the current project |
| `/desys:connect [--include-bw] [--skip parts] [--undo]` | **One step, no questions:** connect the app's CSS to every studio section (colors, fonts, spacing/density, corner radius, motion, direction), load `tokens.css` once, and make the running app show it (rebuilds a Docker service that serves a built copy). Only fonts and easing change until you change a token. `--undo` restores the last run |
| `/desys:sync [change in words]` | The careful variant: previews every change and asks first; only swaps colors that you map by hand (`color-map.json`) |

Typical flow: `/desys:studio` once, `/desys:connect` once, then change colors in the studio and
watch the app follow (see [Seeing changes live](#seeing-changes-live)).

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

## Connecting the whole app (`scripts/connect_tokens.py`, `/desys:connect`)

Connects every studio section to the project's `.css`, `.scss` and `.less` files:

| Studio section | Token | What changes in the CSS | Looks the same today? |
|----------------|-------|-------------------------|-----------------------|
| Color palette | `--color-*` | every hex/rgb/rgba color becomes `var(--app-<family>-<n>)`, an offset from its family token (below) | yes |
| Typography | `--font-heading`, `--font-body` | `font-family`, the family part of the `font` shorthand, and the app's own font variables (`--landing-body: "Inter", sans-serif`) become `var(--font-heading)` for headings (`h1`–`h6`, `title`, `hero`, `display`, `brand`, `logo`, …) or `var(--font-body)`; monospace and icon fonts stay | no: the studio's fonts apply right away |
| Density dial | `--space-md` | `padding`, `margin`, `gap` lengths become `calc(var(--space-md) * k)` | yes |
| Shape | `--radius-md` | `border-radius` becomes `calc(var(--radius-md) * k)`; `50%` and pills (≥ 100px) stay | yes |
| Motion dial | `--motion-duration-base`, `--motion-ease` | `transition` / `animation` durations and delays become `calc(var(--motion-duration-base) * k)`; `ease*` and `cubic-bezier()` become `var(--motion-ease)` (`linear` and `steps()` stay); reduced-motion users get 0 | durations yes, easing curves follow the studio |
| Direction | `direction` | the studio writes `:root { direction: rtl; }` into tokens.css when set to RTL | — |

`k` is the value divided by the token's value today, so nothing moves until the studio
changes the token; then everything scales with it (density 9 halves the spacing, for
example). `tokens.css` starts with the Google Fonts `@import` for the heading and body fonts,
so they load wherever the file is loaded. The variance dial is a layout choice and has no CSS
to connect. `--skip fonts,motion` leaves parts alone. Every run ends with a "Not connected"
line: the colors left as they are and the colors still hard-coded in JS/TS.

How colors are connected:

1. Colors are grouped into families: primary, secondary, accent, destructive (by hue) and
   background, foreground (near-neutrals, by lightness). The app's main color of each family
   becomes its anchor.
2. Each color is written as an offset from its family token, for example
   `--app-primary-3: hsl(from var(--color-primary) calc(h + 4) calc(s - 11) calc(l + 18))`.
   While the token equals the anchor the color is exactly the original; when the token
   changes, the whole family follows. Alpha colors become `rgb(from var(--app-…) r g b / 0.4)`.
3. The palette is appended to every `tokens.css` copy, so the app loads **one** file. If
   `studio.json` has no `css_out`, a copy is created inside the app's source folder (for
   example `src/styles/tokens.css`) and saved as `css_out`.
4. If nothing loads `tokens.css` yet, one line is added: `import './styles/tokens.css'` in the
   JS entry (`src/main.*`, `src/index.*`, `app/layout.*`, `pages/_app.*`), or
   `@import "./tokens.css";` at the top of the global stylesheet (`src/index.css`,
   `app/globals.css`, `src/styles.css`, `css/style.css`, …). Otherwise it stops and says so;
   load the file once yourself (see the table below) and run it again.

`design-system/<slug>/palette.json` keeps the color families: change a color's `role`, or set
it to `null` to leave the color alone, and run `/desys:connect` again. Re-running is
idempotent (values that already use `var()`/`calc()` are skipped) and connects code added since.

Left alone on purpose: selectors (`#fed {`), `url(...)`, strings, comments, values inside
`calc()`/`var()`, hairlines (≤ 2px spacing), pure white and black (unless `--include-bw`),
Sass/Less variables (`$x:`, `@x:`) and anything inside their functions (`darken()`,
`rgba(#fff, .5)`, `math.div()`), indented `.sass` files, and styles in JS/TS (canvas and
calculations cannot read CSS variables).

Undo: every `--write` first copies each file it will change to
`design-system/<slug>/.connect-backup/<time>/` (git-ignored, the last 5 are kept), so
`connect_tokens.py -o . --undo` restores them exactly, with or without git. Files with
uncommitted work are connected too; the backup keeps your version. Needs CSS relative color
syntax: Chrome/Edge 119+, Safari 18+, Firefox 128+.

### Loading `tokens.css` by hand

| Stack | Where |
|-------|-------|
| Vite (React, Vue, Svelte, vanilla) | `import './styles/tokens.css'` at the top of `src/main.*` |
| Create React App / webpack | `import './styles/tokens.css'` at the top of `src/index.*` (keep the file inside `src/`) |
| Next.js (app router) | `import './styles/tokens.css'` in `app/layout.*`, or `@import` at the top of `app/globals.css` |
| Next.js (pages router) | `import '../styles/tokens.css'` in `pages/_app.*` |
| Nuxt | add the path to `css: [...]` in `nuxt.config.*` |
| SvelteKit | `import '$lib/styles/tokens.css'` in `src/routes/+layout.svelte` |
| Astro | `import '../styles/tokens.css'` in the main layout's frontmatter |
| Angular | add the path to `styles` in `angular.json` |
| Plain HTML | `<link rel="stylesheet" href="styles/tokens.css">` before your own stylesheet |

## Seeing changes live

The studio writes `tokens.css` (and every `css_out` copy) on each change. The app shows it
as soon as whatever serves the app notices the file changed.

### Without Docker

| How the app runs | What to do |
|------------------|------------|
| Dev server (`npm run dev`, `vite`, `next dev`, `webpack serve`, `ng serve`, `nuxt dev`, `astro dev`) | Nothing. Hot reload picks up each studio change in about a second |
| Plain HTML opened in the browser or served by a static server | Reload the page (or use a live-reload server such as `npx live-server`) |
| Production build (`npm run build` + `preview`/`serve`) | Not live: rebuild after changes, or use the dev server while designing |

### With Docker

| How the container runs | What to do |
|------------------------|------------|
| Dev server **with the project mounted** (`volumes: - ./:/app`) | Live. If changes do not show, the container misses file events: set `CHOKIDAR_USEPOLLING=true` (Vite, CRA), `WATCHPACK_POLLING=true` (webpack, Next) or `server.watch.usePolling: true` in `vite.config` |
| **Built image** (for example nginx serving `dist/`, no mount) | Not live. `/desys:connect` (or `connect_tokens.py --refresh-only`) rebuilds that service for you; for live changes run a dev override like the one below |

A dev override that makes a built frontend live (adjust the command and port to the stack):

```yaml
# compose.dev.yaml  ->  docker compose -f compose.yaml -f compose.dev.yaml up -d --build
services:
  web:
    build:
      target: dev            # a Dockerfile stage with node_modules and the dev server
    command: npm run dev -- --host 0.0.0.0
    environment:
      CHOKIDAR_USEPOLLING: "true"
      WATCHPACK_POLLING: "true"
    ports: !override
      - "127.0.0.1:3000:3000"
    volumes:
      - ./:/app              # the project, so the studio's writes reach the dev server
      - /app/node_modules    # keep the image's own node_modules
```

Dev servers inside Docker must listen on `0.0.0.0` (Vite `--host 0.0.0.0`, webpack
`devServer.host: '0.0.0.0'`, Next listens on all interfaces by default). If hot reload
connects but the page does not update, set the HMR client port to the published port (Vite
`server.hmr.clientPort`, webpack `devServer.client.webSocketURL`).

### When nothing changes

1. Is the studio up to date? An open studio restarts itself when the plugin's code changes;
   one started before this feature existed must be restarted once (`/desys:studio`).
2. Is the token in the copy the app loads? Compare `design-system/<slug>/tokens.css` with the
   `css_out` copy; they should match. Run `studio.py --init-only` to rewrite both.
3. Does the app load it? In the browser console,
   `getComputedStyle(document.documentElement).getPropertyValue('--color-primary')` should
   show the studio value.
4. Do the styles use it? If `--app-primary-1` is empty or the CSS still has hex colors, run
   `/desys:connect`.
5. Is the server live? See the tables above (a built image needs a rebuild).

## Files

`design-system/<slug>/` in the project:

- `studio.json`: source of truth (query, dials, overrides)
- `tokens.css`, `tokens.json`: generated tokens (`--color-*`, `--font-*`, `--space-*`,
  `--motion-*`, `--radius-md`, `--dial-*`)
- `MASTER.md`: rewritten only when missing or studio-owned
- `palette.json`, `palette.css`: written by `/desys:connect` (the palette is also appended to
  every `tokens.css` copy)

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
- `commands/studio.md`, `commands/connect.md`, `commands/sync.md`
