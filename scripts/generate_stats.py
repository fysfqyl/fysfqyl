#!/usr/bin/env python3
"""生成「初雪红枫」雪白风格的 GitHub 数据看板 SVG。

仅依赖 Python 标准库：
- 线上模式：读取环境变量 GITHUB_TOKEN / GH_LOGIN，调用 GitHub GraphQL API
- 本地模式：--fixture 指定一份与 GraphQL 响应结构一致的 JSON 文件
"""

import argparse
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone
from xml.sax.saxutils import escape

GRAPHQL_URL = "https://api.github.com/graphql"

QUERY = """
query($login: String!) {
  user(login: $login) {
    login
    createdAt
    followers { totalCount }
    allRepos: repositories(privacy: PUBLIC, ownerAffiliations: OWNER) { totalCount }
    repositories(privacy: PUBLIC, ownerAffiliations: OWNER, isFork: false, first: 100,
                 orderBy: {field: UPDATED_AT, direction: DESC}) {
      nodes {
        stargazerCount
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name color } }
        }
      }
    }
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      totalPullRequestReviewContributions
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount } }
      }
    }
  }
}
"""

# 设计令牌（与主页其它雪白组件保持一致）
INK = "#09090B"
TEXT = "#18181B"
MUTED = "#71717A"
SUBTLE = "#94A3B8"
BORDER = "#E4E7EC"
HAIRLINE = "#EEF2F6"
MAPLE = "#E11D48"
FONT_SANS = ("-apple-system, BlinkMacSystemFont, 'SF Pro Display', 'Segoe UI', "
             "'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', sans-serif")
FONT_MONO = "'SF Mono', 'JetBrains Mono', ui-monospace, Menlo, Consolas, monospace"
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
CST = timezone(timedelta(hours=8))


# ---------------------------------------------------------------- 数据获取

def fetch_live(login: str, token: str) -> dict:
    body = json.dumps({"query": QUERY, "variables": {"login": login}}).encode()
    req = urllib.request.Request(
        GRAPHQL_URL,
        data=body,
        headers={
            "Authorization": f"bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "snow-stats-generator",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode())
    if payload.get("errors"):
        raise RuntimeError(json.dumps(payload["errors"], ensure_ascii=False))
    return payload


def summarize(payload: dict) -> dict:
    user = payload["data"]["user"]
    cc = user["contributionsCollection"]
    cal = cc["contributionCalendar"]

    days = [d for w in cal["weeks"] for d in w["contributionDays"]]
    days.sort(key=lambda d: d["date"])

    # 连续贡献：今天还没提交时，从昨天开始计算，不打断连续记录
    current = 0
    seq = list(reversed(days))
    if seq and seq[0]["contributionCount"] == 0:
        seq = seq[1:]
    for d in seq:
        if d["contributionCount"] > 0:
            current += 1
        else:
            break
    longest = run = 0
    for d in days:
        run = run + 1 if d["contributionCount"] > 0 else 0
        longest = max(longest, run)

    weeks = []
    for w in cal["weeks"]:
        cds = w["contributionDays"]
        if cds:
            weeks.append((cds[0]["date"], sum(c["contributionCount"] for c in cds)))

    # 语言按代码字节数聚合
    lang_bytes, lang_color, stars = {}, {}, 0
    for repo in user["repositories"]["nodes"]:
        stars += repo["stargazerCount"]
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            lang_bytes[name] = lang_bytes.get(name, 0) + edge["size"]
            lang_color[name] = edge["node"].get("color") or "#94A3B8"
    total_bytes = sum(lang_bytes.values())
    langs = []
    if total_bytes:
        ranked = sorted(lang_bytes.items(), key=lambda kv: kv[1], reverse=True)
        for name, size in ranked[:4]:
            langs.append((name, lang_color[name], size / total_bytes))
        rest = sum(size for _, size in ranked[4:])
        if rest:
            langs.append(("Other", "#CBD5E1", rest / total_bytes))

    return {
        "login": user["login"],
        "total": cal["totalContributions"],
        "commits": cc["totalCommitContributions"],
        "prs": cc["totalPullRequestContributions"],
        "issues": cc["totalIssueContributions"],
        "reviews": cc["totalPullRequestReviewContributions"],
        "stars": stars,
        "repos": user["allRepos"]["totalCount"],
        "followers": user["followers"]["totalCount"],
        "current_streak": current,
        "longest_streak": longest,
        "weeks": weeks,
        "langs": langs,
    }


# ---------------------------------------------------------------- 绘图工具

def fmt(n: int) -> str:
    return f"{n:,}"


ICONS = {
    "calendar": '<rect x="1.5" y="2.5" width="11" height="10" rx="2.2"/>'
                '<line x1="1.5" y1="6" x2="12.5" y2="6"/>'
                '<line x1="4.6" y1="1" x2="4.6" y2="3.8"/><line x1="9.4" y1="1" x2="9.4" y2="3.8"/>',
    "flame": '<path d="M7 1.2C7.7 3.7 10.9 5.1 10.9 8.7A3.9 3.9 0 0 1 3.1 8.7'
             'C3.1 6.6 4.3 5.6 5 4.4C5.4 5.6 6 6.2 6.8 6.4C6.6 4.6 6.6 2.8 7 1.2Z"/>',
    "commit": '<circle cx="7" cy="7" r="2.6"/><line x1="0.8" y1="7" x2="4.4" y2="7"/>'
              '<line x1="9.6" y1="7" x2="13.2" y2="7"/>',
    "repo": '<path d="M2.5 2A1.5 1.5 0 0 1 4 0.5h7.5v13H4a1.5 1.5 0 0 1-1.5-1.5V2z"/>'
            '<path d="M2.5 10.5A1.5 1.5 0 0 1 4 9h7.5"/>',
    "trend": '<polyline points="1 11 5 7 8 9 13 3"/><polyline points="9.5 3 13 3 13 6.5"/>',
    "code": '<polyline points="4.5 3.5 1 7 4.5 10.5"/><polyline points="9.5 3.5 13 7 9.5 10.5"/>',
}


def icon(name, x, y, color):
    return (f'<g transform="translate({x},{y})" fill="none" stroke="{color}" stroke-width="1.6" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{ICONS[name]}</g>')


# ---------------------------------------------------------------- 组件渲染

def kpi_tile(x, y, w, h, delay, label, value, unit, caption, icon_name, tint, tint_bg):
    unit_svg = (f'<tspan dx="5" font-size="13" font-weight="500" fill="{MUTED}" '
                f'letter-spacing="0">{escape(unit)}</tspan>') if unit else ""
    return f"""
  <g class="rise" style="animation-delay:{delay:.2f}s">
    <rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="url(#card)" stroke="{BORDER}" stroke-width="1.2"/>
    <rect x="{x + w - 46}" y="{y + 16}" width="28" height="28" rx="9" fill="{tint_bg}"/>
    {icon(icon_name, x + w - 39, y + 23, tint)}
    <text x="{x + 20}" y="{y + 31}" class="mono" font-size="10.5" font-weight="600" letter-spacing="1.2" fill="{MUTED}">{escape(label)}</text>
    <text x="{x + 20}" y="{y + 70}" class="sans" font-size="30" font-weight="700" letter-spacing="-0.8" fill="{INK}">{escape(value)}{unit_svg}</text>
    <text x="{x + 20}" y="{y + 92}" class="sans" font-size="11.5" fill="{MUTED}">{escape(caption)}</text>
  </g>"""


def trend_card(x, y, w, h, weeks, updated):
    parts = [f"""
  <g class="rise" style="animation-delay:0.35s">
    <rect x="{x}" y="{y}" width="{w}" height="{h}" rx="18" fill="url(#card)" stroke="{BORDER}" stroke-width="1.2"/>
    {icon("trend", x + 24, y + 22, MAPLE)}
    <text x="{x + 46}" y="{y + 33}" class="mono" font-size="10.5" font-weight="600" letter-spacing="1.2" fill="{MUTED}">CONTRIBUTION TREND</text>
    <text x="{x + 24}" y="{y + 60}" class="sans" font-size="15.5" font-weight="700" fill="{INK}">近一年每周贡献</text>
    <rect x="{x + w - 132}" y="{y + 20}" width="108" height="22" rx="11" fill="#F8FAFC" stroke="{HAIRLINE}"/>
    <text x="{x + w - 78}" y="{y + 35}" text-anchor="middle" class="mono" font-size="10" fill="{MUTED}">UPDATED {updated}</text>"""]

    x0, x1 = x + 28, x + w - 28
    top, base = y + 92, y + h - 44
    values = [v for _, v in weeks] or [0]
    vmax = max(values)
    scale_max = max(vmax, 1)

    # 背景参考线
    for frac in (0.0, 0.5, 1.0):
        gy = base - (base - top) * frac
        dash = "" if frac == 0 else ' stroke-dasharray="3 5"'
        parts.append(f'    <line x1="{x0}" y1="{gy:.1f}" x2="{x1}" y2="{gy:.1f}" stroke="{HAIRLINE}" stroke-width="1"{dash}/>')
    parts.append(f'    <text x="{x0}" y="{top - 8:.1f}" class="mono" font-size="9.5" fill="{SUBTLE}">MAX {vmax}</text>')

    n = len(values)
    step = (x1 - x0) / n
    bw = step * 0.62
    peak = values.index(vmax) if vmax > 0 else -1
    bars = []
    for i, v in enumerate(values):
        bx = x0 + i * step + (step - bw) / 2
        if v == 0:
            bars.append(f'      <rect x="{bx:.1f}" y="{base - 3:.1f}" width="{bw:.1f}" height="3" rx="1.5" fill="#EEF2F6"/>')
            continue
        bh = max((base - top) * v / scale_max, 4)
        fill = "url(#barPeak)" if i == peak else "url(#barFill)"
        bars.append(f'      <rect class="grow" style="animation-delay:{0.5 + i * 0.012:.3f}s" x="{bx:.1f}" y="{base - bh:.1f}" '
                    f'width="{bw:.1f}" height="{bh:.1f}" rx="{min(bw / 2, 3):.1f}" fill="{fill}"/>')
    parts.append("    <g>\n" + "\n".join(bars) + "\n    </g>")

    # 月份刻度
    last_x, prev_month = -999, None
    for i, (start, _) in enumerate(weeks):
        month = int(start[5:7])
        if month != prev_month and prev_month is not None:
            lx = x0 + i * step + step / 2
            if lx - last_x >= 30 and x0 + 8 <= lx <= x1 - 8:
                parts.append(f'    <text x="{lx:.1f}" y="{base + 20:.1f}" text-anchor="middle" class="mono" '
                             f'font-size="9.5" fill="{SUBTLE}">{MONTHS[month - 1]}</text>')
                last_x = lx
        prev_month = month

    # 峰值标注（按中英文字符分别估算宽度，保证药丸始终居中贴合）
    if vmax > 0:
        px = x0 + peak * step + step / 2
        py = base - max((base - top) * vmax / scale_max, 4)
        label = f"峰值 {vmax}"
        text_w = sum(11.5 if ord(ch) > 127 else 6.5 for ch in label)
        lw = max(56, round(text_w + 22))
        lx = min(max(px - lw / 2, x0), x1 - lw)
        parts.append(f"""    <g class="pop">
      <rect x="{lx:.1f}" y="{py - 30:.1f}" width="{lw}" height="20" rx="10" fill="{INK}"/>
      <text x="{lx + lw / 2:.1f}" y="{py - 16.5:.1f}" text-anchor="middle" class="sans" font-size="10.5" font-weight="600" fill="#FFFFFF">{label}</text>
    </g>""")
    else:
        parts.append(f'    <text x="{(x0 + x1) / 2:.1f}" y="{(top + base) / 2:.1f}" text-anchor="middle" '
                     f'class="sans" font-size="12" fill="{SUBTLE}">暂无公开贡献记录</text>')
    parts.append("  </g>")
    return "\n".join(parts)


def lang_card(x, y, w, h, langs):
    parts = [f"""
  <g class="rise" style="animation-delay:0.45s">
    <rect x="{x}" y="{y}" width="{w}" height="{h}" rx="18" fill="url(#card)" stroke="{BORDER}" stroke-width="1.2"/>
    {icon("code", x + 24, y + 22, "#2563EB")}
    <text x="{x + 46}" y="{y + 33}" class="mono" font-size="10.5" font-weight="600" letter-spacing="1.2" fill="{MUTED}">LANGUAGES</text>
    <text x="{x + 24}" y="{y + 60}" class="sans" font-size="15.5" font-weight="700" fill="{INK}">语言构成</text>
    <text x="{x + w - 24}" y="{y + 60}" text-anchor="end" class="mono" font-size="9.5" fill="{SUBTLE}">BY CODE SIZE</text>"""]

    bx, bw, by, bh = x + 24, w - 48, y + 80, 10
    if not langs:
        parts.append(f'    <rect x="{bx}" y="{by}" width="{bw}" height="{bh}" rx="5" fill="#F1F5F9"/>')
        parts.append(f'    <text x="{x + w / 2}" y="{y + 150}" text-anchor="middle" class="sans" font-size="12" fill="{SUBTLE}">暂无语言数据</text>')
        parts.append("  </g>")
        return "\n".join(parts)

    parts.append(f'    <clipPath id="barClip"><rect x="{bx}" y="{by}" width="{bw}" height="{bh}" rx="5"/></clipPath>')
    parts.append(f'    <g clip-path="url(#barClip)">')
    cx = bx
    for i, (_, color, pct) in enumerate(langs):
        sw = bw * pct if i < len(langs) - 1 else bx + bw - cx
        parts.append(f'      <rect x="{cx:.1f}" y="{by}" width="{max(sw, 0):.1f}" height="{bh}" fill="{color}"/>')
        if i < len(langs) - 1:
            parts.append(f'      <rect x="{cx + sw - 1:.1f}" y="{by}" width="2" height="{bh}" fill="#FFFFFF"/>')
        cx += sw
    parts.append("    </g>")

    top_pct = langs[0][2]
    for i, (name, color, pct) in enumerate(langs):
        ry = y + 120 + i * 24
        short_name = name if len(name) <= 12 else name[:11] + "…"
        track_x, track_w = x + 136, w - 136 - 72
        fill_w = max(track_w * pct / top_pct, 4)
        parts.append(f"""    <circle cx="{x + 29}" cy="{ry - 4}" r="4" fill="{color}"/>
    <text x="{x + 42}" y="{ry}" class="sans" font-size="12.5" font-weight="500" fill="{TEXT}">{escape(short_name)}</text>
    <rect x="{track_x}" y="{ry - 6}" width="{track_w}" height="4" rx="2" fill="#F1F5F9"/>
    <rect x="{track_x}" y="{ry - 6}" width="{fill_w:.1f}" height="4" rx="2" fill="{color}" opacity="0.85"/>
    <text x="{x + w - 24}" y="{ry}" text-anchor="end" class="mono" font-size="11" font-weight="600" fill="#52525B">{pct * 100:.1f}%</text>""")
    parts.append("  </g>")
    return "\n".join(parts)


def render(s: dict, motion: bool = True) -> str:
    W, H = 860, 376
    updated = datetime.now(CST).strftime("%m-%d")
    tw, gap = 201, 16
    tiles = [
        ("CONTRIBUTIONS", fmt(s["total"]), "", "过去一年公开贡献", "calendar", MAPLE, "#FFF1F2"),
        ("CURRENT STREAK", fmt(s["current_streak"]), "天", f"最长连续 {s['longest_streak']} 天", "flame", "#EA580C", "#FFF7ED"),
        ("COMMITS", fmt(s["commits"]), "", f"PR {s['prs']} · Issue {s['issues']} · Review {s['reviews']}", "commit", "#2563EB", "#EFF6FF"),
        ("PUBLIC REPOS", fmt(s["repos"]), "", f"Stars {s['stars']} · 关注者 {s['followers']}", "repo", "#059669", "#ECFDF5"),
    ]
    tiles_svg = "".join(
        kpi_tile(4 + i * (tw + gap), 4, tw, 104, 0.05 + i * 0.07, *t) for i, t in enumerate(tiles)
    )
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-labelledby="t d">
  <title id="t">GitHub 数据概览 · @{escape(s['login'])}</title>
  <desc id="d">过去一年 {s['total']} 次贡献，当前连续 {s['current_streak']} 天，{s['commits']} 次提交，获得 {s['stars']} 颗星。</desc>
  <defs>
    <linearGradient id="card" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#FFFFFF"/>
      <stop offset="100%" stop-color="#FAFBFD"/>
    </linearGradient>
    <linearGradient id="barFill" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#FB7185"/>
      <stop offset="100%" stop-color="#FECDD3"/>
    </linearGradient>
    <linearGradient id="barPeak" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#BE123C"/>
      <stop offset="100%" stop-color="{MAPLE}"/>
    </linearGradient>
  </defs>
  <style>
    .sans {{ font-family: {FONT_SANS}; }}
    .mono {{ font-family: {FONT_MONO}; }}
    .rise {{ animation: rise 0.7s cubic-bezier(0.2, 0.8, 0.2, 1) both; }}
    .grow {{ transform-box: fill-box; transform-origin: 50% 100%; animation: grow 0.7s cubic-bezier(0.2, 0.8, 0.2, 1) both; }}
    .pop {{ animation: fade 0.5s ease-out 1.6s both; }}
    @keyframes rise {{ from {{ opacity: 0; transform: translateY(8px); }} to {{ opacity: 1; transform: translateY(0); }} }}
    @keyframes grow {{ from {{ transform: scaleY(0); }} to {{ transform: scaleY(1); }} }}
    @keyframes fade {{ from {{ opacity: 0; }} to {{ opacity: 1; }} }}
    @media (prefers-reduced-motion: reduce) {{
      .rise, .grow, .pop {{ animation: none !important; }}
    }}
    {'' if motion else '.rise, .grow, .pop { animation: none !important; }'}
  </style>
{tiles_svg}
{trend_card(4, 124, 532, 248, s["weeks"], updated)}
{lang_card(552, 124, 304, 248, s["langs"])}
</svg>
"""


def main():
    ap = argparse.ArgumentParser(description="生成雪白风格 GitHub 数据看板 SVG")
    ap.add_argument("--output", default="assets/stats-snow.svg")
    ap.add_argument("--fixture", help="本地调试用的 GraphQL 响应 JSON")
    ap.add_argument("--no-motion", action="store_true", help="关闭动画（用于静态截图预览）")
    args = ap.parse_args()

    if args.fixture:
        with open(args.fixture, encoding="utf-8") as f:
            payload = json.load(f)
    else:
        token = os.environ.get("GITHUB_TOKEN")
        login = os.environ.get("GH_LOGIN")
        if not token or not login:
            sys.exit("缺少 GITHUB_TOKEN 或 GH_LOGIN 环境变量")
        payload = fetch_live(login, token)

    svg = render(summarize(payload), motion=not args.no_motion)
    os.makedirs(os.path.dirname(args.output) or ".", exist_ok=True)
    with open(args.output, "w", encoding="utf-8", newline="\n") as f:
        f.write(svg)
    print(f"已生成 {args.output}")


if __name__ == "__main__":
    main()
