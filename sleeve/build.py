#!/usr/bin/env python3
"""Build minimalist light/dark spinning-vinyl EP sleeve SVGs for s0um1kx.

Uses Python standard library only. Embeds sleeve/cover-light.jpg and
sleeve/cover-dark.jpg directly into transparent-background SVGs so the artwork
always renders reliably on GitHub with no extra network requests.
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import html
import json
import os
import pathlib
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass

ROOT = pathlib.Path(__file__).resolve().parent
COVER_LIGHT = ROOT / "cover-light.jpg"
COVER_DARK = ROOT / "cover-dark.jpg"
OUT_LIGHT = ROOT / "sleeve-light.svg"
OUT_DARK = ROOT / "sleeve-dark.svg"

USERNAME = "s0um1kx"
CATALOG = "EP 01"

THEMES = {
    "light": {
        "sleeve_bg": "#FFFFFF",
        "sleeve_border": "#DCE6F5",
        "shadow": "#102347",
        "shadow_op": "0.14",
        "meta_text": "#5D7396",
        "meta_strong": "#172B52",
        "dot_active": "#FF567A",
        "dot_idle": "#3B82F6",
        "disc_base": "#171D2B",
        "disc_ring": "#252E42",
        "disc_glint": "#FFFFFF",
        "label_bg": "#1D5EFF",
        "label_ring": "#8CC4FF",
        "label_text": "#FFFFFF",
        "label_accent": "#FF6B8B",
        "hole_bg": "#FFFFFF",
    },
    "dark": {
        "sleeve_bg": "#111B33",
        "sleeve_border": "#24355C",
        "shadow": "#000000",
        "shadow_op": "0.48",
        "meta_text": "#859BC2",
        "meta_strong": "#E6EEFF",
        "dot_active": "#FF6B8B",
        "dot_idle": "#6CB4FF",
        "disc_base": "#0A0E18",
        "disc_ring": "#1D263B",
        "disc_glint": "#A5C9FF",
        "label_bg": "#FF5C7F",
        "label_ring": "#FFD0DC",
        "label_text": "#FFFFFF",
        "label_accent": "#7AD4FF",
        "hole_bg": "#0D1117",
    },
}

FONT_MONO = (
    "ui-monospace, 'SFMono-Regular', 'Cascadia Code', 'JetBrains Mono', "
    "Menlo, Consolas, monospace"
)


@dataclass(frozen=True)
class Pulse:
    week_commits: int
    pushed_today: bool
    yymm: str
    source: str


def _http_request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
) -> bytes:
    req_headers = {"User-Agent": f"{USERNAME}-sleeve/1.0"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=body, headers=req_headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read()


def _from_days(days: list[tuple[dt.date, int]], source: str) -> Pulse:
    today = dt.datetime.now(dt.timezone.utc).date()
    by_date = {d: c for d, c in days}
    week_commits = sum(by_date.get(today - dt.timedelta(days=i), 0) for i in range(7))
    pushed_today = by_date.get(today, 0) > 0
    return Pulse(
        week_commits=week_commits,
        pushed_today=pushed_today,
        yymm=today.strftime("%y.%m"),
        source=source,
    )


def _fetch_graphql(username: str, token: str) -> list[tuple[dt.date, int]]:
    query = """
    query($login: String!) {
      user(login: $login) {
        contributionsCollection {
          contributionCalendar {
            weeks {
              contributionDays {
                date
                contributionCount
              }
            }
          }
        }
      }
    }
    """
    payload = json.dumps({"query": query, "variables": {"login": username}}).encode("utf-8")
    raw = _http_request(
        "https://api.github.com/graphql",
        method="POST",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        body=payload,
    )
    data = json.loads(raw.decode("utf-8"))
    weeks = (
        data["data"]["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]
    )
    return [
        (dt.date.fromisoformat(item["date"]), int(item["contributionCount"]))
        for week in weeks
        for item in week["contributionDays"]
    ]


def _fetch_html(username: str) -> list[tuple[dt.date, int]]:
    raw = _http_request(f"https://github.com/users/{username}/contributions")
    text = raw.decode("utf-8", errors="ignore")

    id_to_date = dict(
        re.findall(r'data-date="(\d{4}-\d{2}-\d{2})"[^>]*id="([^"]+)"', text)
    )
    if not id_to_date:
        id_to_date = {
            cid: d
            for cid, d in re.findall(
                r'id="([^"]+)"[^>]*data-date="(\d{4}-\d{2}-\d{2})"', text
            )
        }
    else:
        id_to_date = {cid: d for d, cid in id_to_date.items()}

    counts: dict[dt.date, int] = {}
    for cid, tip in re.findall(r'<tool-tip[^>]*for="([^"]+)"[^>]*>([^<]+)</tool-tip>', text):
        d_str = id_to_date.get(cid)
        if not d_str:
            continue
        m = re.search(r"(\d+)\s+contribution", tip)
        counts[dt.date.fromisoformat(d_str)] = int(m.group(1)) if m else 0

    if not counts:
        for d_str, cnt_str in re.findall(
            r'data-date="(\d{4}-\d{2}-\d{2})"[^>]*data-count="(\d+)"', text
        ):
            counts[dt.date.fromisoformat(d_str)] = int(cnt_str)

    if not counts:
        raise ValueError("Could not parse contribution HTML.")

    return sorted(counts.items())


def gather_pulse(username: str, offline: bool) -> Pulse:
    today = dt.datetime.now(dt.timezone.utc).date()
    if offline:
        return Pulse(week_commits=89, pushed_today=True, yymm=today.strftime("%y.%m"), source="offline")

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        try:
            return _from_days(_fetch_graphql(username, token), "graphql")
        except (urllib.error.URLError, ValueError, KeyError, json.JSONDecodeError):
            pass

    try:
        return _from_days(_fetch_html(username), "html")
    except (urllib.error.URLError, ValueError):
        return Pulse(week_commits=89, pushed_today=True, yymm=today.strftime("%y.%m"), source="fallback")


def _grooves(cx: float, cy: float, color: str) -> str:
    radii = [138, 128, 118, 108, 98, 88, 78, 68, 58]
    return "\n      ".join(
        f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{color}" stroke-width="1" opacity="0.72"/>'
        for r in radii
    )


def render_svg(theme_name: str, cover_path: pathlib.Path, pulse: Pulse) -> str:
    t = THEMES[theme_name]
    img_b64 = base64.b64encode(cover_path.read_bytes()).decode("ascii")
    dot_color = t["dot_active"] if pulse.pushed_today else t["dot_idle"]
    status_label = f"{pulse.week_commits} BPM"
    aria = html.escape(
        f"s0um1kx Lucky Star {CATALOG} vinyl sleeve — {pulse.week_commits} commits this week"
    )
    disc_cx, disc_cy = 344, 180

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 540 360" width="540" height="360" role="img" aria-label="{aria}">
  <defs>
    <filter id="sleeve-shadow-{theme_name}" x="-18%" y="-14%" width="140%" height="140%">
      <feDropShadow dx="0" dy="10" stdDeviation="12" flood-color="{t["shadow"]}" flood-opacity="{t["shadow_op"]}"/>
    </filter>
    <filter id="disc-shadow-{theme_name}" x="-20%" y="-20%" width="140%" height="140%">
      <feDropShadow dx="2" dy="8" stdDeviation="10" flood-color="{t["shadow"]}" flood-opacity="{t["shadow_op"]}"/>
    </filter>
    <clipPath id="art-clip-{theme_name}">
      <rect x="64" y="42" width="276" height="276" rx="4"/>
    </clipPath>
    <radialGradient id="vinyl-grad-{theme_name}" cx="45%" cy="42%" r="60%">
      <stop offset="0%" stop-color="#273147"/>
      <stop offset="52%" stop-color="{t["disc_base"]}"/>
      <stop offset="100%" stop-color="#050811"/>
    </radialGradient>
    <linearGradient id="sheen-{theme_name}" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="{t["disc_glint"]}" stop-opacity="0"/>
      <stop offset="44%" stop-color="{t["disc_glint"]}" stop-opacity="0.14"/>
      <stop offset="50%" stop-color="{t["disc_glint"]}" stop-opacity="0.03"/>
      <stop offset="56%" stop-color="{t["disc_glint"]}" stop-opacity="0.12"/>
      <stop offset="100%" stop-color="{t["disc_glint"]}" stop-opacity="0"/>
    </linearGradient>
    <style>
      svg {{ font-family: {FONT_MONO}; }}
      .meta {{
        font-size: 9px;
        font-weight: 600;
        letter-spacing: 0.14em;
        fill: {t["meta_text"]};
      }}
      .meta-strong {{
        font-size: 9px;
        font-weight: 700;
        letter-spacing: 0.14em;
        fill: {t["meta_strong"]};
      }}
      .label-txt {{
        font-size: 7.5px;
        font-weight: 700;
        letter-spacing: 0.16em;
        fill: {t["label_text"]};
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

  <!-- Slowly spinning vinyl record peeking behind right edge of sleeve -->
  <g filter="url(#disc-shadow-{theme_name})">
    <g class="disc-spin">
      <circle cx="{disc_cx}" cy="{disc_cy}" r="146" fill="url(#vinyl-grad-{theme_name})"/>
      {_grooves(disc_cx, disc_cy, t["disc_ring"])}
      <circle cx="{disc_cx}" cy="{disc_cy}" r="146" fill="url(#sheen-{theme_name})"/>
      <circle cx="{disc_cx}" cy="{disc_cy}" r="49" fill="{t["label_bg"]}"/>
      <circle cx="{disc_cx}" cy="{disc_cy}" r="42" fill="none" stroke="{t["label_ring"]}" stroke-width="0.9" opacity="0.65"/>
      <circle cx="{disc_cx + 22}" cy="{disc_cy}" r="3.5" fill="{t["label_accent"]}"/>
      <text x="{disc_cx}" y="{disc_cy - 18}" text-anchor="middle" class="label-txt">SIDE A</text>
      <text x="{disc_cx}" y="{disc_cy + 25}" text-anchor="middle" class="label-txt">33 RPM</text>
      <circle cx="{disc_cx}" cy="{disc_cy}" r="5" fill="{t["hole_bg"]}"/>
    </g>
  </g>

  <!-- Square matte paper EP sleeve -->
  <g filter="url(#sleeve-shadow-{theme_name})">
    <rect x="48" y="16" width="308" height="328" rx="6" fill="{t["sleeve_bg"]}" stroke="{t["sleeve_border"]}" stroke-width="1"/>
  </g>

  <!-- Top hairline catalog bar -->
  <text x="64" y="33" class="meta">SIDE A</text>
  <text x="340" y="33" text-anchor="end" class="meta-strong">{USERNAME.upper()}</text>

  <!-- Untouched watercolor Lucky Star cover illustration -->
  <g clip-path="url(#art-clip-{theme_name})">
    <image href="data:image/jpeg;base64,{img_b64}" x="64" y="42" width="276" height="276" preserveAspectRatio="xMidYMid slice"/>
  </g>
  <rect x="64" y="42" width="276" height="276" rx="4" fill="none" stroke="{t["sleeve_border"]}" stroke-width="0.9"/>

  <!-- Bottom hairline catalog bar -->
  <circle class="live-dot" cx="68" cy="331" r="3" fill="{dot_color}"/>
  <text x="77" y="334" class="meta-strong">{status_label}</text>
  <text x="340" y="334" text-anchor="end" class="meta">{CATALOG} &#183; {pulse.yymm}</text>
</svg>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Build Lucky Star EP sleeve SVGs.")
    parser.add_argument("--offline", action="store_true", help="Use sample stats without network fetch.")
    parser.add_argument("--user", default=USERNAME, help="GitHub username.")
    args = parser.parse_args()

    pulse = gather_pulse(args.user, args.offline)
    light_svg = render_svg("light", COVER_LIGHT, pulse)
    dark_svg = render_svg("dark", COVER_DARK, pulse)
    ET.fromstring(light_svg)
    ET.fromstring(dark_svg)
    OUT_LIGHT.write_text(light_svg, encoding="utf-8")
    OUT_DARK.write_text(dark_svg, encoding="utf-8")
    print(
        f"Built {OUT_LIGHT.name} ({len(light_svg)} bytes) and {OUT_DARK.name} ({len(dark_svg)} bytes) "
        f"[source={pulse.source}, bpm={pulse.week_commits}, today={pulse.pushed_today}, cat={pulse.yymm}]"
    )


if __name__ == "__main__":
    main()
