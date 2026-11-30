from datetime import datetime, timezone

import pytest

from scripts.update_readme import END, START, Probe, count, count_links, count_urls, render, replace_block, status_cell

SITEMAP = """<urlset>
<url><loc>https://apptizo.com/app/gadgetbridge/</loc></url>
<url><loc>https://apptizo.com/app/fossify-files/</loc></url>
<url><loc>https://apptizo.com/es/app/gadgetbridge/</loc></url>
<url><loc>https://apptizo.com/reports/app-trackers-permissions</loc></url>
</urlset>"""


def test_count_urls_only_counts_english_listings():
    assert count_urls(SITEMAP, r"^https://apptizo\.com/app/[^/]+/?$") == 2
    assert count_urls(SITEMAP, r"^https://apptizo\.com/reports/[^/]+/?$") == 1


def test_count_links_ignores_duplicates():
    html = '<a href="/en/guides/a/"></a><a href="/en/guides/a/"></a><a href="/en/guides/b/"></a>'
    assert count_links(html, r'href="/en/guides/([a-z0-9-]+)/"') == 2


def test_status_cell():
    assert status_cell(Probe(ok=True, status=200, ms=120, body="")) == "🟢 200 · 120 ms"
    assert status_cell(Probe(ok=False, status=503, ms=None, body="")) == "🔴 503"
    assert status_cell(Probe(ok=False, status=None, ms=None, body="")) == "🔴 unreachable"


def test_replace_block_keeps_the_rest_of_the_readme():
    readme = f"intro\n{START}\nold\n{END}\noutro"
    assert replace_block(readme, "new") == f"intro\n{START}\nnew\n{END}\noutro"


def test_replace_block_fails_loudly_without_markers():
    with pytest.raises(ValueError):
        replace_block("no markers here", "new")


def test_render_marks_stale_sources_and_missing_values():
    data = {
        "apptizo_status": "🟢 200 · 100 ms",
        "apptizo_listings": 71,
        "apptizo_reports": None,
        "apptizo_stale": True,
        "ngn_status": "🟢 200 · 90 ms",
        "ngn_guides": 4,
        "ngn_resources": 1,
        "portfolio_status": "🟢 200 · 80 ms",
        "topsec_customers": 11935,
        "topsec_tickets": 34,
        "topsec_whatsapp": 32,
        "topsec_online": False,
    }
    out = render(data, datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc))
    assert "**71** app listings" in out
    assert "n/a" in out
    assert "last known" in out
    assert "**11,935** customers" in out
    assert "2026-11-30 12:00 UTC" in out


def test_count_uses_singular_only_for_one():
    assert count(1, "guide", "guides") == "**1** guide"
    assert count(4, "guide", "guides") == "**4** guides"
    assert count(None, "guide", "guides") == "**n/a** guides"


def test_firewall_block_is_not_reported_as_outage():
    assert status_cell(Probe(ok=False, status=403, ms=None, body="")) == "🛡️ 403 · bot shield"
    assert status_cell(Probe(ok=False, status=503, ms=None, body="")) == "🔴 503"
