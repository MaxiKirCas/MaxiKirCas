"""Refresh the live section of the profile README.

Runs on a schedule in GitHub Actions. It checks my production sites, reads
public numbers from them and rewrites the block between the LIVE markers in
README.md. Standard library only, so the job needs no dependencies.

If a source fails, the last known value is kept (data/last.json) and marked as
stale instead of publishing an empty hole.
"""

from __future__ import annotations

import json
import re
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
STATE = ROOT / "data" / "last.json"

START = "<!-- LIVE:START -->"
END = "<!-- LIVE:END -->"

USER_AGENT = "Mozilla/5.0 (compatible; MaxiKirCas-readme-bot/1.0; +https://github.com/MaxiKirCas)"
TIMEOUT_S = 20
BLOCKED = {401, 403, 429}  # answers from a firewall, not from a broken site


@dataclass
class Probe:
    """Result of one HTTP request."""

    ok: bool
    status: int | None
    ms: int | None
    body: str


def fetch(url: str) -> Probe:
    """GET a URL, time it and log the outcome. Never raises."""
    probe = _get(url)
    detail = f"{probe.status} in {probe.ms} ms" if probe.ms is not None else f"failed ({probe.status or probe.body})"
    print(f"GET {url} -> {detail}", file=sys.stderr)
    return probe


def _get(url: str) -> Probe:
    """GET a URL and time it. Failures come back as ok=False."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
            body = response.read().decode("utf-8", errors="replace")
            ms = round((time.perf_counter() - started) * 1000)
            return Probe(ok=200 <= response.status < 400, status=response.status, ms=ms, body=body)
    except urllib.error.HTTPError as error:
        return Probe(ok=False, status=error.code, ms=None, body="")
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        return Probe(ok=False, status=None, ms=None, body=type(error).__name__)


def count_urls(sitemap: str, pattern: str) -> int:
    """Count <loc> entries in a sitemap whose URL matches a regex."""
    locations = re.findall(r"<loc>([^<]+)</loc>", sitemap)
    return sum(1 for url in locations if re.search(pattern, url))


def count_links(html: str, pattern: str) -> int:
    """Count distinct hrefs in an HTML page that match a regex."""
    return len(set(re.findall(pattern, html)))


def status_cell(probe: Probe) -> str:
    if probe.ok and probe.ms is not None:
        return f"🟢 {probe.status} · {probe.ms} ms"
    if probe.status in BLOCKED:
        # The site answered, but its firewall refused the bot: not an outage.
        return f"🛡️ {probe.status} · bot shield"
    if probe.status:
        return f"🔴 {probe.status}"
    return "🔴 unreachable"


def collect(previous: dict) -> dict:
    """Gather every live number. Falls back to the previous run per source."""
    data: dict = {}

    apptizo_home = fetch("https://apptizo.com/")
    apptizo_map = fetch("https://apptizo.com/sitemap.xml")
    data["apptizo_status"] = status_cell(apptizo_home)
    if apptizo_map.ok:
        data["apptizo_listings"] = count_urls(apptizo_map.body, r"^https://apptizo\.com/app/[^/]+/?$")
        data["apptizo_reports"] = count_urls(apptizo_map.body, r"^https://apptizo\.com/reports/[^/]+/?$")
    else:
        data["apptizo_listings"] = previous.get("apptizo_listings")
        data["apptizo_reports"] = previous.get("apptizo_reports")
        data["apptizo_stale"] = True

    ngn_home = fetch("https://nextgamenavigator.com/en/")
    ngn_guides = fetch("https://nextgamenavigator.com/en/guides/")
    ngn_resources = fetch("https://nextgamenavigator.com/en/resources/")
    data["ngn_status"] = status_cell(ngn_home)
    if ngn_guides.ok and ngn_resources.ok:
        data["ngn_guides"] = count_links(ngn_guides.body, r'href="/en/guides/([a-z0-9-]+)/"')
        data["ngn_resources"] = count_links(ngn_resources.body, r'href="/en/resources/([a-z0-9-]+)/"')
    else:
        data["ngn_guides"] = previous.get("ngn_guides")
        data["ngn_resources"] = previous.get("ngn_resources")
        data["ngn_stale"] = True

    portfolio = fetch("https://team.kramaru.es/en/maxi/")
    data["portfolio_status"] = status_cell(portfolio)

    topsec = fetch("https://team.kramaru.es/api/topsec-stats")
    try:
        stats = json.loads(topsec.body) if topsec.ok else None
    except json.JSONDecodeError:
        stats = None
    if stats:
        data["topsec_customers"] = stats.get("totalClientes")
        data["topsec_tickets"] = stats.get("ticketsImpresos")
        data["topsec_whatsapp"] = stats.get("whatsappEnviados")
        data["topsec_online"] = bool(stats.get("online"))
        data["topsec_updated"] = stats.get("updatedAt")
    else:
        for key in ("topsec_customers", "topsec_tickets", "topsec_whatsapp", "topsec_online", "topsec_updated"):
            data[key] = previous.get(key)
        data["topsec_stale"] = True

    return data


def fmt(value: object) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, int):
        return f"{value:,}"
    return str(value)


def count(value: object, singular: str, plural: str) -> str:
    """'**1** guide', '**4** guides', '**n/a** guides'."""
    return f"**{fmt(value)}** {singular if value == 1 else plural}"


def render(data: dict, now: datetime) -> str:
    """Build the markdown that goes between the LIVE markers."""

    def stale(key: str) -> str:
        return " ⚠️ *last known*" if data.get(key) else ""

    shop = "🟢 shop online" if data.get("topsec_online") else "⚪ shop closed / offline"
    rows = [
        "| Product | Status | Live numbers |",
        "| --- | --- | --- |",
        f"| [apptizo.com](https://apptizo.com/) | {data['apptizo_status']} | "
        f"{count(data.get('apptizo_listings'), 'app listing', 'app listings')} · {count(data.get('apptizo_reports'), 'research report', 'research reports')}"
        f"{stale('apptizo_stale')} |",
        f"| [nextgamenavigator.com](https://nextgamenavigator.com/en/) | {data['ngn_status']} | "
        f"{count(data.get('ngn_guides'), 'lab-tested guide', 'lab-tested guides')} · {count(data.get('ngn_resources'), 'catalogued resource', 'catalogued resources')}"
        f"{stale('ngn_stale')} |",
        f"| TopSec POS (dry cleaner) | {shop} | "
        f"**{fmt(data.get('topsec_customers'))}** customers · **{fmt(data.get('topsec_tickets'))}** tickets printed · "
        f"**{fmt(data.get('topsec_whatsapp'))}** WhatsApp notices{stale('topsec_stale')} |",
        f"| [team.kramaru.es](https://team.kramaru.es/en/maxi/) | {data['portfolio_status']} | portfolio |",
    ]
    stamp = now.strftime("%Y-%m-%d %H:%M UTC")
    footer = (
        f"<sub>Last refresh: <b>{stamp}</b> · generated by "
        "<a href=\"scripts/update_readme.py\"><code>scripts/update_readme.py</code></a> "
        "on a GitHub Actions schedule</sub>"
    )
    return "\n".join(rows) + "\n\n" + footer


def replace_block(text: str, block: str) -> str:
    """Swap whatever sits between the markers. Raises if the markers are missing."""
    pattern = re.compile(re.escape(START) + r".*?" + re.escape(END), re.DOTALL)
    if not pattern.search(text):
        raise ValueError("LIVE markers not found in README.md")
    return pattern.sub(lambda _: f"{START}\n{block}\n{END}", text, count=1)


def main() -> int:
    previous = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    data = collect(previous)

    if all(data.get(k) for k in ("apptizo_stale", "ngn_stale", "topsec_stale")):
        print("Every source failed; keeping the README as it is.")
        return 0

    readme = README.read_text(encoding="utf-8")
    README.write_text(replace_block(readme, render(data, datetime.now(timezone.utc))), encoding="utf-8")

    STATE.parent.mkdir(parents=True, exist_ok=True)
    clean = {k: v for k, v in data.items() if not k.endswith("_stale")}
    STATE.write_text(json.dumps(clean, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(clean))
    return 0


if __name__ == "__main__":
    sys.exit(main())
