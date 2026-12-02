from base64 import b64encode
from datetime import date, datetime, timedelta, timezone
from html import escape
from html.parser import HTMLParser
import json
from pathlib import Path
import subprocess
from urllib.request import Request, urlopen


ASSETS = Path(__file__).resolve().parents[1] / "assets"
ACTIVITY = {
    "Commits": "commit",
    "Pull requests opened": "pullRequest",
    "Pull requests reviewed": "pullRequestReview",
    "Issues opened": "issue",
}
PALETTES = {
    "github-activity.svg": (
        "#1f2328", "#59636e", "#0969da", "#d0d7de",
        ("#ebedf0", "#9be9a8", "#40c463", "#30a14e", "#216e39"),
    ),
    "github-activity-dark.svg": (
        "#f0f6fc", "#9198a1", "#58a6ff", "#30363d",
        ("#21262d", "#0e4429", "#006d32", "#26a641", "#39d353"),
    ),
}


def api(*args):
    result = subprocess.check_output(["gh", "api", *args], encoding="utf-8")
    return json.loads(result)


def download(url):
    request = Request(url, headers={"User-Agent": "github-profile-activity"})
    with urlopen(request, timeout=30) as response:
        return response.read(), response.headers.get_content_type()


class ContributionCalendar(HTMLParser):
    def __init__(self):
        super().__init__()
        self.days = {}

    def handle_starttag(self, tag, attrs):
        fields = dict(attrs)
        if tag == "td" and "data-date" in fields and "data-level" in fields:
            self.days[date.fromisoformat(fields["data-date"])] = int(fields["data-level"])


def get_stats(login):
    account = api(f"users/{login}")
    avatar, mime = download(account["avatar_url"] + "&s=64")
    if mime not in {"image/png", "image/jpeg", "image/webp", "image/gif"}:
        raise ValueError(f"Unexpected avatar type: {mime}")
    avatar_uri = f"data:{mime};base64,{b64encode(avatar).decode('ascii')}"

    calendar_html, _ = download(f"https://github.com/users/{login}/contributions")
    calendar = ContributionCalendar()
    calendar.feed(calendar_html.decode("utf-8"))
    if not calendar.days:
        raise ValueError("GitHub returned an empty contribution calendar")
    last_day = min(max(calendar.days), datetime.now(timezone.utc).date())
    days = [last_day - timedelta(days=offset) for offset in reversed(range(14))]
    strip = [(day, calendar.days[day]) for day in days]

    fields = "\n".join(
        f"""{kind}ContributionsByRepository(maxRepositories: 100) {{
              repository {{ isPrivate }}
              contributions(first: 1) {{ totalCount }}
            }}"""
        for kind in ACTIVITY.values()
    )
    query = """query($login: String!) {
        user(login: $login) {
            contributionsCollection { %s }
        }
    }""" % fields
    contributions = api("graphql", "-f", f"login={login}", "-f", f"query={query}")[
        "data"
    ]["user"]["contributionsCollection"]
    activity = {
        label: sum(
            entry["contributions"]["totalCount"]
            for entry in contributions[f"{kind}ContributionsByRepository"]
            if not entry["repository"]["isPrivate"]
        )
        for label, kind in ACTIVITY.items()
    }

    repo_pages = api(
        f"users/{login}/repos?type=owner&per_page=100", "--paginate", "--slurp",
    )
    repos = [repo for page in repo_pages for repo in page if not repo["private"]]
    releases = sum(
        not release["draft"]
        for repo in repos
        for page in api(
            f'repos/{repo["full_name"]}/releases?per_page=100', "--paginate", "--slurp",
        )
        for release in page
    )
    repositories = {
        "Public repositories": len(repos),
        "Published releases": releases,
        "Stars received": sum(repo["stargazers_count"] for repo in repos),
        "Forks": sum(repo["forks_count"] for repo in repos),
    }
    return account, avatar_uri, strip, activity, repositories


def render(stats, palette):
    account, avatar, strip, activity, repositories = stats
    ink, muted, accent, border, heat = palette

    def text(x, y, value, size=14, color=ink, bold=False, anchor="start"):
        weight = 600 if bold else 400
        return (
            f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" '
            f'font-weight="{weight}" text-anchor="{anchor}">{escape(str(value))}</text>'
        )

    def section(x, y, title, rows):
        yield text(x, y, title, size=15, color=accent, bold=True)
        for index, (label, count) in enumerate(rows.items(), start=1):
            row_y = y + index * 20
            yield text(x, row_y, label)
            yield text(x + 208, row_y, f"{count:,}", bold=True, anchor="end")

    updated = datetime.now(timezone.utc).strftime("%d %b %Y")
    joined = date.fromisoformat(account["created_at"][:10]).strftime("%b %Y")
    description = "; ".join(
        f"{label}: {count:,}" for label, count in (activity | repositories).items()
    )

    lines = [
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        'width="480" height="255" viewBox="0 0 480 255" role="img" aria-labelledby="title description">',
        '<title id="title">The Open Source Dev on GitHub</title>',
        f'<desc id="description">Public activity over the past year and repository totals. '
        f'{description}. A 14-day contribution strip ends {strip[-1][0]:%d %b %Y}. '
        f'Updated {updated} UTC.</desc>',
        '<defs><clipPath id="avatar"><circle cx="31" cy="30" r="15"/></clipPath></defs>',
        '<g font-family="system-ui, Segoe UI, sans-serif">',
        f'<image x="16" y="15" width="30" height="30" clip-path="url(#avatar)" xlink:href="{avatar}"/>',
        text(54, 29, "The Open Source Dev", size=18, color=accent, bold=True),
        text(54, 46, f"Joined GitHub {joined}", size=12, color=muted),
        text(464, 28, "Last 14 days", size=12, color=muted, anchor="end"),
    ]
    for index, (day, level) in enumerate(strip):
        lines.append(
            f'<rect x="{256 + index * 15}" y="35" width="13" height="13" rx="2" '
            f'fill="{heat[level]}"><title>{day:%d %b %Y}</title></rect>'
        )
    lines.extend([
        f'<path d="M16 65H464 M240 80V185 M16 197H464" stroke="{border}"/>',
        *section(16, 91, "Activity · past year", activity),
        *section(256, 91, "Repository stats", repositories),
        text(16, 220, f'{account["followers"]:,} followers', size=13),
        text(132, 220, f'Following {account["following"]:,}', size=13),
        text(16, 242, "Public GitHub stats", size=11, color=muted),
        text(464, 242, f"Updated {updated} UTC", size=11, color=muted, anchor="end"),
        '</g>',
        '</svg>',
    ])
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    stats = get_stats("The-Open-Source-Dev")
    cards = {name: render(stats, palette) for name, palette in PALETTES.items()}
    for name, card in cards.items():
        (ASSETS / name).write_text(card, encoding="utf-8", newline="\n")
