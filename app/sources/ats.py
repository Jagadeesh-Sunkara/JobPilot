"""Official company career portals (public JSON feeds)."""
from __future__ import annotations

import json

from . import client, strip_html


def fetch(ats: str, token: str, extra: dict, terms: list[str]) -> list[dict]:
    fn = {"greenhouse": greenhouse, "lever": lever, "ashby": ashby, "smartrecruiters": smartrecruiters, "workday": workday}[ats]
    return fn(token, extra or {}, terms)


def greenhouse(token, extra, terms):
    with client() as c:
        r = c.get(f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs", params={"content": "true"})
        r.raise_for_status()
        name = token
        try:
            name = c.get(f"https://boards-api.greenhouse.io/v1/boards/{token}").json().get("name", token)
        except Exception:
            pass
    out = []
    for j in r.json().get("jobs", []):
        out.append({
            "source": "greenhouse", "ext_id": f"{token}:{j['id']}", "company": name, "title": j.get("title", ""),
            "location": (j.get("location") or {}).get("name", ""), "url": j.get("absolute_url", ""),
            "description": strip_html(j.get("content", "")), "posted_at": j.get("updated_at", ""),
        })
    return out


def lever(token, extra, terms):
    with client() as c:
        r = c.get(f"https://api.lever.co/v0/postings/{token}", params={"mode": "json"})
        r.raise_for_status()
    out = []
    for j in r.json():
        cats = j.get("categories") or {}
        desc = j.get("descriptionPlain") or strip_html(j.get("description", ""))
        for l in j.get("lists", []):
            desc += f"\n\n{l.get('text','')}\n" + strip_html(l.get("content", ""))
        desc += "\n\n" + (j.get("additionalPlain") or "")
        sal = j.get("salaryRange") or {}
        out.append({
            "source": "lever", "ext_id": f"{token}:{j['id']}", "company": token.replace("-", " ").title(),
            "title": j.get("text", ""), "location": cats.get("location", ""), "url": j.get("hostedUrl", ""),
            "apply_url": j.get("applyUrl", ""), "description": desc.strip(),
            "salary": f"${sal.get('min',0):,}–${sal.get('max',0):,}" if sal.get("min") else "",
            "remote": 1 if (j.get("workplaceType") == "remote") else 0, "posted_at": str(j.get("createdAt", "")),
        })
    return out


def ashby(token, extra, terms):
    with client() as c:
        r = c.get(f"https://api.ashbyhq.com/posting-api/job-board/{token}", params={"includeCompensation": "true"})
        r.raise_for_status()
    out = []
    for j in r.json().get("jobs", []):
        if not j.get("isListed", True):
            continue
        comp = (j.get("compensation") or {}).get("compensationTierSummary", "")
        out.append({
            "source": "ashby", "ext_id": f"{token}:{j['id']}", "company": token.replace("-", " ").title(),
            "title": j.get("title", ""), "location": j.get("location", ""), "url": j.get("jobUrl", ""),
            "apply_url": j.get("applyUrl", ""), "description": j.get("descriptionPlain") or strip_html(j.get("descriptionHtml", "")),
            "salary": comp, "remote": 1 if j.get("isRemote") else 0, "posted_at": j.get("publishedAt", ""),
        })
    return out


def smartrecruiters(token, extra, terms):
    out = []
    with client() as c:
        for term in (terms or [""])[:6]:
            r = c.get(f"https://api.smartrecruiters.com/v1/companies/{token}/postings", params={"q": term, "limit": 50, "country": "us"})
            if r.status_code != 200:
                continue
            for j in r.json().get("content", []):
                loc = j.get("location") or {}
                desc = ""
                try:
                    d = c.get(f"https://api.smartrecruiters.com/v1/companies/{token}/postings/{j['id']}").json()
                    secs = (d.get("jobAd") or {}).get("sections") or {}
                    desc = "\n\n".join(strip_html((secs.get(k) or {}).get("text", "")) for k in ("companyDescription", "jobDescription", "qualifications", "additionalInformation"))
                    url = d.get("postingUrl") or d.get("applyUrl") or ""
                except Exception:
                    url = ""
                out.append({
                    "source": "smartrecruiters", "ext_id": f"{token}:{j['id']}", "company": (j.get("company") or {}).get("name", token),
                    "title": j.get("name", ""), "location": ", ".join(x for x in [loc.get("city"), loc.get("region")] if x),
                    "remote": 1 if loc.get("remote") else 0,
                    "url": url or f"https://jobs.smartrecruiters.com/{token}/{j['id']}", "description": desc, "posted_at": j.get("releasedDate", ""),
                })
    return out


def workday(token, extra, terms):
    wd, site = extra.get("wd", "wd1"), extra.get("site", "External")
    base = f"https://{token}.{wd}.myworkdayjobs.com"
    api = f"{base}/wday/cxs/{token}/{site}"
    out, seen = [], set()
    with client() as c:
        for term in (terms or [""])[:6]:
            r = c.post(f"{api}/jobs", json={"appliedFacets": {}, "limit": 20, "offset": 0, "searchText": term},
                       headers={"Content-Type": "application/json"})
            if r.status_code != 200:
                continue
            for j in r.json().get("jobPostings", []):
                path = j.get("externalPath", "")
                if not path or path in seen:
                    continue
                seen.add(path)
                desc, loc = "", j.get("locationsText", "")
                try:
                    d = c.get(f"{api}{path}").json().get("jobPostingInfo", {})
                    desc = strip_html(d.get("jobDescription", ""))
                    loc = d.get("location", loc)
                except Exception:
                    pass
                out.append({
                    "source": "workday", "ext_id": f"{token}:{path}", "company": extra.get("name") or token.title(),
                    "title": j.get("title", ""), "location": loc, "url": f"{base}/{site}{path}", "description": desc,
                    "posted_at": j.get("postedOn", ""),
                })
    return out


# A starter list of well-known US employers by careers platform. Candidates can add any company by
# pasting its careers-page URL in the Companies tab. Wrong/retired tokens are simply skipped.
SEED = [
    ("Airbnb", "greenhouse", "airbnb"), ("Stripe", "greenhouse", "stripe"), ("Figma", "greenhouse", "figma"),
    ("Robinhood", "greenhouse", "robinhood"), ("Coinbase", "greenhouse", "coinbase"), ("Discord", "greenhouse", "discord"),
    ("Dropbox", "greenhouse", "dropbox"), ("Pinterest", "greenhouse", "pinterest"), ("Reddit", "greenhouse", "reddit"),
    ("Lyft", "greenhouse", "lyft"), ("Instacart", "greenhouse", "instacart"), ("GitLab", "greenhouse", "gitlab"),
    ("Cloudflare", "greenhouse", "cloudflare"), ("Datadog", "greenhouse", "datadog"), ("MongoDB", "greenhouse", "mongodb"),
    ("Twilio", "greenhouse", "twilio"), ("Asana", "greenhouse", "asana"), ("Duolingo", "greenhouse", "duolingo"),
    ("Affirm", "greenhouse", "affirm"), ("Chime", "greenhouse", "chime"), ("Brex", "greenhouse", "brex"),
    ("Gusto", "greenhouse", "gusto"), ("Airtable", "greenhouse", "airtable"), ("Anthropic", "greenhouse", "anthropic"),
    ("Databricks", "greenhouse", "databricks"), ("Samsara", "greenhouse", "samsara"), ("Toast", "greenhouse", "toast"),
    ("Okta", "greenhouse", "okta"), ("Squarespace", "greenhouse", "squarespace"), ("Elastic", "greenhouse", "elastic"),
    ("Palantir", "lever", "palantir"), ("Plaid", "ashby", "plaid"),
    ("OpenAI", "ashby", "openai"), ("Ramp", "ashby", "ramp"), ("Notion", "ashby", "notion"), ("Linear", "ashby", "linear"),
    ("Replit", "ashby", "replit"),
    ("Visa", "smartrecruiters", "Visa"), ("Bosch", "smartrecruiters", "BoschGroup"),
    ("NVIDIA", "workday", "nvidia", {"wd": "wd5", "site": "NVIDIAExternalCareerSite", "name": "NVIDIA"}),
    ("Salesforce", "workday", "salesforce", {"wd": "wd12", "site": "External_Career_Site", "name": "Salesforce"}),
]
