"""Render the approved profile using public GitHub data and the fixed v3 portrait."""

import argparse
import calendar
import json
import math
import os
import re
from datetime import date, datetime, timezone
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


LOCAL_TIME = ZoneInfo("Asia/Shanghai")
ROOT = Path(__file__).resolve().parents[1]
PALETTES = {
    "dark": {"background": "#161b22", "ink": "#eff4fa", "key": "#edaf7c",
             "accent": "#ffa657", "value": "#aed6f7", "muted": "#9daebe",
             "rule": "#404c59", "dots": "#788da3"},
    "light": {"background": "#f6f8fa", "ink": "#1f2731", "key": "#884320",
              "accent": "#953800", "value": "#124172", "muted": "#596879",
              "rule": "#cad4df", "dots": "#8c9cae"},
}


def account_age(created: date, today: date) -> str:
    months = (today.year - created.year) * 12 + today.month - created.month

    def anniversary(offset):
        year, month = divmod(created.year * 12 + created.month - 1 + offset, 12)
        month += 1
        return date(year, month, min(created.day, calendar.monthrange(year, month)[1]))

    if anniversary(months) > today:
        months -= 1
    years, months_left = divmod(months, 12)
    days = (today - anniversary(months)).days
    return f"{years}y {months_left}m {days}d"


class ContributionHeadings(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_heading = False
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "h2":
            self.in_heading = True

    def handle_endtag(self, tag):
        if tag == "h2":
            self.in_heading = False

    def handle_data(self, data):
        if self.in_heading:
            self.parts.append(data)


def parse_contributions(html: str) -> int:
    headings = ContributionHeadings()
    headings.feed(html)
    match = re.search(r"([0-9][0-9,]*)\s+contributions?\s+in the last year",
                      " ".join(headings.parts))
    if not match:
        raise ValueError("GitHub contribution total is missing; keeping the previous snapshot")
    return int(match.group(1).replace(",", ""))


def fetch(url: str, token: str = "") -> str:
    headers = {"User-Agent": "HaroldHuanrongLIU-profile-update", "Accept-Language": "en-US"}
    if url.startswith("https://api.github.com/"):
        headers.update({"Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2026-03-10"})
        if token:
            headers["Authorization"] = f"Bearer {token}"
    with urlopen(Request(url, headers=headers), timeout=30) as response:
        return response.read().decode("utf-8")


def collect_stats(username: str, now: datetime, token: str = "") -> dict:
    user_path = quote(username, safe="")
    api = f"https://api.github.com/users/{user_path}"
    user = json.loads(fetch(api, token))
    repositories = []
    page = 1
    while True:
        batch = json.loads(fetch(f"{api}/repos?type=owner&per_page=100&page={page}", token))
        repositories.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    originals = [repo for repo in repositories if not repo["fork"]]
    contributions = parse_contributions(fetch(
        f"https://github.com/users/{user_path}/contributions"))
    return {
        "username": username,
        "created_at": user["created_at"],
        "repos": len(originals),
        "forks": len(repositories) - len(originals),
        "stars": sum(repo["stargazers_count"] for repo in originals),
        "followers": user["followers"],
        "contributions": contributions,
        "as_of": now.astimezone(timezone.utc).isoformat(timespec="seconds"),
    }


def render_avatar(avatar: dict, dark: bool) -> str:
    cols, rows, rgb = avatar["cols"], avatar["rows"], avatar["rgb"]
    if cols <= 0 or rows <= 0 or len(rgb) != cols * rows * 3:
        raise ValueError("Invalid avatar dimensions or RGB sample count")
    size = 365 / (cols * 0.6)
    ramp = " .:-=+*#%@"
    output = [f'<g aria-hidden="true" font-size="{size:.6f}" font-weight="700">']
    for y in range(rows):
        spans = []
        for x in range(cols):
            i = (y * cols + x) * 3
            luminance = (.2126 * rgb[i] + .7152 * rgb[i + 1] + .0722 * rgb[i + 2]) / 255
            tone = max(0, min(1, (luminance - .10) / .78))
            # Math.floor(x + .5) matches the approved JavaScript preview's rounding.
            character = ramp[math.floor(math.sqrt(tone if dark else 1 - tone) * 9 + .5)]
            shade = math.floor((120 + 135 * tone if dark else 125 * tone) + .5)
            spans.append(f'<tspan fill="#{shade:02x}{shade:02x}{shade:02x}">{character}</tspan>')
        baseline = 15 + size + y * size * 1.2
        output.append(f'<text x="15" y="{baseline:.6f}" textLength="365" '
                      f'lengthAdjust="spacingAndGlyphs">{"".join(spans)}</text>')
    return "\n".join(output + ["</g>"])


def section(title: str, y: int, x: int, end: int, timestamp: str = "") -> str:
    start = x + len(title) * 10 + 12
    markup = f'<text class="section" x="{x}" y="{y}" font-weight="700">{escape(title)}</text>'
    if timestamp:
        markup += (f'<text class="muted" x="{end}" y="{y}" font-size="15" '
                   f'text-anchor="end">{escape(timestamp)}</text>')
        end -= len(timestamp) * 9 + 12
    return markup + f'<path class="rule" d="M{start} {y - 6}H{end}"/>'


def render_fields(profile: dict, stats: dict, uptime: str, snapshot: datetime,
                  mobile: bool) -> tuple[str, int]:
    x, end = (25, 395) if mobile else (411, 953)
    font_size = 17 if mobile else 16.5
    line = 29 if mobile else 24
    heading_height = line + 4
    char_width = font_size * 0.6
    output = [
        f'<g font-size="{font_size}">',
        f'<text class="muted" x="{x}" y="{44 if mobile else 42}" font-size="16">'
        f'<tspan class="accent" font-weight="700">{escape(profile["header"])}</tspan>'
        '<tspan class="value"> ~ % </tspan>whoami</text>',
        f'<text class="name" x="{x}" y="86" font-size="{28 if mobile else 32}" '
        f'font-weight="700" letter-spacing="-.045em">{escape(profile["name"])}</text>',
        f'<text class="value" x="{x}" y="{121 if mobile else 118}" font-size="18" '
        f'letter-spacing="-.025em">{escape(profile["subtitle"])}</text>',
    ]

    def add_field(key: str, value: str, y: int, left: int, right: int) -> int:
        key_end = left + len(key) * char_width
        value_start = right - len(value) * char_width
        output.append(f'<text class="key" x="{left}" y="{y}">{escape(key)}</text>')
        if value_start - key_end < char_width:
            if not mobile or key_end > right or value_start < left:
                raise ValueError(f"Field does not fit in the profile card: {key}")
            y += line
        elif value_start - key_end > 24:
            output.append(f'<path class="dots" d="M{key_end + 12:.1f} {y - 3}H{value_start - 12:.1f}"/>')
        output.append(f'<text class="value" x="{right}" y="{y}" text-anchor="end">'
                      f'{escape(value)}</text>')
        return y + line

    # On desktop, split the room above the fixed statistics block between sections.
    y = 523 if mobile else 165
    if mobile:
        gap = 30
    else:
        rows = len(profile["fields"]) + len(profile["contact"])
        gap = (453 - y - rows * line - heading_height) // 2
        if gap < 0:
            raise ValueError("Profile content overlaps the statistics section")

    for item in profile["fields"]:
        if item is None:
            y += line
        else:
            y = add_field(*item, y, x, end)
    output.append(section("Contact", y + gap, x, end))
    y += gap + heading_height
    for key, value in profile["contact"]:
        y = add_field(key, value, y, x, end)

    output.append(section("GitHub", y + gap, x, end, snapshot.strftime("%Y-%m-%d %H:%M UTC+8")))
    y += gap + heading_height
    metric_rows = [
        (("Repos", f'{stats["repos"]:,}'), ("Forks", f'{stats["forks"]:,}')),
        (("Stars", f'{stats["stars"]:,}'), ("Followers", f'{stats["followers"]:,}')),
        (("Contributions.1y", f'{stats["contributions"]:,}'), ("Uptime", uptime)),
    ]
    for left, right in metric_rows:
        if mobile:
            y = add_field(*left, y, x, end)
            y = add_field(*right, y, x, end)
        else:
            add_field(*left, y, x, 683)
            y = add_field(*right, y, 716, end)
    height = y + 16 if mobile else 560
    return "\n".join(output + ["</g>"]), height


def render_card(profile: dict, avatar: dict, stats: dict, theme: str, mobile: bool = False) -> str:
    colors = PALETTES[theme]
    snapshot = datetime.fromisoformat(stats["as_of"].replace("Z", "+00:00")).astimezone(LOCAL_TIME)
    created = datetime.fromisoformat(stats["created_at"].replace("Z", "+00:00")).astimezone(LOCAL_TIME)
    uptime = account_age(created.date(), snapshot.date())
    fields, height = render_fields(profile, stats, uptime, snapshot, mobile)
    width = 420 if mobile else 985
    # Frame the original v3 glyph grid without changing its sampling or tonal mapping.
    portrait_box = ('x="97" y="153" width="226" height="329"' if mobile else
                    'x="25" y="25" width="350" height="510"')
    return "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-labelledby="title description" xml:space="preserve">',
        f'<title id="title">{escape(profile["name"])} — GitHub profile</title>',
        f'<desc id="description">{escape(profile["subtitle"])}. ASCII portrait and public GitHub snapshot. '
        'Uptime is the GitHub account age. Repos and Stars exclude forks; Forks is separate. '
        'Contributions.1y is the total displayed by the public GitHub calendar.</desc>',
        '<style>text{font-family:Consolas,"Liberation Mono",monospace;white-space:pre}'
        '.details text{font-family:"SFMono-Regular",Menlo,Consolas,"Liberation Mono",monospace}'
        f'.key{{fill:{colors["key"]}}}.value{{fill:{colors["value"]}}}'
        f'.accent{{fill:{colors["accent"]}}}.muted{{fill:{colors["muted"]}}}'
        f'.rule{{stroke:{colors["rule"]}}}.dots{{stroke:{colors["dots"]};stroke-opacity:.53;'
        'stroke-linecap:round;stroke-width:2.3;stroke-dasharray:0 8}</style>',
        f'<rect width="{width}" height="{height}" rx="15" fill="{colors["background"]}"/>',
        f'<svg {portrait_box} viewBox="15 15 365 531">',
        render_avatar(avatar, theme == "dark"),
        '</svg>',
        f'<g class="details" fill="{colors["ink"]}">{fields}</g></svg>\n',
    ])


def update(root: Path, offline: bool = False) -> dict:
    config = json.loads((root / "profile.json").read_text(encoding="utf-8"))
    assets = root / "assets"
    snapshot_path = assets / "github-stats.json"
    if offline:
        stats = json.loads(snapshot_path.read_text(encoding="utf-8"))
    else:
        stats = collect_stats(config["username"], datetime.now(timezone.utc), os.getenv("GITHUB_TOKEN", ""))
    avatar = json.loads((assets / "avatar.json").read_text(encoding="utf-8"))
    # Fetch and render everything before touching any generated artifact. The workflow
    # publishes all generated files together only after this command has succeeded.
    cards = {f'profile-{theme}{"-mobile" if mobile else ""}.svg':
             render_card(config, avatar, stats, theme, mobile)
             for theme in PALETTES for mobile in (False, True)}
    for filename, svg in cards.items():
        (assets / filename).write_text(svg, encoding="utf-8")
    snapshot_path.write_text(json.dumps(stats, indent=2) + "\n", encoding="utf-8")
    return stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true", help="Regenerate from the saved snapshot")
    args = parser.parse_args()
    try:
        stats = update(ROOT, args.offline)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Profile update failed: {error}\n")
    print(f'Updated profile: {stats["repos"]} non-Fork repos, {stats["forks"]} forks, '
          f'{stats["stars"]} stars; snapshot {stats["as_of"]}')


if __name__ == "__main__":
    main()
