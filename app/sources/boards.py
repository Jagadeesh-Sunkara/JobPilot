"""Free job-board APIs (keyword search)."""
from __future__ import annotations

import json
import re

from . import client, strip_html


def remotive(term: str, keys: dict) -> list[dict]:
    with client() as c:
        r = c.get("https://remotive.com/api/remote-jobs", params={"search": term, "limit": 40})
        r.raise_for_status()
    return [{
        "source": "remotive", "ext_id": str(j["id"]), "company": j.get("company_name", ""), "title": j.get("title", ""),
        "location": j.get("candidate_required_location", "Remote"), "remote": 1, "url": j.get("url", ""),
        "description": strip_html(j.get("description", "")), "salary": j.get("salary", ""), "posted_at": j.get("publication_date", ""),
    } for j in r.json().get("jobs", [])]


def jobicy(term: str, keys: dict) -> list[dict]:
    with client() as c:
        r = c.get("https://jobicy.com/api/v2/remote-jobs", params={"count": 50, "geo": "usa", "tag": term})
        if r.status_code != 200:
            return []
    return [{
        "source": "jobicy", "ext_id": str(j["id"]), "company": j.get("companyName", ""), "title": strip_html(j.get("jobTitle", "")),
        "location": j.get("jobGeo", "USA"), "remote": 1, "url": j.get("url", ""),
        "description": strip_html(j.get("jobDescription", "")), "posted_at": j.get("pubDate", ""),
        "salary": f"${j['annualSalaryMin']:,}–${j['annualSalaryMax']:,}" if j.get("annualSalaryMin") and j.get("annualSalaryMax") else "",
    } for j in r.json().get("jobs", [])]


def adzuna(term: str, keys: dict) -> list[dict]:
    """Free key at developer.adzuna.com - aggregates listings from thousands of US job sites."""
    if not keys.get("adzuna_id") or not keys.get("adzuna_key"):
        return []
    out = []
    locs = keys.get("locations") or [""]
    with client() as c:
        for where in locs[:3]:
            r = c.get("https://api.adzuna.com/v1/api/jobs/us/search/1", params={
                "app_id": keys["adzuna_id"], "app_key": keys["adzuna_key"], "what": term, "where": where,
                "results_per_page": 40, "max_days_old": 14, "content-type": "application/json"})
            if r.status_code != 200:
                continue
            for j in r.json().get("results", []):
                sal = f"${int(j['salary_min']):,}–${int(j.get('salary_max') or j['salary_min']):,}" if j.get("salary_min") else ""
                out.append({
                    "source": "adzuna", "ext_id": str(j["id"]), "company": (j.get("company") or {}).get("display_name", ""),
                    "title": strip_html(j.get("title", "")), "location": (j.get("location") or {}).get("display_name", ""),
                    "url": j.get("redirect_url", ""), "description": strip_html(j.get("description", "")), "salary": sal,
                    "posted_at": j.get("created", ""), "partial": 1,
                })
    return out


def usajobs(term: str, keys: dict) -> list[dict]:
    """US federal jobs. Free key at developer.usajobs.gov (needs the email you registered with)."""
    if not keys.get("usajobs_key") or not keys.get("usajobs_email"):
        return []
    with client() as c:
        r = c.get("https://data.usajobs.gov/api/search", params={"Keyword": term, "ResultsPerPage": 40},
                  headers={"Authorization-Key": keys["usajobs_key"], "User-Agent": keys["usajobs_email"], "Host": "data.usajobs.gov"})
        if r.status_code != 200:
            return []
    out = []
    for item in r.json().get("SearchResult", {}).get("SearchResultItems", []):
        d = item.get("MatchedObjectDescriptor", {})
        det = (d.get("UserArea") or {}).get("Details") or {}
        pay = (d.get("PositionRemuneration") or [{}])[0]
        out.append({
            "source": "usajobs", "ext_id": d.get("PositionID", ""), "company": d.get("OrganizationName", ""),
            "title": d.get("PositionTitle", ""), "location": d.get("PositionLocationDisplay", ""), "url": d.get("PositionURI", ""),
            "apply_url": (d.get("ApplyURI") or [""])[0],
            "description": "\n\n".join(x for x in [d.get("QualificationSummary", ""), det.get("MajorDuties", "") if isinstance(det.get("MajorDuties"), str) else "\n".join(det.get("MajorDuties") or []), det.get("Requirements", "")] if x),
            "salary": f"${pay.get('MinimumRange','')}–${pay.get('MaximumRange','')}" if pay else "", "posted_at": d.get("PublicationStartDate", ""),
        })
    return out


BOARDS = {"remotive": remotive, "jobicy": jobicy, "adzuna": adzuna, "usajobs": usajobs}


def from_page(url: str, html: str = "", text: str = "", title: str = "") -> dict:
    """Build a job from any page (LinkedIn/Indeed/company site) the candidate saved or pasted.
    Uses schema.org JobPosting JSON-LD when present (most career sites and job boards include it)."""
    job = {"source": "manual", "ext_id": url or title, "url": url, "title": "", "company": "", "location": "", "description": ""}
    for blob in re.findall(r'<script[^>]+application/ld\+json[^>]*>(.*?)</script>', html or "", re.S | re.I):
        try:
            data = json.loads(blob.strip())
        except json.JSONDecodeError:
            continue
        items = data if isinstance(data, list) else data.get("@graph", [data])
        for it in items:
            if isinstance(it, dict) and it.get("@type") in ("JobPosting", ["JobPosting"]):
                org = it.get("hiringOrganization") or {}
                loc = it.get("jobLocation") or {}
                loc = loc[0] if isinstance(loc, list) and loc else loc
                addr = (loc or {}).get("address") or {}
                job.update({
                    "title": it.get("title", ""), "company": org.get("name", "") if isinstance(org, dict) else str(org),
                    "location": ", ".join(x for x in [addr.get("addressLocality"), addr.get("addressRegion")] if x) or
                                ("Remote" if it.get("jobLocationType") == "TELECOMMUTE" else ""),
                    "description": strip_html(it.get("description", "")), "posted_at": it.get("datePosted", ""),
                    "remote": 1 if it.get("jobLocationType") == "TELECOMMUTE" else 0,
                })
                return job
    # Fallbacks: LinkedIn / Indeed page titles look like "Title - Company - Location | LinkedIn"
    t = re.sub(r"\s*[|\-–]\s*(LinkedIn|Indeed\.com|Indeed|Glassdoor)\s*$", "", title or "")
    m = re.match(r"(.+?)\s+(?:at|[-–|])\s+(.+?)(?:\s+[-–|]\s+(.+))?$", t)
    if m:
        job.update({"title": m.group(1).strip(), "company": m.group(2).strip(), "location": (m.group(3) or "").strip()})
    else:
        job["title"] = t
    job["description"] = (text or strip_html(html))[:30000]
    return job


def fetch_page(url: str) -> dict:
    with client() as c:
        c.headers["Accept"] = "text/html,application/xhtml+xml"
        r = c.get(url)
    m = re.search(r"<title[^>]*>(.*?)</title>", r.text, re.S | re.I)
    return from_page(url, html=r.text, title=strip_html(m.group(1)) if m else "")
