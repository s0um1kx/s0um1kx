#!/usr/bin/env python3
"""Build Spotify-synced spinning-vinyl EP sleeve SVGs for s0um1kx.

Reads tracks from the public Spotify playlist embed JSON (no API keys needed),
rotates tracks every 6 hours, dresses Lucky Star in a matching mood cover
(starry / sunset / rainy / neon), adds subtle mood-specific CSS animations
clipped inside the cover, and shows live animated equalizer bars.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import html
import json
import pathlib
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass

ROOT = pathlib.Path(__file__).resolve().parent
OUT_LIGHT = ROOT / "sleeve-light.svg"
OUT_DARK = ROOT / "sleeve-dark.svg"

USERNAME = "s0um1kx"
PLAYLIST_ID = "6seZ9zq4AxOSrE0v6riz3T"
ROTATE_HOURS = 6
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))

# Fixed annual festivals as (month, day) pairs (IST).
ANNUAL_FESTIVALS: dict[str, tuple[tuple[int, int], ...]] = {
    "new_year": ((1, 1), (1, 2)),
    "christmas": ((12, 24), (12, 25), (12, 26)),
}

# Variable lunar/panjika festival dates (verified for 2027, West Bengal IST).
# Add future years here as needed.
DATED_FESTIVALS: dict[str, tuple[str, ...]] = {
    "saraswati_puja": ("2027-02-11",),
    "dol_jatra": ("2027-03-21", "2027-03-22"),
    "poila_boishakh": ("2027-04-15",),
    "durga_puja": (
        "2027-10-05",
        "2027-10-06",
        "2027-10-07",
        "2027-10-08",
        "2027-10-09",
        "2027-10-10",
    ),
    "kali_puja": ("2027-10-28", "2027-10-29"),
}

FESTIVAL_NAMES = (
    "new_year",
    "saraswati_puja",
    "dol_jatra",
    "poila_boishakh",
    "durga_puja",
    "kali_puja",
    "christmas",
)

# Exact tracks from Spotify playlist #1 used as offline fallback.
FALLBACK_TRACKS: list[tuple[str, str]] = [
    ("PUSH 2 START", "Tyla"),
    ("Under The Influence", "Chris Brown"),
    ("People", "Libianca"),
    ("Suffer", "Bex"),
    ("XOXO", "Bex"),
    ("Passionfruit", "Drake"),
    ("Counting Stars", "OneRepublic"),
    ("Sure Thing", "Miguel"),
    ("Escapism.", "RAYE, 070 Shake"),
    ("Unforgettable", "French Montana, Swae Lee"),
]

MOOD_KEYWORDS: dict[str, tuple[str, ...]] = {
    "starry": ("counting stars", "star", "sky", "moon", "clouds", "heaven"),
    "rainy": ("people", "under the influence", "rain", "cry", "lonely", "hurt", "sad", "sleep", "blue"),
    "neon": ("escapism", "suffer", "xoxo", "party", "club", "midnight", "dark", "neon", "rush"),
    "sunset": ("passionfruit", "sure thing", "unforgettable", "push 2 start", "summer", "sun", "beach", "gold", "love"),
}

MOOD_COVERS: dict[str, dict[str, pathlib.Path]] = {
    "starry": {"light": ROOT / "cover-light.jpg", "dark": ROOT / "cover-dark.jpg"},
    "sunset": {"light": ROOT / "cover-sunset.jpg", "dark": ROOT / "cover-sunset.jpg"},
    "rainy": {"light": ROOT / "cover-rainy.jpg", "dark": ROOT / "cover-rainy.jpg"},
    "neon": {"light": ROOT / "cover-neon.jpg", "dark": ROOT / "cover-neon.jpg"},
}

FESTIVAL_COVERS: dict[str, dict[str, pathlib.Path]] = {
    "new_year": {
        "light": ROOT / "cover-newyear-light.jpg",
        "dark": ROOT / "cover-newyear-dark.jpg",
    },
    "saraswati_puja": {
        "light": ROOT / "cover-saraswati.jpg",
        "dark": ROOT / "cover-saraswati.jpg",
    },
    "dol_jatra": {
        "light": ROOT / "cover-dol.jpg",
        "dark": ROOT / "cover-dol.jpg",
    },
    "poila_boishakh": {
        "light": ROOT / "cover-boishakh.jpg",
        "dark": ROOT / "cover-boishakh.jpg",
    },
    "durga_puja": {
        "light": ROOT / "cover-durga.jpg",
        "dark": ROOT / "cover-durga.jpg",
    },
    "kali_puja": {
        "light": ROOT / "cover-kali.jpg",
        "dark": ROOT / "cover-kali.jpg",
    },
}

FESTIVAL_LABELS: dict[str, dict[str, str]] = {
    "new_year": {"bg": "#D9A93B", "ring": "#FFF1BD", "dot": "#FF80A6", "pulse": "#D9A93B"},
    "saraswati_puja": {"bg": "#E3A82B", "ring": "#FFF2B2", "dot": "#FFFFFF", "pulse": "#E3A82B"},
    "dol_jatra": {"bg": "#E86CA0", "ring": "#FFE0EF", "dot": "#FFE066", "pulse": "#E86CA0"},
    "poila_boishakh": {"bg": "#C9413B", "ring": "#FFE2C8", "dot": "#FFE066", "pulse": "#C9413B"},
    "durga_puja": {"bg": "#D13C4B", "ring": "#FFF2E6", "dot": "#FFE38C", "pulse": "#D13C4B"},
    "kali_puja": {"bg": "#E0912D", "ring": "#FFE5A8", "dot": "#FFF5C4", "pulse": "#E0912D"},
    "christmas": {"bg": "#C94452", "ring": "#FFE3E6", "dot": "#FFF2B8", "pulse": "#C94452"},
}

MOOD_LABELS: dict[str, dict[str, str]] = {
    "starry": {"bg": "#1D5EFF", "ring": "#9BCBFF", "dot": "#FF6B8B", "pulse": "#FF6B8B"},
    "sunset": {"bg": "#F28C5A", "ring": "#FFE0C4", "dot": "#FFE066", "pulse": "#F28C5A"},
    "rainy": {"bg": "#5A74A8", "ring": "#C5D5F2", "dot": "#A5E1FF", "pulse": "#7BA3E8"},
    "neon": {"bg": "#E04A9B", "ring": "#A6F4FF", "dot": "#6EE7FF", "pulse": "#F062AB"},
}

THEMES = {
    "light": {
        "sleeve_bg": "#FFFFFF",
        "sleeve_border": "#DCE6F5",
        "shadow": "#102347",
        "shadow_op": "0.14",
        "meta_text": "#5D7396",
        "meta_strong": "#172B52",
        "disc_base": "#171D2B",
        "disc_ring": "#263044",
        "disc_glint": "#FFFFFF",
        "hole_bg": "#FFFFFF",
    },
    "dark": {
        "sleeve_bg": "#111B33",
        "sleeve_border": "#24355C",
        "shadow": "#000000",
        "shadow_op": "0.50",
        "meta_text": "#859BC2",
        "meta_strong": "#E6EEFF",
        "disc_base": "#0A0E18",
        "disc_ring": "#1E273D",
        "disc_glint": "#A5C9FF",
        "hole_bg": "#0D1117",
    },
}

FONT_MONO = (
    "ui-monospace, 'SFMono-Regular', 'Cascadia Code', 'JetBrains Mono', "
    "Menlo, Consolas, monospace"
)


@dataclass(frozen=True)
class Selection:
    title: str
    artist: str
    index: int  # 1-based
    total: int
    mood: str
    source: str
    festival: str | None = None
    year: int = 2027


def _detect_festival(today: dt.date) -> str | None:
    iso = today.isoformat()
    for name, dates in DATED_FESTIVALS.items():
        if iso in dates:
            return name
    md = (today.month, today.day)
    for name, days in ANNUAL_FESTIVALS.items():
        if md in days:
            return name
    return None


def _fetch_playlist_tracks(playlist_id: str) -> list[tuple[str, str]]:
    url = f"https://open.spotify.com/embed/playlist/{playlist_id}"
    req = urllib.request.Request(url, headers={"User-Agent": f"{USERNAME}-sleeve/1.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        page = resp.read().decode("utf-8", errors="ignore")
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', page, re.S)
    if not m:
        raise ValueError("Spotify embed JSON not found.")
    data = json.loads(m.group(1))
    items = data["props"]["pageProps"]["state"]["data"]["entity"].get("trackList", [])
    tracks = [
        (str(it.get("title", "")).strip(), str(it.get("subtitle", "")).replace("\xa0", " ").strip())
        for it in items
        if it.get("title")
    ]
    if not tracks:
        raise ValueError("Playlist returned zero tracks.")
    return tracks


def _classify_mood(title: str, artist: str) -> str:
    hay = f"{title} {artist}".lower()
    for mood, words in MOOD_KEYWORDS.items():
        if any(re.search(rf"\b{re.escape(w)}\b", hay) for w in words):
            return mood
    return "starry"


def _select_track(
    *,
    offline: bool,
    track_override: int | None,
    mood_override: str | None,
    festival_override: str | None = None,
    date_override: str | None = None,
) -> Selection:
    source = "offline"
    tracks = FALLBACK_TRACKS
    if not offline:
        try:
            tracks = _fetch_playlist_tracks(PLAYLIST_ID)
            source = "spotify-embed"
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError, json.JSONDecodeError):
            source = "fallback"

    total = len(tracks)
    if track_override is not None:
        idx0 = (track_override - 1) % total
    else:
        slot = int(time.time()) // (ROTATE_HOURS * 3600)
        idx0 = slot % total

    today = (
        dt.date.fromisoformat(date_override)
        if date_override
        else dt.datetime.now(IST).date()
    )
    if festival_override == "none":
        festival = None
    elif festival_override:
        festival = festival_override
    else:
        festival = _detect_festival(today)

    title, artist = tracks[idx0]
    mood = mood_override or _classify_mood(title, artist)
    return Selection(
        title=title,
        artist=artist,
        index=idx0 + 1,
        total=total,
        mood=mood,
        source=source,
        festival=festival,
        year=today.year,
    )


def _truncate(text: str, limit: int = 20) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _grooves(cx: float, cy: float, color: str) -> str:
    radii = [99, 91, 83, 75, 67, 59, 51, 43]
    return "\n      ".join(
        f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{color}" stroke-width="0.9" opacity="0.72"/>'
        for r in radii
    )


def _star4(cx: float, cy: float, r: float, fill: str, cls: str) -> str:
    k = r * 0.16
    return (
        f'<path class="{cls}" fill="{fill}" '
        f'd="M {cx:.1f} {cy - r:.1f} Q {cx + k:.1f} {cy - k:.1f} {cx + r:.1f} {cy:.1f} '
        f'Q {cx + k:.1f} {cy + k:.1f} {cx:.1f} {cy + r:.1f} '
        f'Q {cx - k:.1f} {cy + k:.1f} {cx - r:.1f} {cy:.1f} '
        f'Q {cx - k:.1f} {cy - k:.1f} {cx:.1f} {cy - r:.1f} Z"/>'
    )


def _mood_fx(mood: str, theme_name: str) -> tuple[str, str, str]:
    """Return (extra_defs, extra_css, overlay_markup) clipped inside the 198x198 cover."""
    if mood == "starry":
        col = "#FFE8A3" if theme_name == "dark" else "#F5B82E"
        col_soft = "#FFFFFF" if theme_name == "dark" else "#3B82F6"
        defs = (
            f'<linearGradient id="comet-{theme_name}" x1="0" y1="0" x2="1" y2="0">'
            f'<stop offset="0%" stop-color="{col}" stop-opacity="0"/>'
            f'<stop offset="100%" stop-color="#FFFFFF" stop-opacity="0.95"/>'
            f"</linearGradient>"
        )
        css = """
      .tw1 { transform-box: fill-box; transform-origin: center; animation: tw 2.8s ease-in-out infinite; }
      .tw2 { transform-box: fill-box; transform-origin: center; animation: tw 3.4s ease-in-out 0.9s infinite; }
      .tw3 { transform-box: fill-box; transform-origin: center; animation: tw 2.5s ease-in-out 1.6s infinite; }
      .tw4 { transform-box: fill-box; transform-origin: center; animation: tw 3.9s ease-in-out 0.4s infinite; }
      @keyframes tw {
        0%, 100% { opacity: 0.2; transform: scale(0.55); }
        50% { opacity: 0.95; transform: scale(1.18); }
      }
      .comet { animation: cometGlide 8.5s ease-in-out infinite; }
      @keyframes cometGlide {
        0%, 58% { opacity: 0; transform: translate(-28px, -12px) rotate(18deg); }
        64% { opacity: 0.95; }
        76% { opacity: 0; transform: translate(192px, 56px) rotate(18deg); }
        100% { opacity: 0; transform: translate(192px, 56px) rotate(18deg); }
      }
      @media (prefers-reduced-motion: reduce) {
        .tw1, .tw2, .tw3, .tw4, .comet { animation: none !important; }
        .comet { opacity: 0 !important; }
      }"""
        markup = "\n    ".join([
            _star4(48, 52, 5.2, col, "tw1"),
            _star4(194, 48, 4.4, col_soft, "tw2"),
            _star4(66, 108, 3.8, col_soft, "tw3"),
            _star4(188, 126, 4.8, col, "tw4"),
            _star4(44, 174, 3.5, col, "tw2"),
            _star4(154, 44, 3.2, col_soft, "tw3"),
            f'<g class="comet" transform="translate(24,36)"><rect x="0" y="0" width="38" height="2" rx="1" fill="url(#comet-{theme_name})"/><circle cx="38" cy="1" r="2" fill="#FFFFFF"/></g>',
        ])
        return defs, css, markup

    if mood == "sunset":
        defs = (
            f'<linearGradient id="sunwash-{theme_name}" x1="0" y1="0" x2="1" y2="1">'
            '<stop offset="32%" stop-color="#FFF2C6" stop-opacity="0"/>'
            '<stop offset="48%" stop-color="#FFE4A3" stop-opacity="0.28"/>'
            '<stop offset="56%" stop-color="#FFFFFF" stop-opacity="0.14"/>'
            '<stop offset="68%" stop-color="#FFF2C6" stop-opacity="0"/>'
            "</linearGradient>"
        )
        css = """
      .sun-sweep { animation: sunSweep 8s ease-in-out infinite; }
      @keyframes sunSweep {
        0%, 100% { transform: translate(-80px, -40px); opacity: 0.45; }
        50% { transform: translate(80px, 40px); opacity: 0.9; }
      }
      .m1 { animation: mote 5.8s ease-in-out infinite; }
      .m2 { animation: mote 7.0s ease-in-out 1.4s infinite; }
      .m3 { animation: mote 6.2s ease-in-out 2.6s infinite; }
      .m4 { animation: mote 6.8s ease-in-out 0.7s infinite; }
      .m5 { animation: mote 5.5s ease-in-out 3.3s infinite; }
      @keyframes mote {
        0% { transform: translateY(10px); opacity: 0; }
        30% { opacity: 0.85; }
        75% { opacity: 0.55; }
        100% { transform: translateY(-34px); opacity: 0; }
      }
      .sh-spark { transform-box: fill-box; transform-origin: center; animation: shSp 3.4s ease-in-out infinite; }
      @keyframes shSp {
        0%, 100% { opacity: 0.2; transform: scale(0.6); }
        50% { opacity: 0.95; transform: scale(1.15); }
      }
      @media (prefers-reduced-motion: reduce) {
        .sun-sweep, .m1, .m2, .m3, .m4, .m5, .sh-spark { animation: none !important; }
      }"""
        markup = "\n    ".join([
            f'<rect class="sun-sweep" x="-180" y="-180" width="600" height="600" fill="url(#sunwash-{theme_name})"/>',
            '<circle class="m1" cx="54" cy="148" r="2.2" fill="#FFF7D6"/>',
            '<circle class="m2" cx="84" cy="76" r="1.7" fill="#FFE6A8"/>',
            '<circle class="m3" cx="176" cy="92" r="2.4" fill="#FFF7D6"/>',
            '<circle class="m4" cx="196" cy="154" r="1.8" fill="#FFDFA3"/>',
            '<circle class="m5" cx="132" cy="64" r="1.6" fill="#FFFFFF"/>',
            _star4(58, 66, 4.5, "#FFF9E0", "sh-spark"),
            _star4(184, 58, 3.8, "#FFE6A8", "sh-spark"),
        ])
        return defs, css, markup

    if mood == "rainy":
        defs = ""
        css = """
      .rain-a { animation: rainFall 1.9s linear infinite; }
      .rain-b { animation: rainFall 2.3s linear 0.6s infinite; }
      .rain-c { animation: rainFall 1.7s linear 1.1s infinite; }
      .rain-d { animation: rainFall 2.5s linear 0.3s infinite; }
      @keyframes rainFall {
        0% { transform: translate(12px, -30px); opacity: 0; }
        15% { opacity: 0.62; }
        85% { opacity: 0.45; }
        100% { transform: translate(-24px, 232px); opacity: 0; }
      }
      .rip1 { transform-box: fill-box; transform-origin: center; animation: rip 3.6s ease-out infinite; }
      .rip2 { transform-box: fill-box; transform-origin: center; animation: rip 4.2s ease-out 1.8s infinite; }
      @keyframes rip {
        0% { transform: scale(0.4); opacity: 0.55; }
        100% { transform: scale(2.1); opacity: 0; }
      }
      @media (prefers-reduced-motion: reduce) {
        .rain-a, .rain-b, .rain-c, .rain-d, .rip1, .rip2 { animation: none !important; }
      }"""
        drops = [
            (46, 0, 18, "rain-a"),
            (84, -22, 16, "rain-b"),
            (118, -10, 14, "rain-c"),
            (156, -28, 20, "rain-d"),
            (194, -8, 17, "rain-a"),
            (64, -46, 15, "rain-d"),
            (138, -54, 16, "rain-b"),
            (212, -38, 19, "rain-c"),
        ]
        lines = [
            f'<line class="{cls}" x1="{x}" y1="{y}" x2="{x - 4}" y2="{y + h}" stroke="#DCEBFF" stroke-width="1.2" stroke-linecap="round"/>'
            for x, y, h, cls in drops
        ]
        lines.extend([
            '<ellipse class="rip1" cx="72" cy="196" rx="9" ry="3" fill="none" stroke="#DCEBFF" stroke-width="0.9"/>',
            '<ellipse class="rip2" cx="172" cy="192" rx="8" ry="2.6" fill="none" stroke="#DCEBFF" stroke-width="0.9"/>',
        ])
        return defs, css, "\n    ".join(lines)

    # neon (3am alt-pop)
    defs = (
        f'<linearGradient id="holo-{theme_name}" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="34%" stop-color="#6EE7FF" stop-opacity="0"/>'
        '<stop offset="46%" stop-color="#6EE7FF" stop-opacity="0.20"/>'
        '<stop offset="54%" stop-color="#FF6BC9" stop-opacity="0.22"/>'
        '<stop offset="66%" stop-color="#A855F7" stop-opacity="0"/>'
        "</linearGradient>"
        f'<filter id="bokeh-{theme_name}" x="-60%" y="-60%" width="220%" height="220%">'
        '<feGaussianBlur stdDeviation="2.6"/></filter>'
    )
    css = """
      .holo-sweep { animation: holoSweep 7.2s ease-in-out infinite; }
      @keyframes holoSweep {
        0%, 100% { transform: translate(-90px, -50px); opacity: 0.35; }
        50% { transform: translate(90px, 50px); opacity: 0.95; }
      }
      .orb1 { transform-box: fill-box; transform-origin: center; animation: orbFloat 4.8s ease-in-out infinite; }
      .orb2 { transform-box: fill-box; transform-origin: center; animation: orbFloat 5.6s ease-in-out 1.2s infinite; }
      .orb3 { transform-box: fill-box; transform-origin: center; animation: orbFloat 4.2s ease-in-out 2.1s infinite; }
      @keyframes orbFloat {
        0%, 100% { transform: translateY(0px) scale(0.85); opacity: 0.22; }
        50% { transform: translateY(-10px) scale(1.22); opacity: 0.52; }
      }
      .nk1 { transform-box: fill-box; transform-origin: center; animation: nkBlink 1.9s ease-in-out infinite; }
      .nk2 { transform-box: fill-box; transform-origin: center; animation: nkBlink 2.3s ease-in-out 0.8s infinite; }
      @keyframes nkBlink {
        0%, 100% { opacity: 0.15; transform: scale(0.6); }
        50% { opacity: 1; transform: scale(1.25); }
      }
      @media (prefers-reduced-motion: reduce) {
        .holo-sweep, .orb1, .orb2, .orb3, .nk1, .nk2 { animation: none !important; }
      }"""
    markup = "\n    ".join([
        f'<rect class="holo-sweep" x="-180" y="-180" width="600" height="600" fill="url(#holo-{theme_name})"/>',
        f'<circle class="orb1" cx="52" cy="70" r="10" fill="#FF6BC9" filter="url(#bokeh-{theme_name})"/>',
        f'<circle class="orb2" cx="194" cy="64" r="8" fill="#6EE7FF" filter="url(#bokeh-{theme_name})"/>',
        f'<circle class="orb3" cx="188" cy="176" r="9" fill="#A855F7" filter="url(#bokeh-{theme_name})"/>',
        _star4(54, 152, 4.5, "#6EE7FF", "nk1"),
        _star4(192, 118, 4.2, "#FF8AD6", "nk2"),
        _star4(78, 48, 3.6, "#FFFFFF", "nk1"),
    ])
    return defs, css, markup


def _festival_fx(festival: str | None, year: int, theme_name: str) -> tuple[str, str]:
    """Return (extra_css, overlay_markup) clipped inside the 198x198 cover."""
    if not festival:
        return "", ""

    is_dark = theme_name == "dark"
    if festival == "new_year":
        # Subtle animated twinkle right around the painted sparkler tip.
        sx, sy = (61.6, 73.5) if is_dark else (174.5, 83.4)
        gold = "#FFF0A6" if is_dark else "#F4B41A"
        cream = "#FFFFFF" if is_dark else "#FF8FAB"
        css = """
      .spk1 { transform-box: fill-box; transform-origin: center; animation: spk 1.5s ease-in-out infinite; }
      .spk2 { transform-box: fill-box; transform-origin: center; animation: spk 1.9s ease-in-out 0.55s infinite; }
      .spk3 { transform-box: fill-box; transform-origin: center; animation: spk 1.3s ease-in-out 0.9s infinite; }
      @keyframes spk {
        0%, 100% { opacity: 0.25; transform: scale(0.55); }
        50% { opacity: 1; transform: scale(1.22); }
      }
      @media (prefers-reduced-motion: reduce) {
        .spk1, .spk2, .spk3 { animation: none !important; opacity: 0.8 !important; }
      }"""
        markup = "\n    ".join([
            _star4(sx, sy, 4.6, cream, "spk1"),
            _star4(sx - 9, sy - 7, 2.8, gold, "spk2"),
            _star4(sx + 10, sy - 5, 2.6, gold, "spk3"),
            f'<circle class="spk2" cx="{sx + 5:.1f}" cy="{sy + 8:.1f}" r="1.3" fill="{gold}"/>',
        ])
        return css, markup

    if festival == "saraswati_puja":
        css = """
      .fm1 { animation: fmDrift 5.4s ease-in-out infinite; }
      .fm2 { animation: fmDrift 6.2s ease-in-out 1.6s infinite; }
      @keyframes fmDrift {
        0% { transform: translateY(6px); opacity: 0; }
        35% { opacity: 0.78; }
        80% { opacity: 0.45; }
        100% { transform: translateY(-20px); opacity: 0; }
      }
      @media (prefers-reduced-motion: reduce) { .fm1, .fm2 { animation: none !important; opacity: 0.7 !important; } }"""
        markup = "\n    ".join([
            _star4(58, 72, 3.6, "#F5B82E", "fm1"),
            _star4(188, 82, 3.2, "#F5B82E", "fm2"),
            '<circle class="fm2" cx="46" cy="148" r="1.8" fill="#F2A93B"/>',
            '<circle class="fm1" cx="196" cy="158" r="1.7" fill="#F5B82E"/>',
        ])
        return css, markup

    if festival == "dol_jatra":
        css = """
      .fm1 { animation: fmDrift 5.6s ease-in-out infinite; }
      .fm2 { animation: fmDrift 6.4s ease-in-out 1.3s infinite; }
      @keyframes fmDrift {
        0% { transform: translateY(6px); opacity: 0; }
        35% { opacity: 0.72; }
        80% { opacity: 0.42; }
        100% { transform: translateY(-18px); opacity: 0; }
      }
      @media (prefers-reduced-motion: reduce) { .fm1, .fm2 { animation: none !important; opacity: 0.65 !important; } }"""
        markup = "\n    ".join([
            '<circle class="fm1" cx="50" cy="84" r="2.2" fill="#FF87B7"/>',
            '<circle class="fm2" cx="194" cy="78" r="2.0" fill="#FFD166"/>',
            '<circle class="fm2" cx="56" cy="156" r="1.9" fill="#6EC6E6"/>',
            '<circle class="fm1" cx="192" cy="154" r="2.1" fill="#C4A1FF"/>',
        ])
        return css, markup

    if festival == "poila_boishakh":
        css = """
      .fm1 { animation: fmDrift 5.8s ease-in-out infinite; }
      .fm2 { animation: fmDrift 6.6s ease-in-out 1.5s infinite; }
      @keyframes fmDrift {
        0% { transform: translateY(6px); opacity: 0; }
        35% { opacity: 0.78; }
        80% { opacity: 0.45; }
        100% { transform: translateY(-18px); opacity: 0; }
      }
      @media (prefers-reduced-motion: reduce) { .fm1, .fm2 { animation: none !important; opacity: 0.7 !important; } }"""
        markup = "\n    ".join([
            _star4(52, 74, 3.2, "#E8922D", "fm1"),
            _star4(194, 70, 3.0, "#D95D4E", "fm2"),
            '<circle class="fm1" cx="196" cy="164" r="1.7" fill="#E8922D"/>',
        ])
        return css, markup

    if festival == "durga_puja":
        css = """
      .fm1 { animation: fmDrift 6.0s ease-in-out infinite; }
      .fm2 { animation: fmDrift 6.8s ease-in-out 1.8s infinite; }
      @keyframes fmDrift {
        0% { transform: translateY(-6px); opacity: 0; }
        35% { opacity: 0.82; }
        80% { opacity: 0.5; }
        100% { transform: translateY(18px); opacity: 0; }
      }
      @media (prefers-reduced-motion: reduce) { .fm1, .fm2 { animation: none !important; opacity: 0.75 !important; } }"""
        markup = "\n    ".join([
            '<circle class="fm1" cx="56" cy="68" r="1.8" fill="#FFFFFF"/>',
            '<circle class="fm2" cx="188" cy="76" r="1.6" fill="#FFFFFF"/>',
            _star4(48, 128, 2.8, "#F2A84B", "fm2"),
            _star4(198, 120, 2.6, "#FFFFFF", "fm1"),
        ])
        return css, markup

    if festival == "kali_puja":
        css = """
      .diya-f1 { transform-box: fill-box; transform-origin: center; animation: diyaGlow 1.9s ease-in-out infinite; }
      .diya-f2 { transform-box: fill-box; transform-origin: center; animation: diyaGlow 2.3s ease-in-out 0.6s infinite; }
      .diya-f3 { transform-box: fill-box; transform-origin: center; animation: diyaGlow 1.7s ease-in-out 1.1s infinite; }
      .fm1 { animation: fmDrift 5.2s ease-in-out infinite; }
      .fm2 { animation: fmDrift 6.0s ease-in-out 1.5s infinite; }
      @keyframes diyaGlow {
        0%, 100% { opacity: 0.35; transform: scale(0.8); }
        50% { opacity: 0.95; transform: scale(1.22); }
      }
      @keyframes fmDrift {
        0% { transform: translateY(6px); opacity: 0; }
        35% { opacity: 0.88; }
        80% { opacity: 0.45; }
        100% { transform: translateY(-24px); opacity: 0; }
      }
      @media (prefers-reduced-motion: reduce) {
        .diya-f1, .diya-f2, .diya-f3, .fm1, .fm2 { animation: none !important; opacity: 0.75 !important; }
      }"""
        markup = "\n    ".join([
            '<circle class="diya-f1" cx="88.4" cy="179.4" r="3.4" fill="#FFE68A"/>',
            '<circle class="diya-f2" cx="123.0" cy="186.4" r="3.6" fill="#FFE68A"/>',
            '<circle class="diya-f3" cx="157.7" cy="179.4" r="3.4" fill="#FFE68A"/>',
            '<circle class="fm1" cx="56" cy="96" r="1.8" fill="#FFD978"/>',
            '<circle class="fm2" cx="188" cy="88" r="1.6" fill="#FFBE6B"/>',
            _star4(176, 60, 3.0, "#FFE8A3", "fm1"),
        ])
        return css, markup

    # christmas
    snow = "#FFFFFF" if is_dark else "#DCEBFF"
    css = """
      .snow1 { animation: snowFall 4.8s linear infinite; }
      .snow2 { animation: snowFall 6.2s linear 1.7s infinite; }
      @keyframes snowFall {
        0% { transform: translate(0, -14px); opacity: 0; }
        18% { opacity: 0.9; }
        85% { opacity: 0.72; }
        100% { transform: translate(-12px, 206px); opacity: 0; }
      }
      @media (prefers-reduced-motion: reduce) { .snow1, .snow2 { animation: none !important; } }"""
    markup = "\n    ".join([
        f'<circle class="snow1" cx="44" cy="16" r="2.2" fill="{snow}"/>',
        f'<circle class="snow2" cx="84" cy="10" r="1.8" fill="{snow}"/>',
        f'<circle class="snow1" cx="152" cy="14" r="1.9" fill="{snow}"/>',
        f'<circle class="snow2" cx="194" cy="20" r="2.3" fill="{snow}"/>',
        f'<circle class="snow1" cx="206" cy="4" r="1.7" fill="{snow}"/>',
        f'<circle class="snow2" cx="62" cy="26" r="1.6" fill="{snow}"/>',
    ])
    return css, markup


def _eq_bars(x: float, baseline_y: float, color: str) -> str:
    return (
        f'<g fill="{color}">'
        f'<rect class="eq eq1" x="{x:.1f}" y="{baseline_y - 7:.1f}" width="2" height="7" rx="0.8"/>'
        f'<rect class="eq eq2" x="{x + 3.2:.1f}" y="{baseline_y - 7:.1f}" width="2" height="7" rx="0.8"/>'
        f'<rect class="eq eq3" x="{x + 6.4:.1f}" y="{baseline_y - 7:.1f}" width="2" height="7" rx="0.8"/>'
        f"</g>"
    )


def render_svg(theme_name: str, sel: Selection) -> str:
    t = THEMES[theme_name]
    has_fest_cover = bool(sel.festival and sel.festival in FESTIVAL_COVERS)
    lbl = FESTIVAL_LABELS[sel.festival] if sel.festival in FESTIVAL_LABELS else MOOD_LABELS[sel.mood]
    if has_fest_cover and sel.festival:
        cover_path = FESTIVAL_COVERS[sel.festival][theme_name]
    elif sel.festival == "christmas":
        # Keep snowy blue sky on Christmas until a dedicated painted cover is added.
        cover_path = MOOD_COVERS["starry"][theme_name]
    else:
        cover_path = MOOD_COVERS[sel.mood][theme_name]
    img_b64 = base64.b64encode(cover_path.read_bytes()).decode("ascii")
    # Skip mood FX when a festival brings its own cover or Christmas snow runs.
    skip_mood_fx = has_fest_cover or sel.festival == "christmas"
    fx_defs, fx_css, fx_markup = ("", "", "") if skip_mood_fx else _mood_fx(sel.mood, theme_name)
    fest_css, fest_markup = _festival_fx(sel.festival, sel.year, theme_name)

    short_title = html.escape(_truncate(sel.title, 19))
    counter = f"{sel.index:02d}/{sel.total:02d}"
    fest_note = f", festival {sel.festival}" if sel.festival else ""
    aria = html.escape(
        f"s0um1kx Lucky Star EP sleeve ({sel.mood}{fest_note}): {sel.title} by {sel.artist}, track {counter}"
    )

    # Sleeve spans x=12..234, y=12..244 (222x232). Disc sits at cx=198, r=103 so it peeks
    # subtly 67px past the right edge (x=234..301), leaving 15px gutter before GitHub's float padding.
    disc_cx, disc_cy = 198, 128

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 316 260" width="316" height="260" role="img" aria-label="{aria}">
  <defs>
    <filter id="sleeve-shadow-{theme_name}" x="-18%" y="-14%" width="140%" height="140%">
      <feDropShadow dx="0" dy="6" stdDeviation="7" flood-color="{t["shadow"]}" flood-opacity="{t["shadow_op"]}"/>
    </filter>
    <filter id="disc-shadow-{theme_name}" x="-20%" y="-20%" width="140%" height="140%">
      <feDropShadow dx="2" dy="5" stdDeviation="6" flood-color="{t["shadow"]}" flood-opacity="{t["shadow_op"]}"/>
    </filter>
    <clipPath id="art-clip-{theme_name}">
      <rect x="24" y="24" width="198" height="198" rx="3.5"/>
    </clipPath>
    <radialGradient id="vinyl-grad-{theme_name}" cx="45%" cy="42%" r="60%">
      <stop offset="0%" stop-color="#273147"/>
      <stop offset="52%" stop-color="{t["disc_base"]}"/>
      <stop offset="100%" stop-color="#050811"/>
    </radialGradient>
    <linearGradient id="sheen-{theme_name}" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="{t["disc_glint"]}" stop-opacity="0"/>
      <stop offset="44%" stop-color="{t["disc_glint"]}" stop-opacity="0.16"/>
      <stop offset="50%" stop-color="{t["disc_glint"]}" stop-opacity="0.03"/>
      <stop offset="56%" stop-color="{t["disc_glint"]}" stop-opacity="0.13"/>
      <stop offset="100%" stop-color="{t["disc_glint"]}" stop-opacity="0"/>
    </linearGradient>
    {fx_defs}
    <style>
      svg {{ font-family: {FONT_MONO}; }}
      .meta {{
        font-size: 7.5px;
        font-weight: 600;
        letter-spacing: 0.12em;
        fill: {t["meta_text"]};
      }}
      .meta-strong {{
        font-size: 7.4px;
        font-weight: 700;
        letter-spacing: 0.06em;
        fill: {t["meta_strong"]};
      }}
      .disc-spin {{
        transform-box: fill-box;
        transform-origin: center;
        animation: spin 18s linear infinite;
      }}
      @keyframes spin {{
        from {{ transform: rotate(0deg); }}
        to   {{ transform: rotate(360deg); }}
      }}
      .eq {{
        transform-box: fill-box;
        transform-origin: center bottom;
      }}
      .eq1 {{ animation: eqBounce 0.9s ease-in-out infinite; }}
      .eq2 {{ animation: eqBounce 0.72s ease-in-out 0.2s infinite; }}
      .eq3 {{ animation: eqBounce 1.05s ease-in-out 0.35s infinite; }}
      @keyframes eqBounce {{
        0%, 100% {{ transform: scaleY(0.32); }}
        50% {{ transform: scaleY(1.0); }}
      }}
      {fx_css}
      {fest_css}
      @media (prefers-reduced-motion: reduce) {{
        .disc-spin, .eq1, .eq2, .eq3 {{ animation: none !important; }}
        .eq1 {{ transform: scaleY(0.55); }}
        .eq2 {{ transform: scaleY(0.95); }}
        .eq3 {{ transform: scaleY(0.45); }}
      }}
    </style>
  </defs>

  <!-- Subtle spinning vinyl disc tucked deeper under the sleeve -->
  <g filter="url(#disc-shadow-{theme_name})">
    <g class="disc-spin">
      <circle cx="{disc_cx}" cy="{disc_cy}" r="103" fill="url(#vinyl-grad-{theme_name})"/>
      {_grooves(disc_cx, disc_cy, t["disc_ring"])}
      <circle cx="{disc_cx}" cy="{disc_cy}" r="103" fill="url(#sheen-{theme_name})"/>
      <circle cx="{disc_cx}" cy="{disc_cy}" r="36" fill="{lbl["bg"]}"/>
      <circle cx="{disc_cx}" cy="{disc_cy}" r="30.5" fill="none" stroke="{lbl["ring"]}" stroke-width="0.9" opacity="0.72"/>
      <circle cx="{disc_cx + 16}" cy="{disc_cy}" r="3" fill="{lbl["dot"]}"/>
      <circle cx="{disc_cx}" cy="{disc_cy}" r="4.2" fill="{t["hole_bg"]}"/>
    </g>
  </g>

  <!-- Matte paper EP sleeve -->
  <g filter="url(#sleeve-shadow-{theme_name})">
    <rect x="12" y="12" width="222" height="232" rx="5.5" fill="{t["sleeve_bg"]}" stroke="{t["sleeve_border"]}" stroke-width="1"/>
  </g>

  <!-- Mood-matched watercolor Lucky Star cover + live ambient FX -->
  <g clip-path="url(#art-clip-{theme_name})">
    <image href="data:image/jpeg;base64,{img_b64}" x="24" y="24" width="198" height="198" preserveAspectRatio="xMidYMid slice"/>
    {fx_markup}
    {fest_markup}
  </g>
  <rect x="24" y="24" width="198" height="198" rx="3.5" fill="none" stroke="{t["sleeve_border"]}" stroke-width="0.8"/>

  <!-- Bottom track strip with live equalizer bars -->
  {_eq_bars(24.5, 235.5, lbl["pulse"])}
  <text x="36.5" y="235" class="meta-strong">&#9834; {short_title}</text>
  <text x="222" y="235" text-anchor="end" class="meta">{counter}</text>
</svg>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Lucky Star EP sleeve SVGs synced to Spotify.")
    parser.add_argument("--offline", action="store_true", help="Use bundled playlist fallback.")
    parser.add_argument("--track", type=int, default=None, help="Force 1-based track index for previews.")
    parser.add_argument("--mood", choices=sorted(MOOD_COVERS), default=None, help="Force mood cover.")
    parser.add_argument(
        "--festival",
        choices=("none", *FESTIVAL_NAMES),
        default=None,
        help="Force a festival overlay or disable with 'none'.",
    )
    parser.add_argument("--date", default=None, help="Override IST date (YYYY-MM-DD) for festival testing.")
    args = parser.parse_args()

    sel = _select_track(
        offline=args.offline,
        track_override=args.track,
        mood_override=args.mood,
        festival_override=args.festival,
        date_override=args.date,
    )
    light_svg = render_svg("light", sel)
    dark_svg = render_svg("dark", sel)
    ET.fromstring(light_svg)
    ET.fromstring(dark_svg)
    OUT_LIGHT.write_text(light_svg, encoding="utf-8")
    OUT_DARK.write_text(dark_svg, encoding="utf-8")
    print(
        f"Built {OUT_LIGHT.name} ({len(light_svg)} B) and {OUT_DARK.name} ({len(dark_svg)} B) "
        f"[source={sel.source}, track={sel.index:02d}/{sel.total:02d} '{sel.title}' ({sel.artist}), "
        f"mood={sel.mood}, festival={sel.festival or 'none'}]"
    )


if __name__ == "__main__":
    main()
