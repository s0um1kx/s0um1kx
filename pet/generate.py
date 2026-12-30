#!/usr/bin/env python3
"""Generate theme-aware animated Lucky Star SVGs for s0um1kx's GitHub profile.

Uses Python standard library only. Fetches GitHub contribution stats via the
GraphQL API when GITHUB_TOKEN is set, with a public HTML fallback and an
--offline mode for local previews.
"""

from __future__ import annotations

import argparse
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
OUT_LIGHT = ROOT / "pet-light.svg"
OUT_DARK = ROOT / "pet-dark.svg"

USERNAME = "s0um1kx"
TITLE = "LUCKY STAR"
DEFAULT_CREATED_AT = "2026-04-28"  # Fallback if API is unreachable.
CYCLE_SEC = 12.0

THEMES = {
    "light": {
        "card_bg": "#F4F8FF",
        "card_border": "#D4E3F8",
        "text": "#0F1E3A",
        "muted": "#5A7094",
        "accent": "#1D5EFF",
        "divider": "#DCE7F7",
        "meter_empty": "#DCE7F7",
        "meter_fill_1": "#1D5EFF",
        "meter_fill_2": "#38BDF8",
        "meter_fill_3": "#FF5C7C",
        "bezel_outer": "#173680",
        "bezel_inner": "#0C1E4D",
        "bezel_highlight": "#3B74E8",
        "mood_sleepy": "#5A7094",
        "mood_happy": "#1D5EFF",
        "caption": "#5A7094",
    },
    "dark": {
        "card_bg": "#0A152C",
        "card_border": "#1E3156",
        "text": "#ECF3FF",
        "muted": "#8AA2C8",
        "accent": "#6CB2FF",
        "divider": "#1A2C4E",
        "meter_empty": "#1B2E52",
        "meter_fill_1": "#4D9CFF",
        "meter_fill_2": "#6BE0FF",
        "meter_fill_3": "#FF7591",
        "bezel_outer": "#22469C",
        "bezel_inner": "#091533",
        "bezel_highlight": "#4F8BFF",
        "mood_sleepy": "#8AA2C8",
        "mood_happy": "#6BE0FF",
        "caption": "#7D95BC",
    },
}

FONT_MONO = (
    "ui-monospace, 'SFMono-Regular', 'Cascadia Code', 'JetBrains Mono', "
    "Menlo, Consolas, monospace"
)


@dataclass(frozen=True)
class Stats:
    week_commits: int
    streak: int
    age_days: int
    year_commits: int
    love_base: int
    source: str


def _http_request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
) -> bytes:
    req_headers = {"User-Agent": f"{USERNAME}-lucky-star-svg/1.0"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, data=body, headers=req_headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read()


def _compute_metrics(days: list[tuple[dt.date, int]], created_at: dt.date, source: str) -> Stats:
    today = dt.datetime.now(dt.timezone.utc).date()
    by_date = {d: c for d, c in days}
    week_commits = sum(by_date.get(today - dt.timedelta(days=i), 0) for i in range(7))
    year_commits = sum(c for _, c in days)

    # Allow an active streak to survive if today has no commits yet.
    cursor = today if by_date.get(today, 0) > 0 else today - dt.timedelta(days=1)
    streak = 0
    while by_date.get(cursor, 0) > 0:
        streak += 1
        cursor -= dt.timedelta(days=1)

    age_days = max(1, (today - created_at).days)

    # Keep 1..7 static squares filled so the remaining 3 light up on commit gulps.
    raw_love = round(week_commits / 5) + (2 if streak >= 7 else 1 if streak >= 3 else 0)
    love_base = max(1, min(7, raw_love)) if week_commits > 0 else 1

    return Stats(
        week_commits=week_commits,
        streak=streak,
        age_days=age_days,
        year_commits=year_commits,
        love_base=love_base,
        source=source,
    )


def _fetch_created_at(username: str, token: str | None) -> dt.date:
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        raw = _http_request(f"https://api.github.com/users/{username}", headers=headers)
        data = json.loads(raw.decode("utf-8"))
        ts = data.get("created_at", "")[:10]
        return dt.date.fromisoformat(ts)
    except (urllib.error.URLError, ValueError, KeyError, json.JSONDecodeError):
        return dt.date.fromisoformat(DEFAULT_CREATED_AT)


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
    days: list[tuple[dt.date, int]] = []
    for week in weeks:
        for item in week["contributionDays"]:
            days.append((dt.date.fromisoformat(item["date"]), int(item["contributionCount"])))
    return days


def _fetch_html_contributions(username: str) -> list[tuple[dt.date, int]]:
    raw = _http_request(f"https://github.com/users/{username}/contributions")
    text = raw.decode("utf-8", errors="ignore")

    # Map td id -> date, then match sibling <tool-tip for="id">N contributions...</tool-tip>.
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
        date_str = id_to_date.get(cid)
        if not date_str:
            continue
        m = re.search(r"(\d+)\s+contribution", tip)
        counts[dt.date.fromisoformat(date_str)] = int(m.group(1)) if m else 0

    if not counts:
        # Fallback for older data-count attribute markup.
        for d_str, cnt_str in re.findall(
            r'data-date="(\d{4}-\d{2}-\d{2})"[^>]*data-count="(\d+)"', text
        ):
            counts[dt.date.fromisoformat(d_str)] = int(cnt_str)

    if not counts:
        raise ValueError("Could not parse contribution days from public HTML.")

    return sorted(counts.items())


def gather_stats(username: str, offline: bool) -> Stats:
    if offline:
        return Stats(
            week_commits=24,
            streak=12,
            age_days=246,
            year_commits=824,
            love_base=7,
            source="offline-sample",
        )

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    created_at = _fetch_created_at(username, token)

    if token:
        try:
            days = _fetch_graphql(username, token)
            return _compute_metrics(days, created_at, "graphql")
        except (urllib.error.URLError, ValueError, KeyError, json.JSONDecodeError):
            pass

    try:
        days = _fetch_html_contributions(username)
        return _compute_metrics(days, created_at, "html")
    except (urllib.error.URLError, ValueError):
        return Stats(
            week_commits=18,
            streak=7,
            age_days=max(1, (dt.datetime.now(dt.timezone.utc).date() - created_at).days),
            year_commits=824,
            love_base=6,
            source="fallback",
        )


def _sky_dots_svg() -> str:
    # Subtle retro dotted sky grid inside the 470x250 bezel viewport.
    dots: list[str] = []
    for y in range(18, 200, 18):
        for x in range(18, 456, 18):
            dots.append(f'<rect x="{x}" y="{y}" width="2" height="2" rx="0.5"/>')
    return "\n        ".join(dots)


def _pixel_sparkle(cx: float, cy: float, r: float, fill: str, cls: str) -> str:
    t = max(2.0, r * 0.34)
    half_t = t / 2
    return (
        f'<g class="{cls}" transform="translate({cx:.1f},{cy:.1f})">'
        f'<rect x="{-half_t:.1f}" y="{-r:.1f}" width="{t:.1f}" height="{r * 2:.1f}" rx="0.8" fill="{fill}"/>'
        f'<rect x="{-r:.1f}" y="{-half_t:.1f}" width="{r * 2:.1f}" height="{t:.1f}" rx="0.8" fill="{fill}"/>'
        f"</g>"
    )


def _pixel_star_tile(cls: str, x: float, color_outer: str, color_core: str) -> str:
    return (
        f'<g class="{cls}" transform="translate({x:.1f}, -24)">'
        f'<rect x="-8" y="-8" width="16" height="16" rx="3" fill="{color_outer}" stroke="#FFF7D6" stroke-width="1.8"/>'
        f'<rect x="-4.5" y="-4.5" width="5.5" height="5.5" rx="1" fill="{color_core}"/>'
        f'<rect x="2" y="2" width="3" height="3" rx="0.8" fill="#D97200"/>'
        f"</g>"
    )


def _love_meter_svg(theme: dict[str, str], love_base: int) -> str:
    squares: list[str] = []
    for idx in range(10):
        x = 524 + idx * 24
        y = 226
        if idx < 4:
            fill = theme["meter_fill_1"]
        elif idx < 8:
            fill = theme["meter_fill_2"]
        else:
            fill = theme["meter_fill_3"]

        if idx < love_base:
            squares.append(
                f'<rect x="{x}" y="{y}" width="18" height="14" rx="2" fill="{fill}"/>'
            )
        elif idx < min(10, love_base + 3):
            bonus_idx = idx - love_base + 1
            squares.append(
                f'<rect x="{x}" y="{y}" width="18" height="14" rx="2" fill="{theme["meter_empty"]}"/>'
                f'<rect class="love-bonus love-b{bonus_idx}" x="{x}" y="{y}" width="18" height="14" rx="2" fill="{fill}"/>'
            )
        else:
            squares.append(
                f'<rect x="{x}" y="{y}" width="18" height="14" rx="2" fill="{theme["meter_empty"]}"/>'
            )
    return "\n    ".join(squares)


def _build_css(theme_name: str, t: dict[str, str]) -> str:
    return f"""
    svg {{
      font-family: {FONT_MONO};
    }}
    .card-title {{
      font-size: 11px;
      font-weight: 700;
      letter-spacing: 0.14em;
      fill: {t["muted"]};
    }}
    .stat-label {{
      font-size: 10px;
      font-weight: 700;
      letter-spacing: 0.12em;
      fill: {t["muted"]};
    }}
    .stat-value {{
      font-size: 16px;
      font-weight: 700;
      fill: {t["text"]};
    }}
    .stat-unit {{
      font-size: 12px;
      font-weight: 500;
      fill: {t["muted"]};
    }}
    .caption {{
      font-size: 11px;
      fill: {t["caption"]};
    }}
    .bubble-text {{
      font-size: 12.5px;
      font-weight: 600;
      fill: #0F2354;
    }}
    .plus-one {{
      font-size: 13px;
      font-weight: 800;
      fill: #FFE878;
      stroke: #0B1E4F;
      stroke-width: 3px;
      paint-order: stroke;
    }}
    .z-text {{
      font-size: 13px;
      font-weight: 800;
      fill: #BFE6FF;
    }}

    /* === Ambient sky motion === */
    .cloud-a {{ animation: cloudDriftA {CYCLE_SEC}s ease-in-out infinite; }}
    .cloud-b {{ animation: cloudDriftB {CYCLE_SEC}s ease-in-out infinite; }}
    @keyframes cloudDriftA {{
      0%, 100% {{ transform: translateX(0px); }}
      50% {{ transform: translateX(18px); }}
    }}
    @keyframes cloudDriftB {{
      0%, 100% {{ transform: translateX(0px); }}
      50% {{ transform: translateX(-16px); }}
    }}

    .twinkle-1 {{ transform-box: fill-box; transform-origin: center; animation: twinkle 3.2s ease-in-out infinite; }}
    .twinkle-2 {{ transform-box: fill-box; transform-origin: center; animation: twinkle 2.7s ease-in-out 0.8s infinite; }}
    .twinkle-3 {{ transform-box: fill-box; transform-origin: center; animation: twinkle 3.8s ease-in-out 1.4s infinite; }}
    .twinkle-4 {{ transform-box: fill-box; transform-origin: center; animation: twinkle 2.9s ease-in-out 0.4s infinite; }}
    @keyframes twinkle {{
      0%, 100% {{ opacity: 0.35; transform: scale(0.75); }}
      50% {{ opacity: 1; transform: scale(1.15); }}
    }}

    /* === Lucky Star body rig === */
    .star-rig {{
      transform-origin: 150px 214px;
      animation: starAct {CYCLE_SEC}s cubic-bezier(0.25, 0.9, 0.35, 1) infinite;
    }}
    @keyframes starAct {{
      0%   {{ transform: translate(0px, 5px) scale(1.06, 0.86) rotate(-2deg); }}
      6%   {{ transform: translate(0px, 6px) scale(1.08, 0.83) rotate(-1deg); }}
      12%  {{ transform: translate(0px, 5px) scale(1.05, 0.86) rotate(-2deg); }}
      15%  {{ transform: translate(0px, -16px) scale(0.92, 1.12) rotate(3deg); }}
      18%  {{ transform: translate(0px, 2px) scale(1.07, 0.91) rotate(-2deg); }}
      21%  {{ transform: translate(0px, 0px) scale(1, 1) rotate(0deg); }}
      /* Gulp commit 1 */
      24%  {{ transform: translate(-4px, -22px) scale(0.94, 1.09) rotate(-6deg); }}
      27%  {{ transform: translate(-2px, 2px) scale(1.08, 0.90) rotate(2deg); }}
      /* Gulp commit 2 */
      30%  {{ transform: translate(6px, -20px) scale(0.95, 1.08) rotate(7deg); }}
      33%  {{ transform: translate(3px, 2px) scale(1.09, 0.89) rotate(-2deg); }}
      /* Gulp commit 3 */
      36%  {{ transform: translate(0px, -25px) scale(0.92, 1.13) rotate(-4deg); }}
      39%  {{ transform: translate(0px, 1px) scale(1.06, 0.93) rotate(1deg); }}
      /* Chatty bounce while introducing soumik */
      43%  {{ transform: translate(0px, -4px) scale(0.99, 1.02) rotate(4deg); }}
      47%  {{ transform: translate(0px, 0px) scale(1.02, 0.98) rotate(-3deg); }}
      52%  {{ transform: translate(0px, -5px) scale(0.98, 1.03) rotate(4deg); }}
      57%  {{ transform: translate(0px, 0px) scale(1.02, 0.98) rotate(-2deg); }}
      /* Cool shades double hop */
      62%  {{ transform: translate(0px, -16px) scale(0.93, 1.10) rotate(5deg); }}
      66%  {{ transform: translate(0px, 2px) scale(1.07, 0.92) rotate(-2deg); }}
      70%  {{ transform: translate(0px, -14px) scale(0.94, 1.09) rotate(-5deg); }}
      74%  {{ transform: translate(0px, 1px) scale(1.04, 0.95) rotate(2deg); }}
      79%  {{ transform: translate(0px, -3px) scale(0.99, 1.02) rotate(0deg); }}
      85%  {{ transform: translate(0px, 2px) scale(1.04, 0.94) rotate(-1deg); }}
      91%  {{ transform: translate(0px, 6px) scale(1.08, 0.83) rotate(-2deg); }}
      100% {{ transform: translate(0px, 5px) scale(1.06, 0.86) rotate(-2deg); }}
    }}

    .star-shadow {{
      transform-origin: 150px 215px;
      animation: shadowAct {CYCLE_SEC}s ease-in-out infinite;
    }}
    @keyframes shadowAct {{
      0%, 12%, 91%, 100% {{ transform: scaleX(1.08); opacity: 0.55; }}
      15%, 24%, 30%, 36%, 62%, 70% {{ transform: scaleX(0.68); opacity: 0.28; }}
      18%, 27%, 33%, 39%, 66%, 74% {{ transform: scaleX(1.06); opacity: 0.52; }}
      43%, 52%, 79% {{ transform: scaleX(0.92); opacity: 0.42; }}
      21%, 47%, 57%, 85% {{ transform: scaleX(1); opacity: 0.46; }}
    }}

    /* === Waving motion ticks beside right star-point arm === */
    .wave-ticks {{
      transform-origin: 214px 176px;
      animation: waveTicks {CYCLE_SEC}s ease-in-out infinite;
    }}
    @keyframes waveTicks {{
      0%, 14%, 39%, 83%, 100% {{ opacity: 0; transform: translate(-2px, 0px) scale(0.85); }}
      42%, 50%, 58%, 68%, 76% {{ opacity: 1; transform: translate(2px, -3px) scale(1.05); }}
      46%, 54%, 64%, 72% {{ opacity: 0.55; transform: translate(-1px, 1px) scale(0.95); }}
    }}

    /* === Face expressions === */
    .face-shift {{
      animation: faceShift {CYCLE_SEC}s ease-in-out infinite;
    }}
    @keyframes faceShift {{
      0%, 12%, 91%, 100% {{ transform: translate(0px, 2px); }}
      22%, 37% {{ transform: translate(0px, -2.5px); }}
      41%, 76% {{ transform: translate(2.5px, 0px); }}
      82% {{ transform: translate(0px, 0px); }}
    }}

    .eyes-open {{
      animation: eyesOpen {CYCLE_SEC}s steps(1, end) infinite;
    }}
    @keyframes eyesOpen {{
      0%   {{ opacity: 0; }}
      14%  {{ opacity: 1; }}
      48%  {{ opacity: 0; }}
      50%  {{ opacity: 1; }}
      61%  {{ opacity: 0; }}
      77%  {{ opacity: 1; }}
      84%  {{ opacity: 0; }}
      86%  {{ opacity: 1; }}
      89%  {{ opacity: 0; }}
      100% {{ opacity: 0; }}
    }}

    .eyes-sleep {{
      animation: eyesSleep {CYCLE_SEC}s steps(1, end) infinite;
    }}
    @keyframes eyesSleep {{
      0%   {{ opacity: 1; }}
      14%  {{ opacity: 0; }}
      89%  {{ opacity: 1; }}
      100% {{ opacity: 1; }}
    }}

    .eyes-happy {{
      animation: eyesHappy {CYCLE_SEC}s steps(1, end) infinite;
    }}
    @keyframes eyesHappy {{
      0%   {{ opacity: 0; }}
      48%  {{ opacity: 1; }}
      50%  {{ opacity: 0; }}
      61%  {{ opacity: 1; }}
      77%  {{ opacity: 0; }}
      84%  {{ opacity: 1; }}
      86%  {{ opacity: 0; }}
      100% {{ opacity: 0; }}
    }}

    .mouth-cat {{
      animation: mouthCat {CYCLE_SEC}s steps(1, end) infinite;
    }}
    @keyframes mouthCat {{
      0%   {{ opacity: 0; }}
      14%  {{ opacity: 1; }}
      23%  {{ opacity: 0; }}
      27%  {{ opacity: 1; }}
      29%  {{ opacity: 0; }}
      33%  {{ opacity: 1; }}
      35%  {{ opacity: 0; }}
      39%  {{ opacity: 1; }}
      43%  {{ opacity: 0; }}
      45%  {{ opacity: 1; }}
      47%  {{ opacity: 0; }}
      49%  {{ opacity: 1; }}
      53%  {{ opacity: 0; }}
      55%  {{ opacity: 1; }}
      58%  {{ opacity: 0; }}
      60%  {{ opacity: 1; }}
      89%  {{ opacity: 0; }}
      100% {{ opacity: 0; }}
    }}

    .mouth-open {{
      animation: mouthOpen {CYCLE_SEC}s steps(1, end) infinite;
    }}
    @keyframes mouthOpen {{
      0%   {{ opacity: 0; }}
      23%  {{ opacity: 1; }}
      27%  {{ opacity: 0; }}
      29%  {{ opacity: 1; }}
      33%  {{ opacity: 0; }}
      35%  {{ opacity: 1; }}
      39%  {{ opacity: 0; }}
      43%  {{ opacity: 1; }}
      45%  {{ opacity: 0; }}
      47%  {{ opacity: 1; }}
      49%  {{ opacity: 0; }}
      53%  {{ opacity: 1; }}
      55%  {{ opacity: 0; }}
      58%  {{ opacity: 1; }}
      60%  {{ opacity: 0; }}
      100% {{ opacity: 0; }}
    }}

    .mouth-sleep {{
      animation: mouthSleep {CYCLE_SEC}s steps(1, end) infinite;
    }}
    @keyframes mouthSleep {{
      0%   {{ opacity: 1; }}
      14%  {{ opacity: 0; }}
      89%  {{ opacity: 1; }}
      100% {{ opacity: 1; }}
    }}

    .blush-glow {{
      animation: blushGlow {CYCLE_SEC}s ease-in-out infinite;
    }}
    @keyframes blushGlow {{
      0%, 12%, 90%, 100% {{ opacity: 0.72; }}
      24%, 39%, 62%, 75% {{ opacity: 1; }}
      45%, 56% {{ opacity: 0.92; }}
    }}

    /* === Cool pixel shades (brief gag during UI line) === */
    .shades {{
      animation: shadesDrop {CYCLE_SEC}s cubic-bezier(0.22, 1.35, 0.36, 1) infinite;
    }}
    @keyframes shadesDrop {{
      0%, 58%  {{ opacity: 0; transform: translateY(-48px); }}
      61%      {{ opacity: 1; transform: translateY(2px); }}
      63%, 76% {{ opacity: 1; transform: translateY(0px); }}
      80%      {{ opacity: 0; transform: translateY(-30px); }}
      100%     {{ opacity: 0; transform: translateY(-48px); }}
    }}

    .shades-glint {{
      animation: glintSweep {CYCLE_SEC}s ease-out infinite;
    }}
    @keyframes glintSweep {{
      0%, 64% {{ opacity: 0; transform: translateX(-16px); }}
      66%     {{ opacity: 0.95; transform: translateX(0px); }}
      70%     {{ opacity: 0; transform: translateX(18px); }}
      100%    {{ opacity: 0; transform: translateX(18px); }}
    }}

    /* === Sleepy Zzz particles === */
    .z1 {{ animation: zFloat1 {CYCLE_SEC}s ease-out infinite; }}
    .z2 {{ animation: zFloat2 {CYCLE_SEC}s ease-out infinite; }}
    @keyframes zFloat1 {{
      0%   {{ opacity: 0; transform: translate(0px, 4px) scale(0.8); }}
      4%   {{ opacity: 0.95; transform: translate(5px, -8px) scale(1); }}
      11%  {{ opacity: 0; transform: translate(12px, -24px) scale(1.1); }}
      12%, 90% {{ opacity: 0; transform: translate(0px, 4px) scale(0.8); }}
      94%  {{ opacity: 0.9; transform: translate(4px, -7px) scale(0.95); }}
      100% {{ opacity: 0; transform: translate(11px, -20px) scale(1.08); }}
    }}
    @keyframes zFloat2 {{
      0%, 2% {{ opacity: 0; transform: translate(0px, 6px) scale(0.7); }}
      7%   {{ opacity: 0.85; transform: translate(8px, -12px) scale(0.95); }}
      13%  {{ opacity: 0; transform: translate(16px, -30px) scale(1.12); }}
      14%, 92% {{ opacity: 0; transform: translate(0px, 6px) scale(0.7); }}
      97%  {{ opacity: 0.85; transform: translate(6px, -10px) scale(0.9); }}
      100% {{ opacity: 0; transform: translate(14px, -24px) scale(1.05); }}
    }}

    /* === Falling commit stars and +1 popups === */
    .commit-1 {{ animation: drop1 {CYCLE_SEC}s linear infinite; }}
    .commit-2 {{ animation: drop2 {CYCLE_SEC}s linear infinite; }}
    .commit-3 {{ animation: drop3 {CYCLE_SEC}s linear infinite; }}
    @keyframes drop1 {{
      0%, 17% {{ opacity: 0; transform: translate(142px, -16px) rotate(0deg); }}
      18%     {{ opacity: 1; transform: translate(142px, -4px) rotate(12deg); }}
      24%     {{ opacity: 1; transform: translate(146px, 118px) rotate(90deg); }}
      25%, 100% {{ opacity: 0; transform: translate(146px, 128px) scale(0.3); }}
    }}
    @keyframes drop2 {{
      0%, 23% {{ opacity: 0; transform: translate(162px, -16px) rotate(0deg); }}
      24%     {{ opacity: 1; transform: translate(162px, -4px) rotate(-14deg); }}
      30%     {{ opacity: 1; transform: translate(156px, 116px) rotate(-95deg); }}
      31%, 100% {{ opacity: 0; transform: translate(156px, 126px) scale(0.3); }}
    }}
    @keyframes drop3 {{
      0%, 29% {{ opacity: 0; transform: translate(149px, -16px) rotate(0deg); }}
      30%     {{ opacity: 1; transform: translate(149px, -4px) rotate(18deg); }}
      36%     {{ opacity: 1; transform: translate(150px, 110px) rotate(105deg); }}
      37%, 100% {{ opacity: 0; transform: translate(150px, 120px) scale(0.3); }}
    }}

    .plus-1 {{ animation: plusPop1 {CYCLE_SEC}s ease-out infinite; }}
    .plus-2 {{ animation: plusPop2 {CYCLE_SEC}s ease-out infinite; }}
    .plus-3 {{ animation: plusPop3 {CYCLE_SEC}s ease-out infinite; }}
    @keyframes plusPop1 {{
      0%, 24% {{ opacity: 0; transform: translate(84px, 108px); }}
      25%     {{ opacity: 1; transform: translate(82px, 94px); }}
      33%, 100% {{ opacity: 0; transform: translate(78px, 68px); }}
    }}
    @keyframes plusPop2 {{
      0%, 30% {{ opacity: 0; transform: translate(198px, 104px); }}
      31%     {{ opacity: 1; transform: translate(202px, 90px); }}
      39%, 100% {{ opacity: 0; transform: translate(206px, 64px); }}
    }}
    @keyframes plusPop3 {{
      0%, 36% {{ opacity: 0; transform: translate(92px, 94px); }}
      37%     {{ opacity: 1; transform: translate(88px, 80px); }}
      45%, 100% {{ opacity: 0; transform: translate(84px, 54px); }}
    }}

    /* === Celebration sparkles === */
    .spark-a {{ transform-box: fill-box; transform-origin: center; animation: sparkPopA {CYCLE_SEC}s ease-out infinite; }}
    .spark-b {{ transform-box: fill-box; transform-origin: center; animation: sparkPopB {CYCLE_SEC}s ease-out infinite; }}
    @keyframes sparkPopA {{
      0%, 14%, 20%, 60%, 78%, 100% {{ opacity: 0; transform: scale(0.4); }}
      16%, 64% {{ opacity: 1; transform: scale(1.15); }}
      19%, 74% {{ opacity: 0.7; transform: scale(0.85); }}
    }}
    @keyframes sparkPopB {{
      0%, 36%, 43%, 63%, 80%, 100% {{ opacity: 0; transform: scale(0.3); }}
      39%, 69% {{ opacity: 1; transform: scale(1.2); }}
      42%, 76% {{ opacity: 0.5; transform: scale(0.7); }}
    }}

    /* === Speech bubble === */
    .speech-bubble {{
      transform-origin: 236px 124px;
      animation: bubblePop {CYCLE_SEC}s cubic-bezier(0.22, 1.25, 0.36, 1) infinite;
    }}
    @keyframes bubblePop {{
      0%, 38%  {{ opacity: 0; transform: scale(0.86) translate(-6px, 6px); }}
      41%, 80% {{ opacity: 1; transform: scale(1) translate(0px, 0px); }}
      84%, 100% {{ opacity: 0; transform: scale(0.92) translate(-4px, 4px); }}
    }}
    .say-1 {{ animation: say1 {CYCLE_SEC}s steps(1, end) infinite; }}
    .say-2 {{ animation: say2 {CYCLE_SEC}s steps(1, end) infinite; }}
    .say-3 {{ animation: say3 {CYCLE_SEC}s steps(1, end) infinite; }}
    .say-cur {{ animation: sayCur {CYCLE_SEC}s steps(1, end) infinite; }}
    @keyframes say1 {{
      0%, 40% {{ opacity: 0; }}
      41%, 82% {{ opacity: 1; }}
      83%, 100% {{ opacity: 0; }}
    }}
    @keyframes say2 {{
      0%, 46% {{ opacity: 0; }}
      47%, 82% {{ opacity: 1; }}
      83%, 100% {{ opacity: 0; }}
    }}
    @keyframes say3 {{
      0%, 51% {{ opacity: 0; }}
      52%, 82% {{ opacity: 1; }}
      83%, 100% {{ opacity: 0; }}
    }}
    @keyframes sayCur {{
      0%, 54%, 62%, 70%, 78%, 100% {{ opacity: 0; }}
      56%, 60%, 64%, 68%, 72%, 76%, 80% {{ opacity: 1; }}
    }}

    /* === Telemetry mood and LOVE meter === */
    .mood-sleepy {{ animation: moodSleepy {CYCLE_SEC}s steps(1, end) infinite; }}
    .mood-happy  {{ animation: moodHappy {CYCLE_SEC}s steps(1, end) infinite; }}
    @keyframes moodSleepy {{
      0%, 14% {{ opacity: 1; }}
      15%, 88% {{ opacity: 0; }}
      89%, 100% {{ opacity: 1; }}
    }}
    @keyframes moodHappy {{
      0%, 14% {{ opacity: 0; }}
      15%, 88% {{ opacity: 1; }}
      89%, 100% {{ opacity: 0; }}
    }}

    .love-b1 {{ animation: loveB1 {CYCLE_SEC}s steps(1, end) infinite; }}
    .love-b2 {{ animation: loveB2 {CYCLE_SEC}s steps(1, end) infinite; }}
    .love-b3 {{ animation: loveB3 {CYCLE_SEC}s steps(1, end) infinite; }}
    @keyframes loveB1 {{
      0%, 24% {{ opacity: 0; }}
      25%, 88% {{ opacity: 1; }}
      89%, 100% {{ opacity: 0; }}
    }}
    @keyframes loveB2 {{
      0%, 30% {{ opacity: 0; }}
      31%, 88% {{ opacity: 1; }}
      89%, 100% {{ opacity: 0; }}
    }}
    @keyframes loveB3 {{
      0%, 36% {{ opacity: 0; }}
      37%, 88% {{ opacity: 1; }}
      89%, 100% {{ opacity: 0; }}
    }}

    /* === Reduced motion hero pose === */
    @media (prefers-reduced-motion: reduce) {{
      .cloud-a, .cloud-b, .twinkle-1, .twinkle-2, .twinkle-3, .twinkle-4,
      .star-rig, .star-shadow, .wave-ticks, .face-shift,
      .eyes-open, .eyes-sleep, .eyes-happy,
      .mouth-cat, .mouth-open, .mouth-sleep, .blush-glow,
      .shades, .shades-glint, .z1, .z2,
      .commit-1, .commit-2, .commit-3, .plus-1, .plus-2, .plus-3,
      .spark-a, .spark-b, .speech-bubble, .say-1, .say-2, .say-3, .say-cur,
      .mood-sleepy, .mood-happy, .love-b1, .love-b2, .love-b3 {{
        animation: none !important;
      }}
      .star-rig {{ transform: none; }}
      .eyes-open, .mouth-cat, .speech-bubble, .say-1, .say-2, .say-3,
      .mood-happy, .love-b1, .love-b2, .love-b3, .spark-a, .wave-ticks {{
        opacity: 1 !important;
      }}
      .eyes-sleep, .eyes-happy, .mouth-open, .mouth-sleep, .shades,
      .z1, .z2, .commit-1, .commit-2, .commit-3, .plus-1, .plus-2, .plus-3,
      .say-cur, .mood-sleepy {{
        opacity: 0 !important;
      }}
    }}
    """.strip()


def render_svg(theme_name: str, stats: Stats) -> str:
    t = THEMES[theme_name]
    commit_word = "commit" if stats.week_commits == 1 else "commits"
    day_word = "day" if stats.streak == 1 else "days"
    age_word = "day" if stats.age_days == 1 else "days"
    caption_line2 = "no commits, it naps" if stats.week_commits > 0 else "quiet week, cozy naps"
    aria_desc = html.escape(
        f"Lucky Star, a cute sky-blue pixel star that eats {USERNAME}'s commits. "
        f"This week: {stats.week_commits} {commit_word}, streak: {stats.streak} {day_word}."
    )

    css = _build_css(theme_name, t)
    sky_dots = _sky_dots_svg()
    love_meter = _love_meter_svg(t, stats.love_base)

    # Pixel-notched screen bezel path (cut 6px corners around 470x250 viewport).
    bezel_path = (
        "M 30 54 H 488 L 494 60 V 298 L 488 304 H 30 L 24 298 V 60 Z"
    )
    bezel_outer_path = (
        "M 28 50 H 490 L 498 58 V 300 L 490 308 H 28 L 20 300 V 58 Z"
    )

    # Smooth glossy 5-point star matching the uploaded Ngôi sao may mắn sheet.
    # Centered around x=150, y=156; feet flat on y=214.
    star_body_d = (
        "M 150 93 "
        "C 158 93 166 109 172 126 "
        "C 192 125 212 129 213 137 "
        "C 214 146 202 160 190 169 "
        "C 197 183 200 194 193 199 "
        "C 186 203 171 198 159 194 "
        "C 154 195 146 195 141 194 "
        "C 129 198 114 203 107 199 "
        "C 100 194 103 183 110 169 "
        "C 98 160 86 146 87 137 "
        "C 88 129 108 125 128 126 "
        "C 134 109 142 93 150 93 Z"
    )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 830 330" width="830" height="330" role="img" aria-label="{aria_desc}">
  <defs>
    <clipPath id="screen-clip-{theme_name}">
      <path d="{bezel_path}"/>
    </clipPath>
    <linearGradient id="sky-grad-{theme_name}" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#0E2561"/>
      <stop offset="62%" stop-color="#173C94"/>
      <stop offset="100%" stop-color="#2252B8"/>
    </linearGradient>
    <radialGradient id="star-fill-{theme_name}" cx="46%" cy="44%" r="58%">
      <stop offset="0%" stop-color="#F2FBFF"/>
      <stop offset="28%" stop-color="#B9ECFF"/>
      <stop offset="62%" stop-color="#5CC2FF"/>
      <stop offset="100%" stop-color="#2F89F0"/>
    </radialGradient>
    <linearGradient id="star-leg-{theme_name}" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#3C95F5"/>
      <stop offset="55%" stop-color="#7FD9FF"/>
      <stop offset="100%" stop-color="#B6EEFF"/>
    </linearGradient>
    <radialGradient id="blush-grad-{theme_name}" cx="50%" cy="50%" r="50%">
      <stop offset="0%" stop-color="#FF5277" stop-opacity="0.98"/>
      <stop offset="72%" stop-color="#FF6B8B" stop-opacity="0.88"/>
      <stop offset="100%" stop-color="#FF8DA6" stop-opacity="0"/>
    </radialGradient>
    <linearGradient id="belly-glow-{theme_name}" x1="0.2" y1="0" x2="0.8" y2="1">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0.68"/>
      <stop offset="100%" stop-color="#FFFFFF" stop-opacity="0"/>
    </linearGradient>
    <clipPath id="lens-clip-{theme_name}">
      <rect x="121" y="152.5" width="23" height="14" rx="2"/>
      <rect x="156" y="152.5" width="23" height="14" rx="2"/>
    </clipPath>
    <style>
{css}
    </style>
  </defs>

  <!-- Outer card -->
  <rect x="0.75" y="0.75" width="828.5" height="328.5" rx="16" fill="{t["card_bg"]}" stroke="{t["card_border"]}" stroke-width="1.5"/>

  <!-- Screen bezel header -->
  <text x="26" y="34" class="card-title">{html.escape(TITLE)}</text>
  <rect x="462" y="25" width="6" height="6" rx="1" fill="{t["accent"]}" opacity="0.85"/>
  <rect x="474" y="25" width="6" height="6" rx="1" fill="#FF5C7C" opacity="0.85"/>
  <rect x="486" y="25" width="6" height="6" rx="1" fill="#FBBF24" opacity="0.85"/>

  <!-- Pixel-notched bezel frame -->
  <path d="{bezel_outer_path}" fill="{t["bezel_outer"]}"/>
  <path d="{bezel_path}" fill="{t["bezel_inner"]}"/>

  <!-- Screen viewport (origin translated to 24,54; inner size 470x250) -->
  <g clip-path="url(#screen-clip-{theme_name})">
    <g transform="translate(24,54)">
      <!-- Night sky -->
      <rect x="0" y="0" width="470" height="250" fill="url(#sky-grad-{theme_name})"/>
      <g fill="#2C5BC4" opacity="0.45">
        {sky_dots}
      </g>

      <!-- Tiny twinkling stars -->
      {_pixel_sparkle(42, 34, 5, "#D9F3FF", "twinkle-1")}
      {_pixel_sparkle(116, 26, 3.5, "#FFFFFF", "twinkle-2")}
      {_pixel_sparkle(278, 30, 4.5, "#BFE8FF", "twinkle-3")}
      {_pixel_sparkle(422, 42, 5.5, "#FFFFFF", "twinkle-4")}
      {_pixel_sparkle(444, 174, 4, "#9DE0FF", "twinkle-2")}
      {_pixel_sparkle(68, 134, 3.5, "#E0F7FF", "twinkle-3")}

      <!-- Drifting soft pixel clouds -->
      <g class="cloud-a" fill="#2A58BE" opacity="0.7">
        <rect x="28" y="66" width="54" height="12" rx="4"/>
        <rect x="40" y="56" width="30" height="12" rx="4"/>
      </g>
      <g class="cloud-b" fill="#2C5DC7" opacity="0.62">
        <rect x="344" y="168" width="66" height="12" rx="4"/>
        <rect x="358" y="158" width="36" height="12" rx="4"/>
      </g>

      <!-- Floor horizon -->
      <rect x="0" y="210" width="470" height="40" fill="#0B1D4F"/>
      <rect x="0" y="208" width="470" height="4" fill="#3B74E8"/>
      <g fill="#193A8A" opacity="0.65">
        <rect x="16" y="222" width="12" height="4" rx="1"/>
        <rect x="52" y="232" width="20" height="4" rx="1"/>
        <rect x="234" y="224" width="18" height="4" rx="1"/>
        <rect x="296" y="234" width="14" height="4" rx="1"/>
        <rect x="378" y="222" width="26" height="4" rx="1"/>
        <rect x="434" y="234" width="12" height="4" rx="1"/>
      </g>

      <!-- Falling golden commit stars -->
      {_pixel_star_tile("commit-1", 0, "#FFA61A", "#FFF1A8")}
      {_pixel_star_tile("commit-2", 0, "#FF8A1A", "#FFE999")}
      {_pixel_star_tile("commit-3", 0, "#FFC226", "#FFFFFF")}

      <!-- Ground shadow -->
      <ellipse class="star-shadow" cx="150" cy="215" rx="34" ry="5.5" fill="#061233"/>

      <!-- Lucky Star character rig -->
      <g class="star-rig">
        <!-- Stubby rounded legs/feet (grounded at y=214) -->
        <g stroke="#1C3FD6" stroke-width="3.2" stroke-linejoin="round" fill="url(#star-leg-{theme_name})">
          <path d="M 134 188 L 134 202 C 127 204 123 209 124 213 C 125 215 147 215 148 212 L 148 190 Z"/>
          <path d="M 152 190 L 152 212 C 153 215 175 215 176 213 C 177 209 173 204 166 202 L 166 188 Z"/>
        </g>

        <!-- Glossy sky-blue 5-point star body -->
        <path d="{star_body_d}" fill="url(#star-fill-{theme_name})" stroke="#1C3FD6" stroke-width="3.6" stroke-linejoin="round"/>

        <!-- Inner crease blue shadows (faithful to watercolor depth) -->
        <path d="M 134 128 C 122 128 106 130 96 136 C 107 137 120 138 134 137 Z" fill="#2A80E8" opacity="0.28"/>
        <path d="M 166 128 C 178 128 194 130 204 136 C 193 137 180 138 166 137 Z" fill="#2A80E8" opacity="0.28"/>
        <path d="M 111 196 C 121 194 130 186 134 176 C 126 184 114 191 107 195 Z" fill="#1D67D6" opacity="0.34"/>
        <path d="M 189 196 C 179 194 170 186 166 176 C 174 184 186 191 193 195 Z" fill="#1D67D6" opacity="0.34"/>
        <path d="M 137 190 C 143 196 157 196 163 190 C 156 193 144 193 137 190 Z" fill="#1B56C4" opacity="0.38"/>

        <!-- Glossy specular highlights on tips & round belly -->
        <path d="M 149 99 C 143 103 138 116 135 127" stroke="#FFFFFF" stroke-width="4" stroke-linecap="round" fill="none" opacity="0.88"/>
        <path d="M 96 139 C 100 134 112 132 124 132" stroke="#FFFFFF" stroke-width="3.2" stroke-linecap="round" fill="none" opacity="0.8"/>
        <path d="M 182 132 C 193 132 203 135 206 139" stroke="#FFFFFF" stroke-width="2.8" stroke-linecap="round" fill="none" opacity="0.72"/>
        <path d="M 110 192 C 110 185 114 177 118 172" stroke="#E8FAFF" stroke-width="2.8" stroke-linecap="round" fill="none" opacity="0.75"/>
        <ellipse cx="144" cy="143" rx="18" ry="12" fill="url(#belly-glow-{theme_name})"/>
        <ellipse cx="137" cy="133" rx="5.5" ry="3.2" fill="#FFFFFF" opacity="0.9"/>

        <!-- Face layer (shifts subtly with gaze) -->
        <g class="face-shift">
          <!-- Rosy coral-pink cheeks -->
          <g class="blush-glow">
            <circle cx="127" cy="171" r="10.5" fill="url(#blush-grad-{theme_name})"/>
            <circle cx="173" cy="171" r="10.5" fill="url(#blush-grad-{theme_name})"/>
          </g>

          <!-- Open glossy eyes (default signature look) -->
          <g class="eyes-open">
            <ellipse cx="135" cy="158" rx="5.4" ry="8.2" fill="#1C2E8A"/>
            <ellipse cx="133.5" cy="154.5" rx="2.1" ry="3.1" fill="#FFFFFF"/>
            <circle cx="136.8" cy="161.5" r="1.15" fill="#C4EEFF"/>

            <ellipse cx="165" cy="158" rx="5.4" ry="8.2" fill="#1C2E8A"/>
            <ellipse cx="163.5" cy="154.5" rx="2.1" ry="3.1" fill="#FFFFFF"/>
            <circle cx="166.8" cy="161.5" r="1.15" fill="#C4EEFF"/>
          </g>

          <!-- Sleepy curved eyes -->
          <g class="eyes-sleep" stroke="#1C2E8A" stroke-width="3" stroke-linecap="round" fill="none">
            <path d="M 129 158 Q 135 163 141 158"/>
            <path d="M 159 158 Q 165 163 171 158"/>
          </g>

          <!-- Happy curved eyes -->
          <g class="eyes-happy" stroke="#1C2E8A" stroke-width="3" stroke-linecap="round" fill="none">
            <path d="M 129 160 Q 135 152 141 160"/>
            <path d="M 159 160 Q 165 152 171 160"/>
          </g>

          <!-- Signature :3 cat smile -->
          <path class="mouth-cat" d="M 142.5 165.5 Q 146.2 170 150 165.5 Q 153.8 170 157.5 165.5" stroke="#1C2E8A" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" fill="none"/>

          <!-- Open happy/gulp mouth -->
          <g class="mouth-open">
            <path d="M 143.5 164.5 Q 150 175.5 156.5 164.5 Z" fill="#FF6B8B" stroke="#1C2E8A" stroke-width="2.2" stroke-linejoin="round"/>
            <ellipse cx="150" cy="169" rx="3.4" ry="1.8" fill="#FFA8BC"/>
          </g>

          <!-- Sleepy tiny smile -->
          <path class="mouth-sleep" d="M 145.5 167 Q 150 169.5 154.5 167" stroke="#1C2E8A" stroke-width="2.2" stroke-linecap="round" fill="none"/>

          <!-- Brief cool pixel shades -->
          <g class="shades">
            <rect x="119" y="151.5" width="27" height="16" rx="3" fill="#0A142D" stroke="#2B4AC7" stroke-width="1.5"/>
            <rect x="154" y="151.5" width="27" height="16" rx="3" fill="#0A142D" stroke="#2B4AC7" stroke-width="1.5"/>
            <rect x="145" y="154.5" width="10" height="4" fill="#0A142D"/>
            <g clip-path="url(#lens-clip-{theme_name})">
              <rect class="shades-glint" x="122" y="149" width="9" height="22" transform="skewX(-22)" fill="#7FE3FF"/>
            </g>
          </g>
        </g>

        <!-- Waving motion lines beside right star-point arm (from reference sheet) -->
        <g class="wave-ticks" stroke="#C4EEFF" stroke-width="2.4" stroke-linecap="round" fill="none">
          <path d="M 204 166 Q 210 173 206 182"/>
          <path d="M 211 169 Q 216 175 213 183"/>
        </g>
      </g>

      <!-- Sleepy Zzz -->
      <text class="z-text z1" x="176" y="106">z</text>
      <text class="z-text z2" x="190" y="92">Z</text>

      <!-- +1 commit popups -->
      <text class="plus-one plus-1" x="0" y="0">+1</text>
      <text class="plus-one plus-2" x="0" y="0">+1</text>
      <text class="plus-one plus-3" x="0" y="0">+1</text>

      <!-- Sparkle bursts around the star -->
      {_pixel_sparkle(96, 108, 7, "#FFE88A", "spark-a")}
      {_pixel_sparkle(206, 112, 6, "#FFFFFF", "spark-b")}
      {_pixel_sparkle(86, 178, 5, "#9BE5FF", "spark-b")}
      {_pixel_sparkle(216, 152, 5.5, "#FFE88A", "spark-a")}

      <!-- Stepped pixel speech bubble -->
      <g class="speech-bubble">
        <!-- Offset shadow -->
        <path d="M 244 58 H 442 V 64 H 448 V 138 H 442 V 144 H 262 L 234 160 L 248 144 H 244 V 138 H 238 V 64 H 244 Z" fill="#0A1B47" opacity="0.55" transform="translate(4,5)"/>
        <!-- Bubble body -->
        <path d="M 244 58 H 442 V 64 H 448 V 138 H 442 V 144 H 262 L 234 160 L 248 144 H 244 V 138 H 238 V 64 H 244 Z" fill="#F6FAFF" stroke="#1C3FD6" stroke-width="3" stroke-linejoin="round"/>
        <text x="256" y="87" class="bubble-text say-1">hi, i'm <tspan fill="#1D5EFF" font-weight="800">soumik</tspan></text>
        <text x="256" y="108" class="bubble-text say-2">cs undergrad &#183; llms</text>
        <text x="256" y="129" class="bubble-text say-3">&amp; sweating the ui</text>
        <rect class="say-cur" x="396" y="118.5" width="7" height="11" fill="#1D5EFF"/>
      </g>
    </g>
  </g>

  <!-- Crisp inner bezel edge highlight -->
  <path d="{bezel_path}" fill="none" stroke="{t["bezel_highlight"]}" stroke-width="1.2" opacity="0.55"/>

  <!-- Right telemetry panel -->
  <g>
    <text x="524" y="60" class="stat-label">MOOD</text>
    <text x="524" y="82" class="stat-value mood-sleepy" style="fill:{t["mood_sleepy"]}">sleepy</text>
    <text x="524" y="82" class="stat-value mood-happy" style="fill:{t["mood_happy"]}">happy</text>

    <text x="524" y="114" class="stat-label">FED THIS WEEK</text>
    <text x="524" y="136" class="stat-value">{stats.week_commits} <tspan class="stat-unit">{commit_word}</tspan></text>

    <text x="524" y="168" class="stat-label">STREAK</text>
    <text x="524" y="190" class="stat-value">{stats.streak} <tspan class="stat-unit">{day_word}</tspan></text>

    <text x="676" y="168" class="stat-label">AGE</text>
    <text x="676" y="190" class="stat-value">{stats.age_days} <tspan class="stat-unit">{age_word}</tspan></text>

    <text x="524" y="218" class="stat-label">LOVE</text>
    {love_meter}

    <line x1="524" y1="262" x2="796" y2="262" stroke="{t["divider"]}" stroke-width="1.2"/>
    <text x="524" y="284" class="caption">it runs on my commits</text>
    <text x="524" y="302" class="caption">{html.escape(caption_line2)}</text>
  </g>
</svg>
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Lucky Star profile SVGs.")
    parser.add_argument("--offline", action="store_true", help="Use sample stats instead of network fetch.")
    parser.add_argument("--user", default=USERNAME, help="GitHub username to fetch stats for.")
    args = parser.parse_args()

    stats = gather_stats(args.user, args.offline)
    light_svg = render_svg("light", stats)
    dark_svg = render_svg("dark", stats)
    ET.fromstring(light_svg)
    ET.fromstring(dark_svg)
    OUT_LIGHT.write_text(light_svg, encoding="utf-8")
    OUT_DARK.write_text(dark_svg, encoding="utf-8")
    print(
        f"Generated {OUT_LIGHT.name} and {OUT_DARK.name} "
        f"(source={stats.source}, week={stats.week_commits}, "
        f"streak={stats.streak}, age={stats.age_days}, love_base={stats.love_base})"
    )


if __name__ == "__main__":
    main()
