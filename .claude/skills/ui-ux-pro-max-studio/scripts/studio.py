#!/usr/bin/env python3
"""
UI/UX Pro Max Studio - a local visual editor for a ui-ux-pro-max design system.

It opens a page in the browser that shows the palette, typography, spacing,
motion and sample components of a design system, with sliders for the three
design dials (variance, motion, density). Every change is written straight
back to the project:

  <output-dir>/design-system/<slug>/studio.json   studio state (source of truth)
  <output-dir>/design-system/<slug>/tokens.json   W3C DTCG tokens
  <output-dir>/design-system/<slug>/tokens.css    :root CSS variables
  <output-dir>/design-system/<slug>/MASTER.md     only if missing or studio-owned
  --css-out PATH (optional, repeatable)           extra copy of tokens.css, e.g.
                                                  src/styles/tokens.css in the app; saved in
                                                  studio.json and written on every change

Usage:
  python studio.py --output-dir <project-root> -p "Project Name" \
      [--query "product keywords"] [--css-out src/styles/tokens.css] [--port 4545]

Needs Python 3 only (no dependencies) and the ui-ux-pro-max skill installed
next to this skill, or its scripts folder in $UIPRO_SCRIPTS.
"""

import argparse
import csv
import json
import os
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
SKILL_DIR = HERE.parent
ASSETS = SKILL_DIR / "assets"
STUDIO_MARKER = "<!-- managed by ui-ux-pro-max-studio -->"
MAX_BODY = 256 * 1024
DIAL_NAMES = ("variance", "motion", "density")


def _find_core_scripts() -> Path:
    candidates = []
    if os.environ.get("UIPRO_SCRIPTS"):
        candidates.append(Path(os.environ["UIPRO_SCRIPTS"]))
    candidates += [
        SKILL_DIR.parent / "ui-ux-pro-max" / "scripts",
        SKILL_DIR.parent / "ui-ux-pro-max" / "src" / "ui-ux-pro-max" / "scripts",
        SKILL_DIR.parents[2] / "src" / "ui-ux-pro-max" / "scripts",
    ]
    for path in candidates:
        if (path / "design_system.py").is_file():
            return path.resolve()
    sys.exit(
        "ui-ux-pro-max scripts not found. Install the ui-ux-pro-max skill next to "
        "this one, or set UIPRO_SCRIPTS to its scripts folder."
    )


CORE = _find_core_scripts()
sys.path.insert(0, str(CORE))

from agent_rules import write_rules_file  # noqa: E402
from design_system import (  # noqa: E402
    DIAL_TIERS,
    SEMANTIC_COLOR_ENTRIES,
    DesignSystemGenerator,
    build_design_tokens,
    format_master_md,
    format_tokens_css,
    format_tokens_dtcg,
    safe_slug,
)

# Motion dial -> CSS timing tokens. ui-ux-pro-max picks a GSAP snippet for the
# tier; the studio adds plain CSS durations so non-GSAP code can follow the dial.
MOTION_TIMING = {
    "Subtle": {"fast": "100ms", "base": "160ms", "slow": "240ms",
               "ease": "cubic-bezier(0.25, 0.1, 0.25, 1)"},
    "Standard": {"fast": "150ms", "base": "250ms", "slow": "400ms",
                 "ease": "cubic-bezier(0.2, 0.8, 0.2, 1)"},
    "Complex": {"fast": "200ms", "base": "400ms", "slow": "700ms",
                "ease": "cubic-bezier(0.34, 1.56, 0.64, 1)"},
}


def _dial_tier(name: str, value: int) -> dict:
    value = max(1, min(10, int(value)))
    for lo, hi, info in DIAL_TIERS[name]:
        if lo <= value <= hi:
            return info
    return {}


def _font_catalog() -> dict:
    data = CORE.parent / "data"
    pairings, families = [], []
    try:
        with open(data / "typography.csv", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                pairings.append({
                    "name": row.get("Font Pairing Name", ""),
                    "heading": row.get("Heading Font", ""),
                    "body": row.get("Body Font", ""),
                    "mood": row.get("Mood/Style Keywords", ""),
                })
    except OSError:
        pass
    try:
        with open(data / "google-fonts.csv", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                families.append({
                    "family": row.get("Family", ""),
                    "category": row.get("Category", ""),
                    "subsets": row.get("Subsets", ""),
                })
    except OSError:
        pass
    return {"pairings": pairings, "families": families}


def _watch_own_code(interval: float = 2.0):
    """Restart this process when the studio's own code changes (a plugin update or a git
    pull), so an open studio never keeps writing tokens with old code. The page polls and
    reconnects by itself."""
    files = [*HERE.glob("*.py"), CORE / "design_system.py"]

    def stamp():
        return tuple(f.stat().st_mtime if f.exists() else 0 for f in files)
    first = stamp()

    def loop():
        import time
        while True:
            time.sleep(interval)
            if stamp() != first:
                print("Studio code changed: restarting.", flush=True)
                os.environ["DESYS_STUDIO_RESTARTED"] = "1"
                os.execv(sys.executable, [sys.executable, *sys.argv])
    threading.Thread(target=loop, daemon=True).start()


class Studio:
    """Holds the project paths and turns studio state into design-system files."""

    def __init__(self, output_dir: Path, project: str, query: str, css_out: list,
                 lang: str, direction: str):
        self.output_dir = output_dir
        self.project = project
        self.slug = safe_slug(project)
        self.dir = output_dir / "design-system" / self.slug
        self.state_path = self.dir / "studio.json"
        self.css_out = css_out
        self.lock = threading.Lock()
        self.generator = DesignSystemGenerator()
        self.defaults = {"query": query, "lang": lang, "direction": direction}

    # ---------- state ----------
    def load_state(self) -> dict:
        state = {}
        if self.state_path.is_file():
            try:
                state = json.loads(self.state_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                state = {}
        state.setdefault("version", 1)
        state.setdefault("project", self.project)
        state.setdefault("query", self.defaults["query"] or self.project)
        state.setdefault("lang", self.defaults["lang"] or "en")
        state.setdefault("direction", self.defaults["direction"] or "ltr")
        dials = state.setdefault("dials", {})
        for name in DIAL_NAMES:
            dials[name] = max(1, min(10, int(dials.get(name, 5))))
        overrides = state.setdefault("overrides", {})
        overrides.setdefault("colors", {})
        overrides.setdefault("typography", {})
        overrides.setdefault("radius", None)
        return state

    def state_version(self) -> float:
        try:
            return self.state_path.stat().st_mtime
        except OSError:
            return 0.0

    @staticmethod
    def clean_state(raw: dict, base: dict) -> dict:
        """Accept only known fields with safe values from the browser."""
        import re
        hex6 = re.compile(r"^#[0-9A-Fa-f]{6}$")
        font = re.compile(r"^[A-Za-z0-9 \-]{1,60}$")
        radius = re.compile(r"^\d{1,3}(\.\d+)?(px|rem)$")
        state = dict(base)
        if isinstance(raw.get("query"), str):
            state["query"] = raw["query"].strip()[:200] or base["query"]
        if raw.get("direction") in ("ltr", "rtl"):
            state["direction"] = raw["direction"]
        if isinstance(raw.get("lang"), str) and re.match(r"^[A-Za-z\-]{2,12}$", raw["lang"]):
            state["lang"] = raw["lang"]
        dials = dict(base["dials"])
        for name in DIAL_NAMES:
            try:
                dials[name] = max(1, min(10, int((raw.get("dials") or {}).get(name, dials[name]))))
            except (TypeError, ValueError):
                pass
        state["dials"] = dials
        ov = raw.get("overrides") or {}
        keys = {key for _l, key, _v in SEMANTIC_COLOR_ENTRIES}
        colors = {k: v.upper() for k, v in (ov.get("colors") or {}).items()
                  if k in keys and isinstance(v, str) and hex6.match(v)}
        typo = {k: v.strip() for k, v in (ov.get("typography") or {}).items()
                if k in ("heading", "body") and isinstance(v, str) and font.match(v.strip())}
        rad = ov.get("radius")
        state["overrides"] = {
            "colors": colors,
            "typography": typo,
            "radius": rad if isinstance(rad, str) and radius.match(rad) else None,
        }
        return state

    # ---------- generation ----------
    def build(self, state: dict) -> dict:
        dials = state["dials"]
        ds = self.generator.generate(
            state["query"], state.get("project") or self.project,
            variance=dials["variance"], motion=dials["motion"], density=dials["density"],
            lang=state.get("lang"), direction=state.get("direction"),
        )
        generated_colors = dict(ds.get("colors") or {})
        generated_typo = {k: (ds.get("typography") or {}).get(k, "") for k in ("heading", "body")}
        ov = state["overrides"]
        ds["colors"] = {**generated_colors, **ov["colors"]}
        if ov["colors"].get("accent"):
            ds["colors"]["cta"] = ov["colors"]["accent"]
        typo = dict(ds.get("typography") or {})
        for role, family in ov["typography"].items():
            typo[role] = family
        if ov["typography"]:
            typo["tailwind_config"] = ""  # fallbacks no longer match the overridden pair
            fams = [typo.get("heading"), typo.get("body")]
            query = "&".join(
                "family=" + f.replace(" ", "+") + ":wght@400;500;600;700"
                for f in dict.fromkeys(x for x in fams if x)
            )
            typo["google_fonts_url"] = f"https://fonts.googleapis.com/css2?{query}&display=swap"
            typo["css_import"] = f"@import url('{typo['google_fonts_url']}');"
        ds["typography"] = typo
        return {"design_system": ds, "generated": {"colors": generated_colors,
                                                   "typography": generated_typo}}

    def tokens_for(self, state: dict, ds: dict):
        tokens = build_design_tokens(ds)
        tier = (ds.get("dials") or {}).get("motion_label") or _dial_tier("motion", state["dials"]["motion"]).get("tier", "Standard")
        timing = MOTION_TIMING.get(tier, MOTION_TIMING["Standard"])
        radius = state["overrides"]["radius"] or self.default_radius(ds)
        tokens["motion"] = {
            "duration-fast": {"$value": timing["fast"], "$type": "duration"},
            "duration-base": {"$value": timing["base"], "$type": "duration"},
            "duration-slow": {"$value": timing["slow"], "$type": "duration"},
            "ease": {"$value": timing["ease"], "$type": "cubicBezier"},
        }
        tokens["radius"] = {"md": {"$value": radius, "$type": "dimension"}}
        sem = tokens.setdefault("semantic", {})
        sem["motion"] = {k: {"$value": f"{{motion.{k}}}", "$type": v["$type"]}
                         for k, v in tokens["motion"].items()}
        sem["radius"] = {"md": {"$value": "{radius.md}", "$type": "dimension"}}
        tokens["$extensions"] = {"ui-ux-pro-max-studio": {"dials": state["dials"]}}
        css = format_tokens_css(tokens)
        css = css.replace(
            "/* Do not edit directly - modify tokens.json instead */",
            "/* Managed by ui-ux-pro-max-studio - edit in the studio or studio.json */",
        )
        # Load the heading/body fonts, so var(--font-*) shows the studio's fonts in the app.
        # @import must come before every rule, so it goes first.
        typo = ds.get("typography") or {}
        imp = (typo.get("css_import") or "").strip()
        if not imp:
            fams = [f for f in dict.fromkeys((typo.get("heading"), typo.get("body"))) if f]
            if fams:
                q = "&".join("family=" + f.replace(" ", "+") + ":wght@400;500;600;700" for f in fams)
                imp = f"@import url('https://fonts.googleapis.com/css2?{q}&display=swap');"
        if imp:
            css = imp + "\n" + css
        if state.get("direction") == "rtl":
            css += "\n/* === DIRECTION === */\n:root {\n  direction: rtl;\n}\n"
        d = state["dials"]
        css += (
            "\n/* === DIALS === */\n:root {\n"
            f"  --dial-variance: {d['variance']};\n"
            f"  --dial-motion: {d['motion']};\n"
            f"  --dial-density: {d['density']};\n"
            "}\n"
            "\n@media (prefers-reduced-motion: reduce) {\n  :root {\n"
            "    --motion-duration-fast: 0ms;\n    --motion-duration-base: 0ms;\n"
            "    --motion-duration-slow: 0ms;\n  }\n}\n"
        )
        return tokens, css

    @staticmethod
    def default_radius(ds: dict) -> str:
        effects = ((ds.get("style") or {}).get("effects") or "").lower()
        if "sharp corners" in effects or "0px" in effects:
            return "0px"
        if "rounded" in effects or "soft" in effects or "pill" in effects:
            return "16px"
        return "8px"

    # ---------- persistence ----------
    def save(self, state: dict) -> dict:
        built = self.build(state)
        ds = built["design_system"]
        tokens, css = self.tokens_for(state, ds)
        self.dir.mkdir(parents=True, exist_ok=True)
        written = []

        def write(path: Path, text: str):
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, path)
            written.append(str(path))

        # The app palette from /desys:connect (colors defined relative to these tokens)
        # rides along in tokens.css, so the app needs a single import.
        palette = self.dir / "palette.css"
        if palette.is_file():
            css += ("\n/* desys:palette begin */\n" + palette.read_text(encoding="utf-8")
                    + "/* desys:palette end */\n")
        write(self.dir / "tokens.json", format_tokens_dtcg(tokens))
        write(self.dir / "tokens.css", css)
        # Also every css_out already saved in studio.json, so a studio started without
        # --css-out still updates the copy the app imports.
        targets = list(self.css_out)
        for rel in state.get("css_out") or []:
            t = (self.output_dir / rel).resolve() if isinstance(rel, str) else None
            if t and self.output_dir in t.parents and t not in targets:
                targets.append(t)
        for target in targets:
            write(target, css)
        master = self.dir / "MASTER.md"
        master_note = "updated"
        if not master.exists() or STUDIO_MARKER in master.read_text(encoding="utf-8")[:400]:
            write(master, STUDIO_MARKER + "\n" + format_master_md(ds, "css"))
        else:
            master_note = "kept (not studio-owned; regenerate with --force in ui-ux-pro-max to replace)"
        state = {**state, "css_out": [p.relative_to(self.output_dir).as_posix() for p in targets]}
        write(self.state_path, json.dumps(state, indent=2, ensure_ascii=False) + "\n")
        return {"written": written, "master": master_note}

    def payload(self, state: dict) -> dict:
        built = self.build(state)
        tokens, css = self.tokens_for(state, built["design_system"])
        return {
            "state": state,
            "design_system": built["design_system"],
            "generated": built["generated"],
            "css": css,
            "radius": state["overrides"]["radius"] or self.default_radius(built["design_system"]),
            "color_roles": [{"label": l, "key": k, "var": v} for l, k, v in SEMANTIC_COLOR_ENTRIES],
            "dial_tiers": {n: [{"lo": lo, "hi": hi, "label": info["label"]}
                               for lo, hi, info in DIAL_TIERS[n]] for n in DIAL_NAMES},
            "paths": {
                "dir": str(self.dir),
                "css_out": [str(p) for p in self.css_out],
            },
            "version": self.state_version(),
        }


def make_handler(studio: Studio, port: int):
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    fonts_cache = {}

    class Handler(BaseHTTPRequestHandler):
        server_version = "UIProStudio/1"

        def log_message(self, fmt, *args):  # quiet
            pass

        def _send(self, code: int, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, obj):
            self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8")

        def _host_ok(self) -> bool:
            return self.headers.get("Host", "") in allowed_hosts

        def _origin_ok(self) -> bool:
            origin = self.headers.get("Origin")
            if not origin:
                return True
            return urlsplit(origin).netloc in allowed_hosts

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, b"forbidden", "text/plain")
            path = urlsplit(self.path).path
            if path in ("/", "/index.html"):
                return self._send(200, (ASSETS / "studio.html").read_bytes(),
                                  "text/html; charset=utf-8")
            if path == "/api/state":
                with studio.lock:
                    state = studio.load_state()
                    return self._json(200, studio.payload(state))
            if path == "/api/version":
                return self._json(200, {"version": studio.state_version()})
            if path == "/api/fonts":
                if not fonts_cache:
                    fonts_cache.update(_font_catalog())
                return self._json(200, fonts_cache)
            return self._send(404, b"not found", "text/plain")

        def do_POST(self):
            if not (self._host_ok() and self._origin_ok()):
                return self._send(403, b"forbidden", "text/plain")
            if "application/json" not in self.headers.get("Content-Type", ""):
                return self._send(415, b"json only", "text/plain")
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > MAX_BODY:
                return self._send(413, b"bad size", "text/plain")
            try:
                raw = json.loads(self.rfile.read(length).decode("utf-8"))
            except ValueError:
                return self._send(400, b"bad json", "text/plain")
            path = urlsplit(self.path).path
            with studio.lock:
                base = studio.load_state()
                state = studio.clean_state(raw if isinstance(raw, dict) else {}, base)
                if path == "/api/preview":
                    return self._json(200, studio.payload(state))
                if path == "/api/save":
                    result = studio.save(state)
                    out = studio.payload(state)
                    out["saved"] = result
                    return self._json(200, out)
            return self._send(404, b"not found", "text/plain")

    return Handler


def main():
    parser = argparse.ArgumentParser(description="UI/UX Pro Max Studio")
    parser.add_argument("--output-dir", "-o", required=True,
                        help="Project root; design-system/<slug>/ is created here")
    parser.add_argument("--project-name", "-p", required=True)
    parser.add_argument("--query", "-q", default="",
                        help="Product keywords for a new design system (ignored once studio.json exists)")
    parser.add_argument("--css-out", action="append", default=[],
                        help="Extra path (relative to --output-dir) that receives tokens.css on every save")
    parser.add_argument("--lang", default="")
    parser.add_argument("--direction", choices=["ltr", "rtl"], default=None)
    parser.add_argument("--port", type=int, default=4545)
    parser.add_argument("--no-open", action="store_true", help="Do not open a browser")
    parser.add_argument("--init-only", action="store_true",
                        help="Write the files once and exit (no server)")
    parser.add_argument("--write-rules", nargs="?", const="CLAUDE.md", default=None,
                        metavar="FILE",
                        help="Also keep the design-system rules in an instructions file "
                             "(default CLAUDE.md). Not needed with the plugin, whose "
                             "SessionStart hook supplies the rules.")
    args = parser.parse_args()

    out = Path(args.output_dir).expanduser().resolve()
    if not out.is_dir():
        sys.exit(f"--output-dir does not exist: {out}")
    css_out = []
    for p in args.css_out:
        target = (out / p).resolve()
        if out not in target.parents:
            sys.exit(f"--css-out must stay inside --output-dir: {p}")
        css_out.append(target)

    studio = Studio(out, args.project_name, args.query, css_out, args.lang, args.direction)
    with studio.lock:
        state = studio.load_state()
        result = studio.save(state)
    print("Design system files:")
    for path in result["written"]:
        print("  " + path)
    if args.write_rules:
        rules = (out / args.write_rules).resolve()
        if out not in rules.parents:
            sys.exit(f"--write-rules must stay inside --output-dir: {args.write_rules}")
        print("Agent rules: " + write_rules_file(out, studio.state_path, str(rules.relative_to(out))))
    if args.init_only:
        return

    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(studio, args.port))
    url = f"http://127.0.0.1:{args.port}/"
    print(f"Studio running at {url}  (Ctrl+C to stop)")
    if not args.no_open:
        if not os.environ.get("DESYS_STUDIO_RESTARTED"):
            threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        _watch_own_code()
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStudio stopped.")


if __name__ == "__main__":
    main()
