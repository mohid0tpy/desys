#!/usr/bin/env python3
"""
Connect an app's stylesheets to every part of its desys design system: colors (below),
fonts (font-family -> var(--font-heading|body)), spacing (padding/margin/gap ->
calc(var(--space-md) * k)), corner radius (calc(var(--radius-md) * k)) and motion
(transition/animation times -> calc(var(--motion-duration-base) * k)). k is relative to the
token's value today, so only the fonts change until the studio changes a token.

Unlike `apply_tokens.py apply` (exact matches only), this connects colors that are
NOT equal to a token, without changing how the app looks today:

  1. Each hard-coded color gets a family: primary, secondary, accent, destructive
     (chromatic colors, grouped by hue) or background / foreground (near-neutrals,
     split by lightness). Pure #FFFFFF / #000000 stay as they are unless --include-bw.
  2. Each family gets an anchor: its most used color in the app.
  3. Each color becomes a palette variable defined RELATIVE to its family's token:
         --app-primary-3: hsl(from var(--color-primary) calc(h + 4.2) calc(s - 11) calc(l + 18));
     The offsets are the color's distance from the anchor. When the token equals the
     anchor the app looks exactly as before; when the token changes in the studio,
     the whole family follows it.
  4. Stylesheets use var(--app-…) (or rgb(from var(--app-…) r g b / a) for alpha).

Files it owns: design-system/<slug>/palette.json (editable: move a color to another
family, or set "role": null to leave it alone, then re-run) and palette.css (generated).
The palette is also embedded at the end of every tokens.css copy (between
"desys:palette" markers; studio.py keeps it there), so the app loads ONE file.
If studio.json has no css_out yet, a copy inside the app's source folder is created
and saved as css_out (some bundlers refuse imports from outside src/).
If nothing in the project loads tokens.css yet, one line is added: an `import` in the
JS entry, or an `@import` at the top of the global stylesheet.
Re-running is safe and idempotent: known colors keep their variable, new ones are added.

Safety: a dry run unless --write; refuses main/master/develop or a non-git folder;
skips files with uncommitted changes (lists them) unless --allow-dirty; touches only
.css files (Sass/Less color functions cannot take var()); edits only declaration
values (never selectors, url(...), strings or comments); never commits.
Undo with `git checkout -- <files>`.

Standard library only.
"""

import argparse
import colorsys
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from apply_tokens import (  # noqa: E402
    SKIP_DIRS, die, find_entry, find_studio, git, import_line, load_tokens,
)

CHROMATIC_ROLES = ["primary", "secondary", "accent"]
NEUTRAL_CHROMA = 0.16      # (max-min)/255 below this is a (tinted) neutral
HUE_GROUP = 30.0           # degrees: colors closer than this share a family
PALETTE_VERSION = 1
HEX_RE = re.compile(r"(?<![\w&])#([0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})(?![0-9a-zA-Z_-])")
RGB_RE = re.compile(
    r"\brgba?\(\s*(\d{1,3})\s*[, ]\s*(\d{1,3})\s*[, ]\s*(\d{1,3})\s*(?:[,/]\s*([0-9.]+%?)\s*)?\)",
    re.I)
MASK_RE = re.compile(r"url\([^)]*\)|\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|/\*.*?\*/", re.S)


# ---------------------------------------------------------------- color math
def parse_hex(h: str):
    """Return (#RRGGBB, alpha or None)."""
    h = h.lstrip("#")
    if len(h) in (3, 4):
        h = "".join(c * 2 for c in h)
    alpha = None
    if len(h) == 8:
        alpha = round(int(h[6:], 16) / 255, 3)
        h = h[:6]
    return "#" + h.upper(), alpha


def to_rgb(hx: str):
    return tuple(int(hx[i:i + 2], 16) for i in (1, 3, 5))


def to_hsl(hx: str):
    r, g, b = (c / 255 for c in to_rgb(hx))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    return h * 360, s * 100, l * 100


def chroma(hx: str) -> float:
    c = to_rgb(hx)
    return (max(c) - min(c)) / 255


def hue_gap(a: float, b: float) -> float:
    d = abs(a - b) % 360
    return min(d, 360 - d)


def is_reddish(h: float) -> bool:
    return h < 20 or h > 340


def css_num(x: float) -> str:
    s = f"{x:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def relative_expr(token: str, anchor: str, color: str) -> str:
    if color == anchor:
        return f"var({token})"
    ah, as_, al = to_hsl(anchor)
    ch, cs, cl = to_hsl(color)
    dh = (ch - ah + 180) % 360 - 180
    if cs < 0.5:          # grey: hue means nothing, keep it from inventing a tint
        dh = 0
    parts = []
    for ch_name, d in (("h", dh), ("s", cs - as_), ("l", cl - al)):
        if abs(d) < 0.005:
            parts.append(ch_name)
        else:
            parts.append(f"calc({ch_name} {'+' if d > 0 else '-'} {css_num(abs(d))})")
    return f"hsl(from var({token}) {' '.join(parts)})"



# ---------------------------------------------------------------- scanning
# Folders that never hold the app's own stylesheets (build output, vendored or served as-is).
EXTRA_SKIP = {"public", "static", "assets-vendor", ".svelte-kit", ".nuxt", ".output",
              ".astro", ".angular", ".turbo", ".vercel", "storybook-static", "venv", ".venv"}


def style_files(root: Path, skip: set):
    """Every .css file of the project (not only src/), minus build/vendor folders."""
    for p in sorted(root.rglob("*.css")):
        rel = p.relative_to(root)
        parts = set(rel.parts[:-1])
        if parts & (SKIP_DIRS | EXTRA_SKIP) or any(x.startswith(".") for x in rel.parts[:-1]):
            continue
        if p.resolve() in skip or p.name.endswith(".min.css"):
            continue
        yield p


def masked(text: str) -> str:
    """Same length as text, with url(...), strings and comments blanked out."""
    return MASK_RE.sub(lambda m: " " * len(m.group(0)), text)


def in_value(clean: str, start: int, end: int) -> bool:
    """True when the match sits in a declaration value, not in a selector like `#fed {`."""
    nxt = re.search(r"[{};]", clean[end:])
    return not (nxt and nxt.group(0) == "{")


def find_colors(text: str):
    """Yield (start, end, #RRGGBB, alpha) for colors in declaration values only."""
    clean = masked(text)
    for m in HEX_RE.finditer(clean):
        if not in_value(clean, m.start(), m.end()):
            continue
        hx, a = parse_hex(m.group(0))
        yield m.start(), m.end(), hx, a
    for m in RGB_RE.finditer(clean):
        r, g, b = (int(x) for x in m.group(1, 2, 3))
        if max(r, g, b) > 255:
            continue
        a = m.group(4)
        alpha = None
        if a is not None:
            alpha = float(a[:-1]) / 100 if a.endswith("%") else float(a)
            alpha = None if alpha >= 1 else round(alpha, 3)
        yield m.start(), m.end(), "#%02X%02X%02X" % (r, g, b), alpha


# ---------------------------------------------------------------- palette
def load_palette(path: Path) -> dict:
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        data.setdefault("anchors", {})
        data.setdefault("colors", {})
        return data
    return {"version": PALETTE_VERSION, "anchors": {}, "colors": {}}


def classify(new_colors: dict, palette: dict, tokens: dict, include_bw: bool) -> dict:
    """Give every new color a role and a variable name; returns unmapped hue groups."""
    roles_avail = {r for r in CHROMATIC_ROLES + ["destructive", "background", "foreground"]
                   if f"--color-{r}" in tokens}
    known = palette["colors"]
    anchors = palette["anchors"]

    chromatic, neutral = [], []
    for hx, uses in sorted(new_colors.items(), key=lambda kv: -kv[1]):
        if hx in known and not (include_bw and known[hx].get("note")):
            continue
        if hx in ("#FFFFFF", "#000000") and not include_bw:
            known[hx] = {"role": None, "var": None, "note": "pure white/black left as is"}
            continue
        (neutral if chroma(hx) < NEUTRAL_CHROMA else chromatic).append((hx, uses))

    # neutrals: split by lightness
    for hx, uses in neutral:
        role = "background" if to_hsl(hx)[2] >= 50 else "foreground"
        known[hx] = {"role": role if role in roles_avail else None, "uses": uses}

    # chromatic: group by hue, starting from the families already anchored
    groups = []
    for role, anc in anchors.items():
        if role in CHROMATIC_ROLES + ["destructive"]:
            groups.append({"hue": to_hsl(anc)[0], "role": role, "colors": [], "uses": 10 ** 9})
    for hx, uses in chromatic:
        h = to_hsl(hx)[0]
        g = min(groups, key=lambda g: hue_gap(g["hue"], h), default=None)
        if g is None or hue_gap(g["hue"], h) > HUE_GROUP:
            g = {"hue": h, "role": None, "colors": [], "uses": 0}
            groups.append(g)
        g["colors"].append(hx)
        g["uses"] += uses
    free = [r for r in CHROMATIC_ROLES if r in roles_avail and r not in anchors]
    destructive_free = "destructive" in roles_avail and "destructive" not in anchors
    unmapped = []
    for g in sorted(groups, key=lambda g: -g["uses"]):
        if g["role"] is None:
            if "primary" in free:
                g["role"] = free.pop(0)
            elif destructive_free and is_reddish(g["hue"]):
                g["role"], destructive_free = "destructive", False
            elif free:
                g["role"] = free.pop(0)
        for hx in g["colors"]:
            known[hx] = {"role": g["role"], "uses": new_colors[hx]}
        if g["role"] is None and g["colors"]:
            unmapped.append({"hue": round(g["hue"]), "colors": g["colors"], "uses": g["uses"]})

    # anchors for families that have none yet. Neutrals: the most used color. Chromatic
    # families: the most used *strong* color (vivid, mid lightness), since the token it will
    # equal is a button/brand color, not a pastel tint or a near-black shade.
    def anchor_score(hx, info):
        if info["role"] in ("background", "foreground"):
            return info.get("uses", 0)
        light = to_hsl(hx)[2]
        return info.get("uses", 0) * chroma(hx) * max(0.05, 1 - abs(light - 50) / 50)

    for hx, info in sorted(known.items(), key=lambda kv: -anchor_score(*kv) if kv[1].get("role") else 0):
        r = info.get("role")
        if r and r not in anchors:
            anchors[r] = hx
    # variable names, stable across runs
    for hx, info in known.items():
        r = info.get("role")
        if r and not info.get("var"):
            n = 1 + max([int(i["var"].rsplit("-", 1)[1]) for i in known.values()
                         if (i.get("var") or "").startswith(f"--app-{r}-")] or [0])
            info["var"] = f"--app-{r}-{n}"
        elif not r:
            info["var"] = None
    return unmapped


def palette_css(palette: dict, tokens: dict) -> str:
    lines = ["/* App palette - generated by desys connect (connect_tokens.py). */",
             "/* Every color follows its design token; edit palette.json, not this file. */",
             ":root {"]
    by_role = {}
    for hx, info in palette["colors"].items():
        if info.get("role") and info.get("var"):
            by_role.setdefault(info["role"], []).append((hx, info))
    for role in CHROMATIC_ROLES + ["destructive", "background", "foreground"]:
        items = by_role.get(role)
        anchor = palette["anchors"].get(role)
        token = f"--color-{role}"
        if not items or not anchor or token not in tokens:
            continue
        lines.append(f"  /* {role}: anchor {anchor} = var({token}) */")
        for hx, info in sorted(items, key=lambda kv: int(kv[1]["var"].rsplit("-", 1)[1])):
            lines.append(f"  {info['var']}: {relative_expr(token, anchor, hx)}; /* {hx} */")
    lines.append("}")
    return "\n".join(lines) + "\n"


def replace_in(text: str, colors: dict):
    hits = sorted(find_colors(text), key=lambda t: t[0])
    out, pos, count = [], 0, 0
    for start, end, hx, alpha in hits:
        if start < pos:
            continue
        var = (colors.get(hx) or {}).get("var")
        if not var:
            continue
        out.append(text[pos:start])
        out.append(f"var({var})" if alpha is None else f"rgb(from var({var}) r g b / {css_num(alpha)})")
        pos, count = end, count + 1
    out.append(text[pos:])
    return "".join(out), count


# ---------------------------------------------------------------- fonts, spacing, radius, motion
# Each value is written relative to the token's value TODAY, so the app looks the same
# until the studio changes that token (density, radius, motion dial); fonts follow the
# studio's heading/body fonts directly.
CATEGORIES = ("colors", "fonts", "spacing", "radius", "motion")
DECL_RE = re.compile(r"(?<![\w-])([a-zA-Z][a-zA-Z-]*)\s*:([^;{}]+)")
LEN_RE = re.compile(r"(?<![\w.#-])(-?\d*\.?\d+)(px|rem)\b")
TIME_RE = re.compile(r"(?<![\w.#-])(\d*\.?\d+)(ms|s)\b")
SPACING_PROPS = re.compile(r"^(padding|margin)(-(top|right|bottom|left|inline|block)(-(start|end))?)?$|^(gap|row-gap|column-gap)$")
RADIUS_PROPS = re.compile(r"^border(-(top|bottom|start|end)-(left|right|start|end))?-radius$")
MOTION_PROPS = re.compile(r"^(transition|animation)(-(duration|delay))?$")
HEADING_SEL = re.compile(r"(^|[\s,>+~(])h[1-6]\b|title|heading|headline|display|hero|brand|logo", re.I)
KEEP_FONT = re.compile(r"mono|code|courier|consolas|menlo|icon|awesome|material|symbol|emoji", re.I)
FUNC_IN_VALUE = re.compile(r"\b(var|calc|clamp|min|max|env)\(", re.I)


def token_values(tokens_css: Path) -> dict:
    """space-md (px), radius-md (px), motion-duration-base (ms) as numbers, today's values."""
    text = tokens_css.read_text(encoding="utf-8")
    sem = text.split("@media")[0]          # ignore the reduced-motion overrides

    def num(name, unit_re):
        m = re.search(rf"--{name}:\s*(\d*\.?\d+)({unit_re})\s*;", sem)
        if not m:
            return None
        v = float(m.group(1))
        return v * 1000 if m.group(2) == "s" else v
    return {"space": num("space-md", "px"), "radius": num("radius-md", "px"),
            "motion": num("motion-duration-base", "ms|s"),
            "fonts": bool(re.search(r"--font-body:", sem))}


def selector_of(clean: str, pos: int) -> str:
    brace = clean.rfind("{", 0, pos)
    if brace < 0:
        return ""
    start = max(clean.rfind("}", 0, brace), clean.rfind("{", 0, brace), clean.rfind(";", 0, brace)) + 1
    return clean[start:brace].strip()


def ratio(token: str, value: float, base: float) -> str:
    k = f"{value / base:.4f}".rstrip("0").rstrip(".")
    return f"calc(var({token}) * {k})"


def connect_values(text: str, tv: dict, cats: set):
    """Return (new text, {category: count}) for fonts, spacing, radius and motion."""
    clean = masked(text)
    edits, counts = [], {c: 0 for c in ("fonts", "spacing", "radius", "motion")}
    for m in DECL_RE.finditer(clean):
        prop, vstart, vend = m.group(1).lower(), m.start(2), m.end(2)
        nxt = re.search(r"[{};]", clean[vend:])
        if nxt and nxt.group(0) == "{":
            continue                                   # a selector such as a:hover
        raw = text[vstart:vend]
        if FUNC_IN_VALUE.search(raw):
            continue                                   # already tokenised or computed
        new = None
        if prop == "font-family" and "fonts" in cats and tv["fonts"]:
            v = raw.strip().lower()
            if v and v not in ("inherit", "initial", "unset", "revert") and not KEEP_FONT.search(raw):
                role = "heading" if HEADING_SEL.search(selector_of(clean, m.start())) else "body"
                new = f"var(--font-{role})"
                counts["fonts"] += 1
        elif SPACING_PROPS.match(prop) and "spacing" in cats and tv["space"]:
            def sp(x):
                px = float(x.group(1)) * (16 if x.group(2) == "rem" else 1)
                if abs(px) <= 2:
                    return x.group(0)                  # hairlines stay
                counts["spacing"] += 1
                return ratio("--space-md", px, tv["space"])
            new = LEN_RE.sub(sp, raw)
        elif RADIUS_PROPS.match(prop) and "radius" in cats and tv["radius"]:
            def rd(x):
                px = float(x.group(1)) * (16 if x.group(2) == "rem" else 1)
                if px <= 0 or px >= 100:
                    return x.group(0)                  # square and pill shapes stay
                counts["radius"] += 1
                return ratio("--radius-md", px, tv["radius"])
            new = LEN_RE.sub(rd, raw)
        elif MOTION_PROPS.match(prop) and "motion" in cats and tv["motion"]:
            def tm(x):
                ms = float(x.group(1)) * (1000 if x.group(2) == "s" else 1)
                if ms <= 0:
                    return x.group(0)
                counts["motion"] += 1
                return ratio("--motion-duration-base", ms, tv["motion"])
            new = TIME_RE.sub(tm, raw)
        if new is not None and new != raw:
            lead = len(raw) - len(raw.lstrip())
            trail = len(raw) - len(raw.rstrip())
            edits.append((vstart + lead, vend - trail, new.strip()))
    if not edits:
        return text, counts
    out, pos = [], 0
    for a, b, rep in edits:
        out.append(text[pos:a])
        out.append(rep)
        pos = b
    out.append(text[pos:])
    return "".join(out), counts


# ---------------------------------------------------------------- refresh the running app
def _run(cmd, cwd=None):
    import subprocess
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)


def refresh_app(root: Path) -> str:
    """Make a running app show the change.

    A dev server or a container that mounts the project hot-reloads by itself. A docker
    compose service *built* from this project (nginx serving a bundle, for example) keeps
    the old bundle, so rebuild exactly that service with the same compose files.
    """
    try:
        ps = _run(["docker", "ps", "-q"])
    except FileNotFoundError:
        return "no docker: a dev server reloads on its own"
    if ps.returncode != 0 or not ps.stdout.split():
        return "no running containers: a dev server reloads on its own"
    info = json.loads(_run(["docker", "inspect", *ps.stdout.split()]).stdout or "[]")
    rebuilt, live = [], []
    for c in info:
        labels = c.get("Config", {}).get("Labels") or {}
        svc = labels.get("com.docker.compose.service")
        files = labels.get("com.docker.compose.project.config_files")
        wd = labels.get("com.docker.compose.project.working_dir")
        proj = labels.get("com.docker.compose.project")
        if not (svc and files and wd) or not Path(wd).is_dir():
            continue
        mounts = [Path(m.get("Source", "")) for m in c.get("Mounts") or []]
        if any(m == root or m in root.parents for m in mounts):
            live.append(svc)
            continue
        fargs = [a for f in files.split(",") for a in ("-f", f)]
        cfg = _run(["docker", "compose", *fargs, "--project-directory", wd, "-p", proj,
                    "config", "--format", "json"], cwd=wd)
        if cfg.returncode != 0:
            continue
        build = (json.loads(cfg.stdout).get("services", {}).get(svc) or {}).get("build") or {}
        ctx = build.get("context") if isinstance(build, dict) else build
        if not ctx or Path(ctx).resolve() != root:
            continue
        print(f"Rebuilding docker service '{svc}' (it serves a built copy of this app)...", flush=True)
        up = _run(["docker", "compose", *fargs, "--project-directory", wd, "-p", proj,
                   "up", "-d", "--build", "--no-deps", svc], cwd=wd)
        if up.returncode != 0:
            die(f"docker rebuild of '{svc}' failed:\n{up.stderr.strip()[-1500:]}")
        rebuilt.append(svc)
    if rebuilt:
        return "rebuilt " + ", ".join(rebuilt) + "; reload the page"
    if live:
        return ", ".join(live) + " mounts the project and hot-reloads"
    return "no container builds this project: a dev server reloads on its own"



# ---------------------------------------------------------------- tokens.css wiring
CODE_EXT = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte", ".astro",
            ".html", ".css", ".scss", ".sass", ".less", ".json"}
GLOBAL_CSS = ["src/index.css", "src/main.css", "src/styles.css", "src/style.css",
              "src/app.css", "src/global.css", "src/globals.css", "src/app/globals.css",
              "app/globals.css", "styles/globals.css", "src/styles/globals.css",
              "src/assets/main.css", "src/assets/base.css", "assets/css/main.css",
              "src/styles/global.css", "css/style.css", "style.css"]
PALETTE_BEGIN = "/* desys:palette begin */"
PALETTE_END = "/* desys:palette end */"


def dirty(root: Path, rel: str) -> bool:
    return bool(git(root, "status", "--porcelain", "--", rel))


def tokens_referenced(root: Path, names: list) -> bool:
    """True when some project file already loads one of these tokens files (any framework:
    JS import, CSS @import, <link>, angular.json/nuxt config "styles"/"css" lists)."""
    pats = [re.compile(r"""['"(/]""" + re.escape(n) + r"""['")]""") for n in names]
    for p in root.rglob("*"):
        if not p.is_file() or p.suffix not in CODE_EXT:
            continue
        rel = p.relative_to(root)
        if set(rel.parts[:-1]) & (SKIP_DIRS | EXTRA_SKIP) or any(x.startswith(".") for x in rel.parts[:-1]):
            continue
        if p.name in ("package-lock.json", "tokens.json", "palette.json", "studio.json"):
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if "tokens.css" in text and any(pt.search(text) for pt in pats):
            return True
    return False


def plan_wiring(root: Path, target: Path, entry_arg):
    """Where to load tokens.css once: a JS entry (import) or the global stylesheet (@import)."""
    entry = Path(entry_arg).resolve() if entry_arg else find_entry(root)
    if entry and entry.is_file():
        lines = entry.read_text(encoding="utf-8").split("\n")
        at = next((i for i, l in enumerate(lines) if re.match(r"import\s", l)), None)
        if at is None:
            at = next((i + 1 for i, l in enumerate(lines)
                       if re.match(r"""\s*['"]use (client|strict)['"]""", l)), 0)
        return entry, at, import_line(entry, target)
    for rel in GLOBAL_CSS:
        css = root / rel
        if css.is_file():
            lines = css.read_text(encoding="utf-8").split("\n")
            at = 1 if lines and lines[0].startswith("@charset") else 0
            r = Path(os.path.relpath(target, css.parent)).as_posix()
            return css, at, f'@import "{r if r.startswith(".") else "./" + r}";'
    return None


def embed_palette(path: Path, css: str):
    """Put the palette block at the end of a tokens.css copy (replacing an older one)."""
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    block = f"{PALETTE_BEGIN}\n{css}{PALETTE_END}\n"
    if PALETTE_BEGIN in text and PALETTE_END in text:
        a = text.index(PALETTE_BEGIN)
        b = text.index(PALETTE_END) + len(PALETTE_END)
        text = text[:a] + block.rstrip("\n") + text[b:]
    else:
        text = text.rstrip("\n") + "\n\n" + block
    path.write_text(text, encoding="utf-8")


def default_css_out(root: Path) -> Path:
    """A tokens.css copy inside the app's source folder (some bundlers, such as Create React
    App, refuse imports from outside src/)."""
    for d in ("src/styles", "src/theme", "src/assets", "app/styles", "styles", "assets/css"):
        if (root / d).is_dir():
            return root / d / "tokens.css"
    for rel in GLOBAL_CSS:                 # next to the global stylesheet
        if (root / rel).is_file():
            return (root / rel).parent / "tokens.css"
    return root / ("src/styles/tokens.css" if (root / "src").is_dir() else "styles/tokens.css")


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description="Connect all app colors to desys tokens")
    ap.add_argument("-o", "--output-dir", default=".", help="Project root")
    ap.add_argument("--slug", help="design-system/<slug> when there are several")
    ap.add_argument("--entry", help="File that should load tokens.css (auto-detected)")
    ap.add_argument("--include-bw", action="store_true", help="Also connect pure #FFFFFF and #000000")
    ap.add_argument("--skip", default="", help=f"Comma list of parts to leave alone: {','.join(CATEGORIES)}")
    ap.add_argument("--write", action="store_true", help="Actually write (default is a dry run)")
    ap.add_argument("--allow-dirty", action="store_true", help="Also change files with uncommitted changes")
    ap.add_argument("--json", action="store_true", help="Print the summary as JSON")
    ap.add_argument("--refresh", action="store_true",
                    help="After writing, rebuild a docker service that serves a built copy of the app")
    ap.add_argument("--refresh-only", action="store_true",
                    help="Only make the running app show the current files (after a studio change)")
    args = ap.parse_args()

    root = Path(args.output_dir).expanduser().resolve()
    if args.refresh_only:
        print("App: " + refresh_app(root))
        return
    ds_dir = root / "design-system" / args.slug if args.slug else find_studio(root)
    tokens_css = ds_dir / "tokens.css"
    if not tokens_css.is_file():
        die(f"{tokens_css} is missing; run studio.py --init-only first")
    tokens = load_tokens(ds_dir)
    cats = set(CATEGORIES) - {c.strip() for c in args.skip.split(",") if c.strip()}
    tv = token_values(tokens_css)
    state_path = ds_dir / "studio.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    css_out = [(root / p).resolve() for p in state.get("css_out") or [] if isinstance(p, str)]
    new_css_out = None
    if not css_out:
        new_css_out = default_css_out(root)
        css_out = [new_css_out]
    legacy_palettes = [p.parent / "palette.css" for p in css_out if (p.parent / "palette.css").is_file()]
    skip = {p.resolve() for p in css_out + legacy_palettes}

    # 1. scan
    files = list(style_files(root, skip))
    uses = {}
    for f in files:
        for _, _, hx, _ in find_colors(f.read_text(encoding="utf-8", errors="ignore")):
            uses[hx] = uses.get(hx, 0) + 1

    # 2. classify
    pal_path = ds_dir / "palette.json"
    palette = load_palette(pal_path)
    unmapped = classify(uses, palette, tokens, args.include_bw)
    css = palette_css(palette, tokens)

    # 3. plan file changes
    changes, skipped_dirty = {}, []
    totals = {c: 0 for c in CATEGORIES}
    in_git = True
    try:
        git(root, "rev-parse", "--is-inside-work-tree")
    except (RuntimeError, FileNotFoundError):
        in_git = False
    for f in files:
        text = f.read_text(encoding="utf-8", errors="ignore")
        new, n = replace_in(text, palette["colors"]) if "colors" in cats else (text, 0)
        new, more = connect_values(new, tv, cats)
        if not n and not any(more.values()):
            continue
        n_all = n + sum(more.values())
        rel = f.relative_to(root).as_posix()
        if in_git and not args.allow_dirty and dirty(root, rel):
            skipped_dirty.append(rel)
            continue
        changes[f] = (new, n_all)
        totals["colors"] += n
        for k, v in more.items():
            totals[k] += v

    # 4. wiring: the app must load tokens.css (palette included) exactly once
    # match "<parent folder>/tokens.css" so another unrelated tokens.css does not count
    names = sorted({f"{p.parent.name}/tokens.css" for p in css_out + [tokens_css]})
    wire_plan = None
    if not tokens_referenced(root, names):
        wire_plan = plan_wiring(root, css_out[0], args.entry)
        if wire_plan is None and (changes or args.write):
            die("could not find where the app loads its global styles. Load "
                f"{css_out[0].relative_to(root).as_posix()} once (JS import, CSS @import or "
                "<link>) and run again, or pass --entry <file>")

    roles = {}
    for hx, info in palette["colors"].items():
        r = info.get("role") or "left as is"
        roles.setdefault(r, {"colors": 0, "uses": 0})
        roles[r]["colors"] += 1
        roles[r]["uses"] += uses.get(hx, 0)
    summary = {
        "design_system": ds_dir.relative_to(root).as_posix(),
        "anchors": palette["anchors"],
        "families": roles,
        "unmapped_hue_groups": unmapped,
        "replacements": sum(n for _, n in changes.values()),
        "by_part": totals,
        "files": sorted(((f.relative_to(root).as_posix(), n) for f, (_, n) in changes.items()),
                        key=lambda kv: -kv[1]),
        "skipped_dirty_files": skipped_dirty,
        "wire": None if not wire_plan else {
            "file": wire_plan[0].relative_to(root).as_posix(), "line": wire_plan[1] + 1,
            "add": wire_plan[2]},
        "tokens_copy": css_out[0].relative_to(root).as_posix(),
        "write": args.write,
    }

    if args.json:
        print(json.dumps(summary, indent=2, ensure_ascii=False))
    else:
        print(f"Design system: {summary['design_system']}")
        print("Families (anchor = the app's color that equals the token today):")
        for r, info in sorted(roles.items(), key=lambda kv: -kv[1]["uses"]):
            anc = palette["anchors"].get(r, "")
            print(f"  {r:12s} {info['colors']:4d} colors {info['uses']:5d} uses  {anc}")
        for g in unmapped:
            print(f"  (no free family) hue {g['hue']}: {', '.join(g['colors'][:6])}")
        print(f"\n{summary['replacements']} replacements in {len(changes)} .css files: "
              + ", ".join(f"{k} {v}" for k, v in totals.items()))
        for rel, n in summary["files"][:15]:
            print(f"  {n:4d}  {rel}")
        if len(summary["files"]) > 15:
            print(f"  ... and {len(summary['files']) - 15} more")
        if skipped_dirty:
            print(f"\nSkipped (uncommitted changes): {', '.join(skipped_dirty)}")
        if new_css_out:
            print(f"\nNew tokens copy (saved as css_out in studio.json): {summary['tokens_copy']}")
        if wire_plan:
            print(f"\n{summary['wire']['file']}: insert at line {summary['wire']['line']}:\n  + {wire_plan[2]}")

    if not args.write:
        if not args.json:
            print("\nDry run. Nothing written. Re-run with --write to apply.")
        return

    # 5. write (guarded)
    if not in_git:
        die("not a git repository; changes could not be reviewed or undone")
    branch = git(root, "branch", "--show-current")
    if branch in {"main", "master", "develop"} or not branch:
        die(f"on branch '{branch or 'detached HEAD'}'. Create a working branch first "
            "(for example: git switch -c chore/desys-connect)")
    if wire_plan and not args.allow_dirty and dirty(root, wire_plan[0].relative_to(root).as_posix()):
        die(f"{wire_plan[0].relative_to(root)} has uncommitted changes; commit them or pass --allow-dirty")

    palette["version"] = PALETTE_VERSION
    pal_path.write_text(json.dumps(palette, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (ds_dir / "palette.css").write_text(css, encoding="utf-8")
    if new_css_out:
        state["css_out"] = [new_css_out.relative_to(root).as_posix()]
        state_path.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        new_css_out.parent.mkdir(parents=True, exist_ok=True)
        new_css_out.write_text(tokens_css.read_text(encoding="utf-8"), encoding="utf-8")
    for p in [tokens_css] + css_out:
        embed_palette(p, css)
    for p in legacy_palettes:          # older connect runs imported palette.css separately
        p.write_text(css, encoding="utf-8")
    written = []
    for f, (new, _) in changes.items():
        f.write_text(new, encoding="utf-8")
        written.append(f.relative_to(root).as_posix())
    if wire_plan:
        e, at, line = wire_plan
        lines = e.read_text(encoding="utf-8").split("\n")
        lines.insert(at, line)
        e.write_text("\n".join(lines), encoding="utf-8")
        if e.relative_to(root).as_posix() not in written:
            written.append(e.relative_to(root).as_posix())
    if not args.json:
        print(f"\nWrote {len(written)} app files. Nothing committed. Review: git diff")
        if written:
            print("Undo: git checkout -- " + " ".join(f"'{w}'" for w in written))
    if args.refresh:
        print("App: " + refresh_app(root))


if __name__ == "__main__":
    main()
