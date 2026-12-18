"""Job sources.

We pull from official, public job feeds - the same endpoints company career pages are built on - plus
free job-board APIs. LinkedIn and Indeed forbid automated scraping in their terms (and block it), so
for those the candidate uses the 'Save to JobPilot' bookmark button while browsing normally, or
pastes a link. Adzuna (optional free key) aggregates many Indeed-style listings legally.
"""
from __future__ import annotations

import html as htmllib
import re
from urllib.parse import urlparse

import httpx

UA = {"User-Agent": "Mozilla/5.0 (JobPilot personal job tracker)", "Accept": "application/json"}


def client() -> httpx.Client:
    return httpx.Client(headers=UA, timeout=25, follow_redirects=True)


def strip_html(s: str) -> str:
    s = htmllib.unescape(s or "")
    s = re.sub(r"<(br|/p|/li|/div|/h\d)[^>]*>", "\n", s, flags=re.I)
    s = re.sub(r"<li[^>]*>", "• ", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = htmllib.unescape(s)
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", s)).strip()


def detect_ats(url: str) -> tuple[str, str, dict] | None:
    """Turn a careers-page URL into (ats, token, extra)."""
    u = url.strip()
    if not u.startswith("http"):
        u = "https://" + u
    p = urlparse(u)
    host, path = p.netloc.lower(), [x for x in p.path.split("/") if x]
    if "greenhouse.io" in host:
        if "for=" in p.query:
            return "greenhouse", re.search(r"for=([\w-]+)", p.query).group(1), {}
        if path:
            return "greenhouse", path[0], {}
    if "lever.co" in host and path:
        return "lever", path[0], {}
    if "ashbyhq.com" in host and path:
        return "ashby", path[0], {}
    if "smartrecruiters.com" in host and path:
        return "smartrecruiters", path[0], {}
    m = re.match(r"([\w-]+)\.(wd\d+)\.myworkdayjobs\.com", host)
    if m:
        site = [x for x in path if not re.match(r"^[a-z]{2}-[A-Z]{2}$", x)]
        return "workday", m.group(1), {"wd": m.group(2), "site": site[0] if site else "External"}
    return None
