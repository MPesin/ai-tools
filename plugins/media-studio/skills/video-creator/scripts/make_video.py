#!/usr/bin/env python3
"""Turn a storyboard (JSON) into a narrated MP4 video with designed slides and captions.

Usage:
  python make_video.py storyboard.json --preview out/preview.png   # fast: slides only, no audio
  python make_video.py storyboard.json -o out/video.mp4            # full render
  python make_video.py storyboard.json -o out/draft.mp4 --draft    # half size, 15 fps, quick check

See ../SKILL.md for the storyboard format.
Needs: Python 3.9+, Pillow, ffmpeg. Text-to-speech comes from audiokit.py (same folder).
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import struct
import subprocess
import sys
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import audiokit as ak  # noqa: E402

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont, features
except ImportError:
    if not ak.pip_install("Pillow"):
        raise SystemExit("Pillow is required: pip install Pillow")
    from PIL import Image, ImageDraw, ImageFilter, ImageFont, features

SKILL_DIR = Path(__file__).resolve().parent.parent
BUNDLED_FONT = SKILL_DIR / "assets" / "fonts" / "Heebo.ttf"   # Latin + Hebrew, variable weight
FORMATS = {"landscape": (1920, 1080), "portrait": (1080, 1920), "square": (1080, 1080)}
THEMES = {
    "midnight": dict(bg="#0B1020", bg2="#1C2756", fg="#F5F7FF", muted="#AAB6D3", accent="#5EEAD4"),
    "paper":    dict(bg="#FBF8F3", bg2="#EDE6DA", fg="#1F2430", muted="#5B6272", accent="#E4572E"),
    "sunset":   dict(bg="#2B1055", bg2="#B5305F", fg="#FFFFFF", muted="#F1D5E2", accent="#FFD166"),
    "forest":   dict(bg="#0E2620", bg2="#1E5A45", fg="#F2FBF6", muted="#B5D5C7", accent="#F2C14E"),
    "slate":    dict(bg="#14171C", bg2="#2A303A", fg="#FFFFFF", muted="#A8B0BD", accent="#7CC4FF"),
}
RTL_LANGS = {"he", "ar", "fa", "ur", "yi"}
RAQM = features.check("raqm")


@lru_cache(maxsize=None)
def font_codepoints(path: str) -> frozenset | None:
    """Code points a TrueType/OpenType font has glyphs for, read from its cmap table.

    Returns None when the file cannot be read this way (a collection, an unusual cmap).
    """
    try:
        data = Path(path).read_bytes()
        cmap = None
        for i in range(struct.unpack(">H", data[4:6])[0]):
            tag, _, off, length = struct.unpack(">4sLLL", data[12 + 16 * i:28 + 16 * i])
            if tag == b"cmap":
                cmap = data[off:off + length]
        cps: set[int] = set()
        for i in range(struct.unpack(">H", cmap[2:4])[0]):
            plat, enc, off = struct.unpack(">HHL", cmap[4 + 8 * i:12 + 8 * i])
            if plat != 0 and (plat, enc) not in ((3, 1), (3, 10)):      # Unicode subtables only
                continue
            fmt = struct.unpack(">H", cmap[off:off + 2])[0]
            if fmt == 4:                                               # Basic Multilingual Plane
                n2 = struct.unpack(">H", cmap[off + 6:off + 8])[0]
                n, a = n2 // 2, off + 14
                ends = struct.unpack(f">{n}H", cmap[a:a + n2])
                starts = struct.unpack(f">{n}H", cmap[a + n2 + 2:a + 2 * n2 + 2])
                deltas = struct.unpack(f">{n}H", cmap[a + 2 * n2 + 2:a + 3 * n2 + 2])
                ro = a + 3 * n2 + 2
                offs = struct.unpack(f">{n}H", cmap[ro:ro + n2])
                for k in range(n):
                    for c in range(starts[k], min(ends[k], 0xFFFE) + 1):
                        if offs[k]:
                            q = ro + 2 * k + offs[k] + 2 * (c - starts[k])
                            glyph = struct.unpack(">H", cmap[q:q + 2])[0]
                        else:
                            glyph = (c + deltas[k]) & 0xFFFF
                        if glyph:
                            cps.add(c)
            elif fmt == 12:                                            # full Unicode
                for k in range(struct.unpack(">L", cmap[off + 12:off + 16])[0]):
                    lo, hi, _ = struct.unpack(">LLL", cmap[off + 16 + 12 * k:off + 28 + 12 * k])
                    cps.update(range(lo, hi + 1))
        return frozenset(cps) or None
    except Exception:
        return None


def missing_glyphs(path: str, text: str) -> list[str]:
    """Visible characters of `text` the font has no glyph for (they would draw as boxes)."""
    cps = font_codepoints(str(path))
    if cps is None:
        return []
    return sorted(ch for ch in set(text)
                  if ord(ch) not in cps and unicodedata.category(ch)[0] not in "CZ")


def hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


RTL_CHARS = re.compile("[\u0590-\u08FF\uFB1D-\uFEFC]")


def is_rtl_text(s: str) -> bool:
    for ch in s:
        if "\u0590" <= ch <= "\u08FF" or "\uFB1D" <= ch <= "\uFEFC":
            return True
        if ch.isalpha():
            return False
    return False


# ----------------------------------------------------------------------------- text

class Typesetter:
    """Wraps and draws text, handling right-to-left languages and font choice."""

    def __init__(self, lang: str, font_path: str | None, all_text: str, base_dir: Path | None = None):
        self.rtl = ak.short_lang(lang) in RTL_LANGS
        self.path = self._choose_font(lang, font_path, all_text, base_dir)
        self._cache: dict = {}
        self._bidi = None
        if not RAQM and (self.rtl or RTL_CHARS.search(all_text)):
            try:
                from bidi.algorithm import get_display
            except ImportError:
                ak.pip_install("python-bidi")
                try:
                    from bidi.algorithm import get_display
                except ImportError:
                    get_display = None
                    ak.log("[video] WARNING: no RTL text support (Pillow lacks raqm and python-bidi "
                           "is unavailable); right-to-left text may render reversed.")
            self._bidi = get_display

    @staticmethod
    def _choose_font(lang, font_path, all_text, base_dir=None) -> str:
        if font_path:
            p = ak.resolve_path(font_path, base_dir)    # relative to the storyboard, like images
            if not p.exists():
                raise SystemExit(f"font not found: {p}")
            return str(p)
        # the bundled font is used only when it really has a glyph for every character
        missing = missing_glyphs(BUNDLED_FONT, all_text) if BUNDLED_FONT.exists() else []
        if BUNDLED_FONT.exists() and not missing:
            return str(BUNDLED_FONT)
        # another script (Arabic, Cyrillic, CJK, ...) or symbols such as arrows: ask
        # fontconfig for a font of this language that also has the missing characters
        if shutil.which("fc-match"):
            pattern = f":lang={ak.short_lang(lang)}"
            if missing:
                pattern += ":charset=" + " ".join(f"{ord(ch):x}" for ch in missing[:60])
            p = subprocess.run(["fc-match", "-f", "%{file}", pattern], capture_output=True, text=True)
            if p.returncode == 0 and p.stdout.strip() and Path(p.stdout.strip()).exists():
                ak.log(f"[video] using system font {p.stdout.strip()} for language '{lang}'"
                       + (f" (the bundled font lacks: {' '.join(missing[:12])})" if missing else ""))
                return p.stdout.strip()
        for cand in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                     "/System/Library/Fonts/Supplemental/Arial Unicode.ttf", "C:/Windows/Fonts/arial.ttf"):
            if Path(cand).exists():
                return cand
        return str(BUNDLED_FONT)

    def font(self, size: float, weight: int = 400):
        key = (int(size), weight)
        if key not in self._cache:
            f = ImageFont.truetype(self.path, int(size))
            try:
                f.set_variation_by_axes([weight])
            except Exception:
                pass  # not a variable font
            self._cache[key] = f
        return self._cache[key]

    def _kw(self, text: str) -> dict:
        return {"direction": "rtl" if is_rtl_text(text) else "ltr"} if RAQM else {}

    def width(self, text: str, font) -> float:
        return font.getlength(text, **self._kw(text))

    def wrap(self, text: str, font, max_w: float, balance: bool = False) -> list[str]:
        """Word-wrap. With balance=True, lines come out similar in length (no one-word last line)."""
        lines = self._wrap(text, font, max_w)
        if balance and len(lines) > 1 and "\n" not in str(text):
            lo, hi = max_w * 0.4, max_w
            for _ in range(7):      # narrowest width that keeps the same number of lines
                mid = (lo + hi) / 2
                trial = self._wrap(text, font, mid)
                if len(trial) == len(lines) and all(self.width(l, font) <= max_w for l in trial):
                    hi, best = mid, trial
                    lines = best
                else:
                    lo = mid
        return lines

    def _wrap(self, text: str, font, max_w: float) -> list[str]:
        lines: list[str] = []
        for para in str(text).split("\n"):
            cur = ""
            for word in para.split():
                trial = f"{cur} {word}".strip()
                if cur and self.width(trial, font) > max_w:
                    lines.append(cur)
                    cur = word
                else:
                    cur = trial
            lines.append(cur)
        return lines

    def fit(self, text: str, max_w: float, sizes: list[float], weight: int, max_lines: int,
            balance: bool = False):
        """Largest size from `sizes` at which the text wraps into at most `max_lines`."""
        for size in sizes:
            f = self.font(size, weight)
            lines = self.wrap(text, f, max_w, balance)
            if len(lines) <= max_lines and all(self.width(l, f) <= max_w for l in lines):
                return f, lines, size
        return f, lines, size

    def draw_lines(self, d: ImageDraw.ImageDraw, lines: list[str], font, x: float, y: float,
                   fill, line_h: float, align: str = "start") -> float:
        """Draw lines. x is the start edge ("start": left in LTR, right in RTL) or the centre.

        y is the top of the first line. Text is anchored on its baseline (0.8 em below y)
        so spacing depends only on the font size, not on each font's own metrics.
        """
        base = font.size * 0.8
        for line in lines:
            kw = self._kw(line)
            # without raqm, reorder every line that holds right-to-left characters, also one
            # that opens with a Latin word (base direction = first strong character, as raqm)
            shown = line if (RAQM or not self._bidi or not RTL_CHARS.search(line)) else \
                self._bidi(line, base_dir="R" if is_rtl_text(line) else "L")
            anchor = "ms" if align == "center" else ("rs" if self.rtl else "ls")
            d.text((x, y + base), shown, font=font, fill=fill, anchor=anchor, **kw)
            y += line_h
        return y


# ----------------------------------------------------------------------------- slides

class Renderer:
    def __init__(self, board: dict, W: int, H: int, base_dir: Path):
        self.W, self.H, self.base = W, H, base_dir
        self.portrait = H > W * 1.2
        # type scale: tall and square canvases have room for (and need) larger text
        self.s = min(W, H) / 1080 * (1.3 if self.portrait else 1.12 if H == W else 1.0)
        theme = board.get("theme", "midnight")
        t = dict(THEMES["midnight"])
        if isinstance(theme, str):
            if theme not in THEMES:
                raise SystemExit(f"unknown theme '{theme}'. Choose from {', '.join(THEMES)} or give colours.")
            t.update(THEMES[theme])
        else:
            t.update(theme)
        self.c = {k: hex_rgb(v) for k, v in t.items()}
        self.captions = bool(board.get("captions", True))
        all_text = json.dumps(board.get("scenes", []), ensure_ascii=False) + board.get("title", "")
        all_text = re.sub(r'"(image|background|type|fit|voice)": *"[^"]*"', "", all_text)
        self.ts = Typesetter(board.get("language", "en"), board.get("font"), all_text, base_dir)
        self.rtl = self.ts.rtl
        self.mx = int(W * (0.08 if self.portrait else 0.09))
        self.top = int(H * (0.13 if self.portrait else 0.11))
        if self.captions:
            self.bottom = int(H * (0.74 if self.portrait else 0.80))
            self.cap_bottom = int(H * (0.84 if self.portrait else 0.945))
        else:
            self.bottom = int(H * (0.88 if self.portrait else 0.90))
            self.cap_bottom = self.bottom
        self._bg = None

    # --- backgrounds
    def theme_bg(self) -> Image.Image:
        if self._bg is None:
            W, H, c = self.W, self.H, self.c
            g = Image.linear_gradient("L")
            grad = Image.blend(g, g.transpose(Image.ROTATE_90), 0.45).resize((W, H))
            bg = Image.composite(Image.new("RGB", (W, H), c["bg2"]), Image.new("RGB", (W, H), c["bg"]), grad)
            # soft accent glow in one corner gives the flat gradient some depth
            glow = Image.new("L", (W // 8, H // 8), 0)
            gd = ImageDraw.Draw(glow)
            gx = 0.14 if self.rtl else 0.86
            gd.ellipse([W // 8 * (gx - 0.22), H // 8 * -0.25, W // 8 * (gx + 0.22), H // 8 * 0.3], fill=70)
            glow = glow.filter(ImageFilter.GaussianBlur(W // 60)).resize((W, H))
            bg = Image.composite(Image.new("RGB", (W, H), c["accent"]), bg, glow)
            self._bg = bg
        return self._bg

    def load_image(self, ref: str) -> Image.Image:
        p = Path(ref).expanduser()
        if not p.is_absolute():
            p = self.base / p
        if not p.exists():
            raise SystemExit(f"image not found: {p}")
        im = Image.open(p)
        return im.convert("RGBA") if (im.mode in ("RGBA", "LA", "PA") or "transparency" in im.info) else im.convert("RGB")

    def image_box(self, labelled: bool = False):
        """(width, height) and top y of the area a "fit": "contain" image is fitted into."""
        y0 = self.top * (1.25 if labelled else 0.5)
        w = self.W - 2 * self.mx * 0.6
        h = self.bottom - 36 * self.s - y0
        return (int(w), int(h)), int(y0)

    def cover_source(self, img: Image.Image, zoom: float = 1.14) -> Image.Image:
        """Scale an image so it covers the canvas with spare room for a slow zoom."""
        W, H = self.W, self.H
        k = max(W / img.width, H / img.height) * zoom
        img = img.resize((max(W, round(img.width * k)), max(H, round(img.height * k))), Image.LANCZOS)
        return img

    def kenburns(self, src: Image.Image, p: float, direction: int) -> Image.Image:
        """Frame of a slow zoom: p runs 0..1 over the scene."""
        W, H = self.W, self.H
        p = min(max(p, 0.0), 1.0)
        z = 1.0 + 0.12 * (p if direction else 1 - p)          # zoom in or out
        cw, ch = W * 1.14 / z, H * 1.14 / z
        cw, ch = min(cw, src.width), min(ch, src.height)
        cx = src.width / 2 + (src.width - cw) * 0.25 * (p - 0.5) * (1 if direction else -1)
        cy = src.height / 2
        box = (cx - cw / 2, cy - ch / 2, cx + cw / 2, cy + ch / 2)
        return src.resize((W, H), Image.BILINEAR, box=box)

    # --- overlays (transparent layers holding the text of one build step)
    def overlays(self, sc: dict, on_image: bool) -> list[Image.Image]:
        kind = sc.get("type", "bullets" if sc.get("bullets") else "title")
        fn = {"title": self._title, "section": self._title, "bullets": self._bullets, "text": self._text,
              "quote": self._quote, "stat": self._stat, "image": self._image_label}.get(kind)
        if fn is None:
            raise SystemExit(f"unknown scene type '{kind}'. Use title, section, bullets, text, quote, stat or image.")
        col = dict(self.c)
        if on_image:
            col.update(fg=(255, 255, 255), muted=(225, 228, 235))
        return fn(sc, col)

    def _layer(self):
        im = Image.new("RGBA", (self.W, self.H), (0, 0, 0, 0))
        return im, ImageDraw.Draw(im)

    @property
    def x0(self) -> int:  # start edge for text
        return self.W - self.mx if self.rtl else self.mx

    def _bar(self, d, x, y, w, h, col):
        x1 = x - w if self.rtl else x
        d.rounded_rectangle([x1, y, x1 + w, y + h], radius=h / 2, fill=col)

    def _title(self, sc, col):
        s, W = self.s, self.W
        im, d = self._layer()
        maxw = W - 2 * self.mx
        big = sc.get("type") != "section"
        f, lines, size = self.ts.fit(sc.get("title", ""), maxw, [x * s for x in ((124, 108, 92, 78, 66) if big else (96, 84, 72, 62))], 800, 3, True)
        lh = size * 1.12
        sub = sc.get("subtitle")
        fs = self.ts.font(44 * s, 400)
        sub_lines = self.ts.wrap(sub, fs, maxw * 0.86, True) if sub else []
        kicker = sc.get("kicker")
        fk = self.ts.font(34 * s, 700)
        block = (60 * s if kicker else 0) + lh * len(lines) + (56 * s + 58 * s * len(sub_lines) if sub_lines else 0) + 40 * s
        y = self.top + max(0, (self.bottom - self.top - block) / 2)
        cx = W / 2
        if kicker:
            self.ts.draw_lines(d, [kicker.upper()], fk, cx, y, col["accent"], 0, "center")
            y += 60 * s
        y = self.ts.draw_lines(d, lines, f, cx, y, col["fg"], lh, "center")
        y += 22 * s
        d.rounded_rectangle([cx - 70 * s, y, cx + 70 * s, y + 10 * s], radius=5 * s, fill=col["accent"])
        y += 44 * s
        if sub_lines:
            self.ts.draw_lines(d, sub_lines, fs, cx, y, col["muted"], 58 * s, "center")
        return [im]

    def _heading(self, d, sc, col) -> float:
        """Draw a slide heading at the top; return the y where the body starts."""
        s = self.s
        y = self.top
        title = sc.get("title")
        if not title:
            return y
        maxw = self.W - 2 * self.mx
        f, lines, size = self.ts.fit(title, maxw, [x * s for x in (80, 70, 60, 52)], 800, 2)
        y = self.ts.draw_lines(d, lines, f, self.x0, y, col["fg"], size * 1.14)
        y += 16 * s
        self._bar(d, self.x0, y, 110 * s, 9 * s, col["accent"])
        return y + 54 * s

    def _bullets(self, sc, col):
        s = self.s
        bullets = [str(b) for b in sc.get("bullets", [])]
        base, d = self._layer()
        y0 = self._heading(d, sc, col)
        indent = 58 * s
        maxw = self.W - 2 * self.mx - indent
        avail = self.bottom - y0
        for size in (64, 58, 52, 46, 41, 36, 32):
            f = self.ts.font(size * s, 500)
            lh = size * s * 1.28
            gap = size * s * 0.62
            wrapped = [self.ts.wrap(b, f, maxw) for b in bullets]
            total = sum(len(w) * lh for w in wrapped) + gap * max(len(bullets) - 1, 0)
            if total <= avail:
                break
        layers = [base]
        y = y0
        if total < avail:   # nudge the list down so it does not hug the heading
            y += (avail - total) * 0.3 if self.portrait else min((avail - total) * 0.25, 70 * s)
        for lines in wrapped:
            im = layers[-1].copy()
            d = ImageDraw.Draw(im)
            r = size * s * 0.17
            cy = y + size * s * 0.56
            bx = self.x0 - r * 1.6 if self.rtl else self.x0 + r * 1.6
            d.ellipse([bx - r, cy - r, bx + r, cy + r], fill=col["accent"])
            tx = self.x0 - indent if self.rtl else self.x0 + indent
            y = self.ts.draw_lines(d, lines, f, tx, y, col["fg"], lh) + gap
            layers.append(im)
        return layers if bullets else [base]

    def _text(self, sc, col):
        s = self.s
        im, d = self._layer()
        y = self._heading(d, sc, col)
        maxw = self.W - 2 * self.mx
        for size in (50, 44, 39, 34, 30):
            f = self.ts.font(size * s, 400)
            lines = self.ts.wrap(sc.get("text", ""), f, maxw)
            if len(lines) * size * s * 1.42 <= self.bottom - y:
                break
        spare = self.bottom - y - len(lines) * size * s * 1.42
        if spare > 0 and self.portrait:
            y += spare * 0.3
        self.ts.draw_lines(d, lines, f, self.x0, y, col["fg"], size * s * 1.42)
        return [im]

    def _quote(self, sc, col):
        s, W = self.s, self.W
        im, d = self._layer()
        maxw = (W - 2 * self.mx) * 0.9
        text = sc.get("text") or sc.get("quote", "")
        for size in (76, 66, 58, 50, 44, 38):
            f = self.ts.font(size * s, 600)
            lines = self.ts.wrap(text, f, maxw, True)
            if len(lines) <= (7 if self.portrait else 4):
                break
        lh = size * s * 1.3
        attr = sc.get("attribution")
        block = 100 * s + lh * len(lines) + (80 * s if attr else 0)
        y = self.top + max(0, (self.bottom - self.top - block) / 2)
        fq = self.ts.font(220 * s, 800)
        d.text((W / 2, y + 158 * s), "\u201d" if self.rtl else "\u201c", font=fq, fill=col["accent"], anchor="ms")
        y += 100 * s
        y = self.ts.draw_lines(d, lines, f, W / 2, y, col["fg"], lh, "center")
        if attr:
            self.ts.draw_lines(d, [f"\u2014 {attr}"], self.ts.font(38 * s, 400), W / 2, y + 26 * s, col["muted"], 0, "center")
        return [im]

    def _stat(self, sc, col):
        s, W = self.s, self.W
        im, d = self._layer()
        maxw = W - 2 * self.mx
        value = str(sc.get("value", ""))
        f, vlines, vsize = self.ts.fit(value, maxw, [x * s for x in (300, 250, 200, 160, 120)], 900, 1)
        fl = self.ts.font(52 * s, 500)
        label_lines = self.ts.wrap(sc.get("label", ""), fl, maxw * 0.8, True) if sc.get("label") else []
        title = sc.get("title")
        ft = self.ts.font(40 * s, 700)
        block = (70 * s if title else 0) + vsize * 1.0 + 66 * s * len(label_lines)
        y = self.top + max(0, (self.bottom - self.top - block) / 2)
        if title:
            self.ts.draw_lines(d, [title.upper()], ft, W / 2, y, col["muted"], 0, "center")
            y += 70 * s
        self.ts.draw_lines(d, vlines, f, W / 2, y, col["accent"], 0, "center")
        y += vsize * 1.0
        self.ts.draw_lines(d, label_lines, fl, W / 2, y, col["fg"], 66 * s, "center")
        return [im]

    def _image_label(self, sc, col):
        s = self.s
        im, d = self._layer()
        label = sc.get("title") or sc.get("caption")
        if label:
            f, lines, size = self.ts.fit(label, (self.W - 2 * self.mx) * 0.8, [x * s for x in (50, 44, 38)], 700, 2)
            lh = size * 1.25
            w = max(self.ts.width(l, f) for l in lines)
            pad = 26 * s
            y = self.top * 0.55
            x1 = self.x0 - w - 2 * pad if self.rtl else self.x0
            d.rounded_rectangle([x1, y, x1 + w + 2 * pad, y + lh * len(lines) + pad * 1.5], radius=18 * s, fill=(0, 0, 0, 170))
            self.ts.draw_lines(d, lines, f, self.x0 - pad if self.rtl else self.x0 + pad, y + pad * 0.6, (255, 255, 255), lh)
        return [im]

    # --- captions
    def caption_strip(self, text: str):
        s = self.s
        size = (50 if self.portrait else 44) * s
        f = self.ts.font(size, 600)
        maxw = self.W * (0.84 if self.portrait else 0.74)
        lines = self.ts.wrap(text, f, maxw, True)
        lh = size * 1.3
        w = max(self.ts.width(l, f) for l in lines)
        pad_x, pad_y = 30 * s, 16 * s
        bw, bh = int(w + 2 * pad_x), int(lh * len(lines) + 2 * pad_y)
        im = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle([0, 0, bw - 1, bh - 1], radius=16 * s, fill=(0, 0, 0, 185))
        self.ts.draw_lines(d, lines, f, bw / 2, pad_y + size * 0.08, (255, 255, 255), lh, "center")
        return im, ((self.W - bw) // 2, self.cap_bottom - bh)


def caption_chunks(text: str, max_chars: int) -> list[str]:
    """Split narration into caption-sized pieces at sentence and phrase boundaries."""
    text = ak.clean_for_speech(ak.shown(text))
    pieces: list[str] = []
    for sent in re.split(r"(?<=[.!?…։。！？])\s+", text):
        cur = ""
        for part in re.split(r"(?<=[,;:–—،])\s+", sent):
            if cur and len(cur) + len(part) + 1 > max_chars:
                pieces.append(cur)
                cur = part
            else:
                cur = f"{cur} {part}".strip()
        if cur:
            pieces.append(cur)
    out: list[str] = []
    for p in pieces:          # hard-wrap anything still too long, on word boundaries
        n = -(-len(p) // max_chars) if len(p) > max_chars * 1.25 else 1
        words, cur = p.split(), ""
        target = len(p) / n          # equal parts read better than "full line + leftover"
        for w in words:
            if cur and len(cur) + len(w) + 1 > target * 1.08 and n > 1:
                out.append(cur)
                cur, n = w, n - 1
            else:
                cur = f"{cur} {w}".strip()
        if cur:
            out.append(cur)
    return out


# ----------------------------------------------------------------------------- scenes

class Scene:
    """Everything needed to draw one scene at any moment in time."""

    def __init__(self, r: Renderer, sc: dict, index: int):
        self.r, self.sc, self.index = r, sc, index
        kind = sc.get("type", "bullets" if sc.get("bullets") else "title")
        self.kind = kind
        self.src = None       # moving photo background
        self.static_bg = None
        img_ref = sc.get("image") if kind == "image" else sc.get("background")
        on_image = False
        if img_ref:
            img = r.load_image(img_ref)
            if kind == "image" and sc.get("fit", "cover") == "contain":
                bg = r.theme_bg().copy()
                (box_w, box_h), y0 = r.image_box(bool(sc.get("title") or sc.get("caption")))
                k = min(box_w / img.width, box_h / img.height)
                im2 = img.resize((round(img.width * k), round(img.height * k)), Image.LANCZOS).convert("RGBA")
                if img.mode != "RGBA":      # opaque pictures get rounded corners, like a card
                    mask = Image.new("L", im2.size, 0)
                    ImageDraw.Draw(mask).rounded_rectangle([0, 0, im2.width - 1, im2.height - 1], radius=22 * r.s, fill=255)
                    im2.putalpha(mask)
                bg.paste(im2, ((r.W - im2.width) // 2, int(y0 + (box_h - im2.height) / 2)), im2)
                self.static_bg = bg
            else:
                src = r.cover_source(img.convert("RGB"))
                if kind != "image":   # darken so text stays readable
                    src = Image.blend(src, Image.new("RGB", src.size, (0, 0, 0)), float(sc.get("scrim", 0.6)))
                    on_image = True
                self.src = src
        else:
            self.static_bg = r.theme_bg()
        self.layers = r.overlays(sc, on_image)
        self.step_times = [0.0] * len(self.layers)   # when each build step appears
        self.caps: list[tuple[float, float, str]] = []   # (start, end, text) relative to scene
        self.audio: list[tuple[float, Path]] = []
        self.duration = float(sc.get("duration", 3.5))
        self._cache: dict = {}
        self._strips: dict = {}

    def base(self, step: int, t: float) -> Image.Image:
        if self.src is None:
            key = ("b", step)
            if key not in self._cache:
                im = self.static_bg.convert("RGBA")
                im.alpha_composite(self.layers[step])
                self._cache[key] = im.convert("RGB")
            return self._cache[key]
        im = self.r.kenburns(self.src, t / max(self.duration, 0.1), self.index % 2).convert("RGBA")
        im.alpha_composite(self.layers[step])
        return im.convert("RGB")

    def frame(self, t: float) -> Image.Image:
        step = 0
        for k, st in enumerate(self.step_times):
            if t >= st:
                step = k
        cap = next((i for i, (a, b, _) in enumerate(self.caps) if a <= t < b), None) if self.r.captions else None
        fade = 0.3
        in_fade = step > 0 and t - self.step_times[step] < fade
        key = (step, cap)
        if self.src is None and not in_fade and key in self._cache:
            return self._cache[key]
        im = self.base(step, t)
        if in_fade:
            im = Image.blend(self.base(step - 1, t), im, (t - self.step_times[step]) / fade)
        if cap is not None:
            if cap not in self._strips:
                self._strips[cap] = self.r.caption_strip(self.caps[cap][2])
            strip, pos = self._strips[cap]
            im = im.copy()
            im.paste(strip, pos, strip)
        if self.src is None and not in_fade:
            self._cache[key] = im
        return im


def narration_parts(sc: dict) -> list[str]:
    n = sc.get("narration")
    if not n:
        return []
    return [str(x) for x in n] if isinstance(n, list) else [str(n)]


def plan(board: dict, scenes: list[Scene], work: Path, engine: str | None, preview: bool):
    """Synthesize narration and work out scene durations, build timings and captions."""
    lang = board.get("language", "en")
    vcfg = board.get("voice") or {}
    if isinstance(vcfg, str):
        vcfg = {"voice": vcfg}
    lead, tail, part_gap = 0.55, 0.5, 0.22
    r = scenes[0].r
    max_chars = 46 if r.portrait else (84 if r.W > r.H else 60)
    jobs = [(si, pi, txt) for si, sc in enumerate(scenes) for pi, txt in enumerate(narration_parts(sc.sc))]
    durs: dict = {}
    if jobs and not preview:
        def speak(job):
            si, pi, txt = job
            sv = scenes[si].sc.get("voice") or {}
            if isinstance(sv, str):
                sv = {"voice": sv}
            cfg = {**vcfg, **sv}
            path = work / f"s{si:03d}_{pi}.wav"
            info = ak.synthesize(txt, path, engine=engine, lang=lang, voice=cfg.get("voice"),
                                 gender=cfg.get("gender", "female"), rate=cfg.get("rate"),
                                 cache_dir=work / "_tts_cache")
            return (si, pi), (info["duration"], path, info["voice"])
        ak.log(f"[video] synthesizing narration for {len(jobs)} passages ...")
        with ThreadPoolExecutor(max_workers=4) as pool:
            durs = dict(pool.map(speak, jobs))
    for si, sc in enumerate(scenes):
        parts = narration_parts(sc.sc)
        if not parts:
            n = len(sc.layers)
            sc.step_times = [0.0] + [sc.duration * (0.15 + 0.6 * k / max(n - 1, 1)) for k in range(1, n)]
            continue
        t = lead
        starts = []
        for pi, txt in enumerate(parts):
            d = durs[(si, pi)][0] if (si, pi) in durs else max(1.2, len(txt) / 15)   # estimate in preview
            starts.append((t, d))
            if (si, pi) in durs:
                sc.audio.append((t, durs[(si, pi)][1]))
            chunks = caption_chunks(txt, max_chars)
            total = sum(len(c) + 6 for c in chunks) or 1
            ct = t
            for c in chunks:
                cd = d * (len(c) + 6) / total
                sc.caps.append((ct, ct + cd, c))
                ct += cd
            t += d + part_gap
        speech_end = t - part_gap
        sc.duration = max(speech_end + tail, float(sc.sc.get("min_duration", 0)))
        builds = len(sc.layers) - 1
        if builds > 0:
            if len(parts) == builds + 1:      # intro passage, then one passage per bullet
                sc.step_times = [0.0] + [starts[k][0] - 0.1 for k in range(1, builds + 1)]
            elif len(parts) == builds:        # one passage per bullet
                sc.step_times = [0.0] + [max(starts[k][0] - 0.1, 0.35) for k in range(builds)]
            else:                             # one passage: spread the bullets across it
                a, b = lead, speech_end
                sc.step_times = [0.0] + [a + (b - a) * (0.06 + 0.86 * k / builds) for k in range(builds)]
    voice = next((v[2] for v in durs.values()), None)
    return voice


# ----------------------------------------------------------------------------- output

def contact_sheet(scenes: list[Scene], out: Path) -> None:
    r = scenes[0].r
    cols = 2 if r.W >= r.H else 4
    tw = 760 if r.W >= r.H else 380
    th = round(tw * r.H / r.W)
    rows = -(-len(scenes) // cols)
    pad = 16
    sheet = Image.new("RGB", (cols * (tw + pad) + pad, rows * (th + pad) + pad), (40, 40, 44))
    for i, sc in enumerate(scenes):
        # show the final build step, with the first caption so overlap problems are visible
        t = max(sc.step_times[-1] + 0.4, sc.caps[0][0] + 0.01 if sc.caps else 0)
        if sc.caps:
            saved = sc.caps
            sc.caps = [(0, 1e9, max((c[2] for c in saved), key=len))]
            im = sc.frame(t)
            sc.caps = saved
            sc._cache.clear()
            sc._strips.clear()
        else:
            im = sc.frame(t)
        thumb = im.resize((tw, th), Image.LANCZOS)
        ImageDraw.Draw(thumb).text((10, 8), str(i + 1), fill=(255, 255, 255), stroke_width=3, stroke_fill=(0, 0, 0),
                                   font=r.ts.font(30, 700))
        sheet.paste(thumb, (pad + (i % cols) * (tw + pad), pad + (i // cols) * (th + pad)))
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("storyboard", type=Path)
    ap.add_argument("-o", "--out", type=Path, default=Path("video.mp4"))
    ap.add_argument("--preview", type=Path, help="only write a contact-sheet PNG of all slides (no audio, fast)")
    ap.add_argument("--draft", action="store_true", help="half resolution, 15 fps: quick full run-through")
    ap.add_argument("--engine", default=None, help="auto | " + " | ".join(ak.ENGINES))
    ap.add_argument("--music", default=None, help='"auto", "none", or an audio file (overrides the storyboard)')
    ap.add_argument("--fps", type=int, default=None)
    ap.add_argument("--workdir", type=Path, default=None)
    a = ap.parse_args()

    ak.need_ffmpeg()
    try:
        board = json.loads(a.storyboard.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise SystemExit(f"{a.storyboard} is not valid JSON: {e}")
    if not board.get("scenes"):
        raise SystemExit('storyboard needs a non-empty "scenes" list')
    fmt = board.get("format", "landscape")
    if fmt not in FORMATS:
        raise SystemExit(f"unknown format '{fmt}'. Use landscape, portrait or square.")
    W, H = FORMATS[fmt]
    fps = a.fps or int(board.get("fps", 30))
    if a.draft:
        W, H, fps = W // 2, H // 2, 15

    renderer = Renderer(board, W, H, a.storyboard.resolve().parent)
    scenes = [Scene(renderer, sc, i) for i, sc in enumerate(board["scenes"])]

    if a.preview:
        plan(board, scenes, Path("."), None, preview=True)
        contact_sheet(scenes, a.preview)
        est = sum(s.duration for s in scenes)
        (bw, bh), _ = renderer.image_box()
        print(json.dumps({"preview": str(a.preview.resolve()), "scenes": len(scenes),
                          "estimated_duration": ak.fmt_time(est), "canvas": [W, H],
                          "contain_image_box": [bw, bh]}, indent=1))
        return

    out = a.out.expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    work = (a.workdir or out.parent / f".{out.stem}_work").resolve()
    work.mkdir(parents=True, exist_ok=True)
    has_narration = any(narration_parts(s.sc) for s in scenes)
    engine = ak.pick_engine(board.get("language", "en"), a.engine or board.get("engine", "auto"), work) \
        if has_narration else None
    voice = plan(board, scenes, work, engine, preview=False)
    scenes[-1].duration += 0.6   # room for the closing fade

    # audio: narration on a timeline, optional music underneath
    starts, t = [], 0.0
    for sc in scenes:
        starts.append(t)
        t += sc.duration
    total = t
    voice_wav = work / "voice.wav"
    ak.build_track([(starts[i] + off, p) for i, sc in enumerate(scenes) for off, p in sc.audio], total, voice_wav)
    music_spec = a.music if a.music is not None else board.get("music")
    # a path in the storyboard is relative to the storyboard; one typed as --music to here
    music = ak.resolve_music(music_spec, work, seed=len(board.get("title", "")),
                             base_dir=None if a.music is not None else a.storyboard.resolve().parent)
    audio = work / "audio.wav"
    if has_narration or music:
        ak.mix_and_master(voice_wav, audio, music=music, bed=bool(music),
                          bed_volume=float(board.get("music_volume", 0.07 if has_narration else 0.35)),
                          extra_out_args=["-c:a", "pcm_s16le"])
    else:
        shutil.copyfile(voice_wav, audio)

    # video: draw every frame with Pillow and pipe it to ffmpeg
    xfade = 0.45
    nframes = round(total * fps)
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(fps),
           "-i", "-", "-i", str(audio), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
           "-metadata", f"title={board.get('title', out.stem)}", "-t", f"{total:.3f}", str(out)]
    ak.log(f"[video] rendering {nframes} frames at {W}x{H} ({ak.fmt_time(total)}) ...")
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    black = Image.new("RGB", (W, H), (0, 0, 0))
    prev_last = black
    si = 0
    last_obj, last_bytes = None, b""
    poster_done = False
    try:
        for n in range(nframes):
            tg = n / fps
            while si + 1 < len(scenes) and tg >= starts[si + 1]:
                prev_last = scenes[si].frame(scenes[si].duration - 1e-3)
                scenes[si]._cache.clear()
                si += 1
            t_in = tg - starts[si]
            im = scenes[si].frame(t_in)
            if t_in < xfade:
                im = Image.blend(prev_last, im, t_in / xfade)
            if total - tg < 0.5:
                im = Image.blend(black, im, max(total - tg, 0) / 0.5)
            if im is not last_obj:           # held frames reuse the same bytes
                last_obj, last_bytes = im, im.tobytes()
            proc.stdin.write(last_bytes)
            if not poster_done and tg >= min(1.0, total / 2):
                scenes[0].base(len(scenes[0].layers) - 1, t_in).save(out.with_suffix(".poster.png"))
                poster_done = True
        proc.stdin.close()
    except BrokenPipeError:
        pass
    err = proc.stderr.read().decode(errors="replace")
    if proc.wait() != 0:
        raise SystemExit(f"ffmpeg failed while encoding:\n{err[-1500:]}")

    # sidecar subtitles + summary
    srt, k = [], 1
    for i, sc in enumerate(scenes):
        for a0, b0, txt in sc.caps:
            srt += [str(k), f"{ak.fmt_time(starts[i] + a0, True)} --> {ak.fmt_time(starts[i] + b0, True)}", txt, ""]
            k += 1
    if srt:
        out.with_suffix(".srt").write_text("\n".join(srt), encoding="utf-8")
    summary = {"output": str(out), "duration": ak.fmt_time(total), "duration_seconds": round(total, 1),
               "size": f"{W}x{H}", "fps": fps, "scenes": len(scenes), "engine": engine, "voice": voice,
               "captions_burned_in": renderer.captions and bool(srt),
               "subtitles": str(out.with_suffix(".srt")) if srt else None,
               "poster": str(out.with_suffix(".poster.png")),
               "scene_starts": [round(s, 1) for s in starts]}
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    if engine in ("gtts", "espeak"):
        ak.log(f"[video] NOTE: the fallback voice engine '{engine}' was used; quality is basic. Tell the user.")


if __name__ == "__main__":
    main()
