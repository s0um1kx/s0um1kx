#!/usr/bin/env python3
"""Build Spotify-synced spinning-vinyl EP sleeve SVGs for s0um1kx.

Reads tracks from the public Spotify playlist embed JSON (no API keys needed),
rotates tracks every 6 hours, dresses Lucky Star in a matching mood cover
(starry / sunset / rainy / neon), and color-matches the peeking vinyl label.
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
) -> Selection:
    source = "offline"
    tracks = FALLBACK_TRACKS
    if not offline:
        try:
            tracks = _fetch_playlist_tracks(PLAYLIST_ID)
            source = "spotify-embed"
        except (urllib.error.URLError, ValueError, KeyError, json.JSONDecodeError):
            source = "fallback"

    total = len(tracks)
    if track_override is not None:
        idx0 = (track_override - 1) % total
    else:
        slot = int(time.time()) // (ROTATE_HOURS * 3600)
        idx0 = slot % total

    title, artist = tracks[idx0]
    mood = mood_override or _classify_mood(title, artist)
    return Selection(
        title=title,
        artist=artist,
        index=idx0 + 1,
        total=total,
        mood=mood,
        source=source,
    )


def _truncate(text: str, limit: int = 20) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _grooves(cx: float, cy: float, color: str) -> str:
    radii = [99, 91, 83, 75, 67, 59, 51, 43]
    return "\n      ".join(
        f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{color}" stroke-width="0.9" opacity="0.72"/>'
        for r in radii
    )


def render_svg(theme_name: str, sel: Selection) -> str:
    t = THEMES[theme_name]
    lbl = MOOD_LABELS[sel.mood]
    cover_path = MOOD_COVERS[sel.mood][theme_name]
    img_b64 = base64.b64encode(cover_path.read_bytes()).decode("ascii")

    short_title = html.escape(_truncate(sel.title, 20))
    counter = f"{sel.index:02d}/{sel.total:02d}"
    aria = html.escape(
        f"s0um1kx Lucky Star EP sleeve ({sel.mood}): {sel.title} by {sel.artist}, track {counter}"
    )

    # Sleeve spans x=12..234 (222x238). Disc sits at cx=198, r=104 so it peeks
    # subtly 68px past the right edge (x=234..302), leaving 42px clean gutter.
    disc_cx, disc_cy = 198, 129

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 344 260" width="344" height="260" role="img" aria-label="{aria}">
  <defs>
    <filter id="sleeve-shadow-{theme_name}" x="-18%" y="-14%" width="140%" height="140%">
      <feDropShadow dx="0" dy="6" stdDeviation="7" flood-color="{t["shadow"]}" flood-opacity="{t["shadow_op"]}"/>
    </filter>
    <filter id="disc-shadow-{theme_name}" x="-20%" y="-20%" width="140%" height="140%">
      <feDropShadow dx="2" dy="5" stdDeviation="6" flood-color="{t["shadow"]}" flood-opacity="{t["shadow_op"]}"/>
    </filter>
    <clipPath id="art-clip-{theme_name}">
      <rect x="24" y="29" width="198" height="198" rx="3.5"/>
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
      .live-dot {{
        animation: pulse 2.6s ease-in-out infinite;
      }}
      @keyframes pulse {{
        0%, 100% {{ opacity: 1; }}
        50% {{ opacity: 0.35; }}
      }}
      @media (prefers-reduced-motion: reduce) {{
        .disc-spin, .live-dot {{ animation: none !important; }}
      }}
    </style>
  </defs>

  <!-- Subtle spinning vinyl disc tucked deeper under the sleeve -->
  <g filter="url(#disc-shadow-{theme_name})">
    <g class="disc-spin">
      <circle cx="{disc_cx}" cy="{disc_cy}" r="104" fill="url(#vinyl-grad-{theme_name})"/>
      {_grooves(disc_cx, disc_cy, t["disc_ring"])}
      <circle cx="{disc_cx}" cy="{disc_cy}" r="104" fill="url(#sheen-{theme_name})"/>
      <circle cx="{disc_cx}" cy="{disc_cy}" r="36" fill="{lbl["bg"]}"/>
      <circle cx="{disc_cx}" cy="{disc_cy}" r="30.5" fill="none" stroke="{lbl["ring"]}" stroke-width="0.9" opacity="0.72"/>
      <circle cx="{disc_cx + 16}" cy="{disc_cy}" r="3" fill="{lbl["dot"]}"/>
      <circle cx="{disc_cx}" cy="{disc_cy}" r="4.2" fill="{t["hole_bg"]}"/>
    </g>
  </g>

  <!-- Matte paper EP sleeve -->
  <g filter="url(#sleeve-shadow-{theme_name})">
    <rect x="12" y="10" width="222" height="238" rx="5.5" fill="{t["sleeve_bg"]}" stroke="{t["sleeve_border"]}" stroke-width="1"/>
  </g>

  <!-- Top hairline catalog bar -->
  <text x="24" y="23" class="meta">SIDE A</text>
  <text x="222" y="23" text-anchor="end" class="meta">{USERNAME.upper()}</text>

  <!-- Mood-matched watercolor Lucky Star cover -->
  <g clip-path="url(#art-clip-{theme_name})">
    <image href="data:image/jpeg;base64,{img_b64}" x="24" y="29" width="198" height="198" preserveAspectRatio="xMidYMid slice"/>
  </g>
  <rect x="24" y="29" width="198" height="198" rx="3.5" fill="none" stroke="{t["sleeve_border"]}" stroke-width="0.8"/>

  <!-- Bottom hairline track strip -->
  <circle class="live-dot" cx="27.5" cy="237.5" r="2.5" fill="{lbl["pulse"]}"/>
  <text x="34.5" y="240" class="meta-strong">&#9834; {short_title}</text>
  <text x="222" y="240" text-anchor="end" class="meta">{counter}</text>
</svg>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Lucky Star EP sleeve SVGs synced to Spotify.")
    parser.add_argument("--offline", action="store_true", help="Use bundled playlist fallback.")
    parser.add_argument("--track", type=int, default=None, help="Force 1-based track index for previews.")
    parser.add_argument("--mood", choices=sorted(MOOD_COVERS), default=None, help="Force mood cover.")
    args = parser.parse_args()

    sel = _select_track(offline=args.offline, track_override=args.track, mood_override=args.mood)
    light_svg = render_svg("light", sel)
    dark_svg = render_svg("dark", sel)
    ET.fromstring(light_svg)
    ET.fromstring(dark_svg)
    OUT_LIGHT.write_text(light_svg, encoding="utf-8")
    OUT_DARK.write_text(dark_svg, encoding="utf-8")
    print(
        f"Built {OUT_LIGHT.name} ({len(light_svg)} B) and {OUT_DARK.name} ({len(dark_svg)} B) "
        f"[source={sel.source}, track={sel.index:02d}/{sel.total:02d} '{sel.title}' ({sel.artist}), mood={sel.mood}]"
    )


if __name__ == "__main__":
    main()
