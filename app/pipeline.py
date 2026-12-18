"""Discovery -> scoring -> queue -> tailored documents -> apply -> track."""
from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime, timedelta

from . import db, knowledge as K, render, resume as R
from .sources import ats, boards

STAGES = ["ready", "applying", "needs_you", "applied", "assessment", "interview", "offer", "rejected", "failed", "withdrawn"]
STAGE_RANK = {s: i for i, s in enumerate(["ready", "applying", "needs_you", "failed", "applied", "assessment", "interview", "offer"])}

progress = {"running": False, "step": "", "found": 0, "new": 0, "errors": [], "finished_at": None}
_prep_lock = threading.Lock()

STOP = {"junior", "senior", "sr", "jr", "i", "ii", "iii", "iv", "lead", "staff", "principal", "entry", "level", "associate", "the", "of", "and", "&", "-", "new", "grad"}
SYN = {"developer": "engineer", "swe": "engineer", "programmer": "engineer", "analytics": "analyst", "mgr": "manager", "pm": "product"}


def _toks(s: str) -> set[str]:
    t = re.findall(r"[a-z][a-z+#./]*", (s or "").lower())
    return {SYN.get(x, x) for x in t if x not in STOP}


def target_terms() -> list[dict]:
    roles = db.get("roles", []) or []
    sel = [r for r in roles if r.get("selected")]
    return sel or roles[:8]


def title_fit(title: str, roles: list[dict]) -> tuple[float, str]:
    jt = _toks(title)
    best, name = 0.0, ""
    for r in roles:
        for cand in [r.get("title", "")] + list(r.get("search_terms") or []):
            rt = _toks(cand)
            if not rt:
                continue
            s = len(rt & jt) / len(rt)
            if s > best:
                best, name = s, r.get("title", "")
    return best, name


def score_job(job: dict, ctx: dict) -> tuple[int, dict, str, str]:
    profile, have, yrs, roles = ctx["profile"], ctx["skills"], ctx["years"], ctx["roles"]
    jd = job.get("description") or ""
    tf, role = title_fit(job.get("title", ""), roles)
    want = set(K.extract_skills(jd + " " + job.get("title", "")))
    sk = len(want & have) / max(len(want), 1) if want else 0.5
    need = K.years_required(jd)
    jl = K.title_level(job.get("title", ""))
    cand_l = 0 if yrs < 1 else (1 if yrs < 3 else (2 if yrs < 6 else 4))
    lvl = 1.0
    if need is not None and need > yrs + 1:
        lvl -= min(0.8, (need - yrs - 1) * 0.15)
    if jl > cand_l:
        lvl -= min(0.7, (jl - cand_l) * 0.25)
    lvl = max(lvl, 0)
    t_low = (job.get("title") or "").lower()
    student = profile.get("situation") == "student"
    if re.search(r"\bintern(ship)?\b|\bco-?op\b", t_low) and not student:
        lvl *= 0.3  # already graduated - internships are usually closed to non-students
    has_phd = any(re.search(r"ph\.?d|doctor", (e or "").lower()) for e in ctx.get("degrees", []))
    if re.search(r"\bph\.?d\b", t_low) and not has_phd:
        lvl *= 0.3
    loc = 1.0
    if not K.is_us_location(job.get("location", "")):
        loc = 0.0
    else:
        pref = (profile.get("remote") or "any").lower()
        is_remote = job.get("remote") or "remote" in (job.get("location") or "").lower()
        wanted = [x.strip().lower() for x in (profile.get("locations") or "").split(";") if x.strip()]
        if pref == "remote" and not is_remote:
            loc = 0.4
        elif wanted and not is_remote and not any(w.split(",")[0] in (job.get("location") or "").lower() for w in wanted):
            loc = 0.6 if profile.get("relocate") == "yes" else 0.35
    spons = K.sponsorship_signal(jd)
    score = 100 * (0.35 * tf + 0.40 * sk + 0.10 * lvl + 0.15 * loc) * (0.5 + 0.5 * lvl)
    # Sponsorship never hides a job (strong candidates do get exceptions). Only the candidate's own setting
    # can lower it: "include" (default) = no change, "deprioritize" = small nudge down, "hide" = filtered out.
    mode = (db.get("autopilot", {}) or {}).get("sponsorship_mode", "include")
    if profile.get("needs_sponsorship") == "yes" and spons in ("no", "citizen") and mode != "include":
        score *= 0.85 if spons == "no" else 0.6
    detail = {"title": round(tf, 2), "skills": round(sk, 2), "level": round(lvl, 2), "location": round(loc, 2),
              "years_required": need, "matched": sorted(want & have)[:20], "missing": sorted(want - have)[:20]}
    return int(round(score)), detail, spons, role


def _ctx() -> dict:
    master = db.get("master_resume", {}) or {}
    return {"profile": db.get("profile", {}) or {}, "skills": set(K.extract_skills(R.resume_plaintext(master))) if master else set(),
            "years": R.years_experience(master) if master else 0, "roles": target_terms(),
            "degrees": [f"{e.get('degree','')} {e.get('field','')}" for e in (master or {}).get("education", [])]}


def _norm_key(company: str, title: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (company or "").lower()) + "|" + re.sub(r"[^a-z0-9]", "", (title or "").lower())


def save_job(j: dict, ctx: dict) -> int | None:
    if not j.get("title") or not j.get("ext_id"):
        return None
    if db.one("SELECT id FROM jobs WHERE source=? AND ext_id=?", (j["source"], j["ext_id"])):
        return None
    key = _norm_key(j.get("company"), j.get("title"))
    for row in db.q("SELECT id, company, title FROM jobs WHERE lower(company)=lower(?)", (j.get("company", ""),)):
        if _norm_key(row["company"], row["title"]) == key:
            return None  # same role already found via another source
    score, detail, spons, role = score_job(j, ctx)
    return db.ex(
        "INSERT INTO jobs(source,ext_id,company,title,location,remote,url,apply_url,description,salary,posted_at,found_at,score,score_detail,sponsorship,matched_role,status) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (j["source"], j["ext_id"], j.get("company", ""), j.get("title", ""), j.get("location", ""), int(j.get("remote") or 0),
         j.get("url", ""), j.get("apply_url", ""), j.get("description", ""), j.get("salary", ""), str(j.get("posted_at", "")),
         db.now(), score, json.dumps(detail), spons, role, "new"),
    )


def rescore_all() -> int:
    ctx = _ctx()
    n = 0
    for j in db.q("SELECT * FROM jobs WHERE status IN ('new','saved')"):
        score, detail, spons, role = score_job(j, ctx)
        db.ex("UPDATE jobs SET score=?, score_detail=?, sponsorship=?, matched_role=? WHERE id=?", (score, json.dumps(detail), spons, role, j["id"]))
        n += 1
    return n


def seed_companies() -> None:
    if db.get("companies_seeded"):
        return
    for item in ats.SEED:
        name, kind, token = item[:3]
        extra = item[3] if len(item) > 3 else {}
        db.ex("INSERT OR IGNORE INTO companies(name,ats,token,extra) VALUES(?,?,?,?)", (name, kind, token, json.dumps(extra)))
    db.put("companies_seeded", True)


def discover() -> dict:
    if progress["running"]:
        return progress
    progress.update(running=True, step="Starting", found=0, new=0, errors=[], finished_at=None)
    try:
        ctx = _ctx()
        roles = ctx["roles"]
        if not roles:
            progress["errors"].append("Pick target roles first (Roles tab).")
            return progress
        terms = []
        for r in roles:
            for t in [r.get("title", "")] + list(r.get("search_terms") or [])[:1]:
                t = re.sub(r"^(junior|senior|sr\.?|jr\.?)\s+", "", t, flags=re.I).strip()
                if t and t.lower() not in [x.lower() for x in terms]:
                    terms.append(t)
        terms = terms[:10]
        keys = db.get("source_keys", {}) or {}
        keys = {**keys, "adzuna_key": db.get_secret("adzuna_key"), "usajobs_key": db.get_secret("usajobs_key"),
                "locations": [x.strip() for x in (ctx["profile"].get("locations") or "").split(";") if x.strip()]}
        enabled_boards = db.get("boards_enabled", {"remotive": True, "jobicy": True, "adzuna": True, "usajobs": True})

        def keep(j):
            tf, _ = title_fit(j.get("title", ""), roles)
            return tf >= 0.6 and K.is_us_location(j.get("location", ""))

        for comp in db.q("SELECT * FROM companies WHERE enabled=1"):
            progress["step"] = f"Checking {comp['name']} careers page"
            try:
                extra = json.loads(comp["extra"] or "{}")
                extra.setdefault("name", comp["name"])
                jobs = ats.fetch(comp["ats"], comp["token"], extra, terms)
                hits = [j for j in jobs if keep(j)]
                for j in hits:
                    if not j.get("company") or j["company"].lower() == comp["token"].lower():
                        j["company"] = comp["name"]
                    progress["found"] += 1
                    if save_job(j, ctx):
                        progress["new"] += 1
                db.ex("UPDATE companies SET last_scraped=?, last_status=? WHERE id=?", (db.now(), f"ok - {len(jobs)} open, {len(hits)} match", comp["id"]))
            except Exception as e:  # noqa: BLE001
                db.ex("UPDATE companies SET last_scraped=?, last_status=? WHERE id=?", (db.now(), f"error: {str(e)[:80]}", comp["id"]))
        for name, fn in boards.BOARDS.items():
            if not enabled_boards.get(name, True):
                continue
            for t in terms:
                progress["step"] = f"Searching {name} for '{t}'"
                try:
                    for j in fn(t, keys):
                        if keep(j):
                            progress["found"] += 1
                            if save_job(j, ctx):
                                progress["new"] += 1
                except Exception as e:  # noqa: BLE001
                    progress["errors"].append(f"{name}: {str(e)[:100]}")
                time.sleep(0.4)
        db.put("last_discovery", db.now())
        db.log(f"Job search finished: {progress['found']} matching postings, {progress['new']} new.")
    finally:
        progress.update(running=False, step="Done", finished_at=db.now())
    return progress


# ------------------------------------------------------------------ applications


def app_with_job(app_id: int) -> dict | None:
    a = db.one("SELECT * FROM applications WHERE id=?", (app_id,))
    if not a:
        return None
    a["job"] = db.one("SELECT * FROM jobs WHERE id=?", (a["job_id"],))
    return a


def queue_job(job_id: int) -> int:
    row = db.one("SELECT id FROM applications WHERE job_id=?", (job_id,))
    if row:
        return row["id"]
    app_id = db.ex("INSERT INTO applications(job_id,stage,created_at,last_update) VALUES(?,?,?,?)", (job_id, "ready", db.now(), db.now()))
    db.ex("UPDATE jobs SET status='queued' WHERE id=?", (job_id,))
    db.event(app_id, "queued", "Added to apply queue")
    return app_id


def prepare(app_id: int, force: bool = False) -> dict:
    """Tailored resume (PDF + DOCX) + cover letter (PDF) for one application."""
    from .browser import worker

    with _prep_lock:
        a = app_with_job(app_id)
        if not a:
            raise ValueError("not found")
        if a["resume_pdf"] and not force:
            return a
        master = db.get("master_resume")
        if not master:
            raise ValueError("Create the master resume first.")
        profile = db.get("profile", {}) or {}
        job = a["job"]
        tailored, mode = R.tailor(master, job, profile)
        letter = R.cover_letter(tailored, job, profile)
        kw = R.keyword_report(tailored, job.get("description", ""))
        kw["mode"] = mode
        save_documents(app_id, tailored, letter)
        db.ex("UPDATE applications SET keywords=?, last_update=? WHERE id=?", (json.dumps(kw), db.now(), app_id))
        db.event(app_id, "tailored", f"Resume tailored ({'AI' if mode == 'ai' else 'rules'}) - keyword coverage {kw['coverage']}%")
        return app_with_job(app_id)


def save_documents(app_id: int, tailored: dict, letter: str) -> None:
    from .browser import worker

    a = app_with_job(app_id)
    job = a["job"]
    template = (db.get("profile", {}) or {}).get("template", "modern")
    folder = R.files_dir_for(app_id)
    name = re.sub(r"[^A-Za-z0-9]+", "_", tailored["basics"].get("name") or "Resume").strip("_")
    comp = re.sub(r"[^A-Za-z0-9]+", "", job.get("company") or "Company")[:30]
    pdf = folder / f"{name}_Resume_{comp}.pdf"
    docx = folder / f"{name}_Resume_{comp}.docx"
    cl = folder / f"{name}_CoverLetter_{comp}.pdf"
    worker().submit(worker().pdf(render.resume_html(tailored, template), pdf)).result(120)
    render.resume_docx(tailored, docx)
    worker().submit(worker().pdf(render.letter_html(letter, tailored), cl)).result(120)
    db.ex("UPDATE applications SET resume_json=?, resume_pdf=?, resume_docx=?, cover_letter=?, cover_pdf=?, last_update=? WHERE id=?",
          (json.dumps(tailored), str(pdf), str(docx), letter, str(cl), db.now(), app_id))


def mark_applied(app_id: int, how: str = "") -> dict:
    db.ex("UPDATE applications SET stage='applied', applied_at=?, last_update=?, follow_up_at=?, failed_reason=NULL WHERE id=?",
          (db.now(), db.now(), (datetime.now() + timedelta(days=7)).date().isoformat(), app_id))
    db.event(app_id, "applied", how)
    return {"ok": True, "submitted": True}


def mark_failed(app_id: int, reason: str) -> dict:
    db.ex("UPDATE applications SET stage='failed', failed_at=?, failed_reason=?, last_update=? WHERE id=?", (db.now(), reason, db.now(), app_id))
    db.event(app_id, "failed", reason)
    return {"ok": False, "reason": reason}


def needs_you(app_id: int, why: str) -> None:
    db.ex("UPDATE applications SET stage='needs_you', failed_reason=?, last_update=? WHERE id=?", (why, db.now(), app_id))
    db.event(app_id, "needs_you", why)


def set_stage(app_id: int, stage: str, note: str = "", source: str = "you") -> None:
    a = db.one("SELECT stage FROM applications WHERE id=?", (app_id,))
    if not a:
        return
    sets = "stage=?, last_update=?"
    args = [stage, db.now()]
    if stage == "applied":
        return mark_applied(app_id, note or "Marked applied") and None
    if stage == "failed":
        mark_failed(app_id, note or "Marked as couldn't apply")
        return
    db.ex(f"UPDATE applications SET {sets} WHERE id=?", (*args, app_id))
    db.event(app_id, f"stage:{stage}", f"{note} ({source})".strip())


# ------------------------------------------------------------------ dashboard


def _day(ts: str | None) -> str:
    return (ts or "")[:10]


def stats() -> dict:
    today = datetime.now().date().isoformat()
    apps = db.q("SELECT a.*, j.company, j.title, j.source, j.score FROM applications a JOIN jobs j ON j.id=a.job_id")
    by_stage: dict[str, int] = {}
    for a in apps:
        by_stage[a["stage"]] = by_stage.get(a["stage"], 0) + 1
    applied_ever = [a for a in apps if a["applied_at"]]
    days = [(datetime.now().date() - timedelta(days=i)).isoformat() for i in range(13, -1, -1)]
    series = [{"day": d, "applied": sum(1 for a in applied_ever if _day(a["applied_at"]) == d),
               "failed": sum(1 for a in apps if a["stage"] == "failed" and _day(a["failed_at"]) == d)} for d in days]
    responded = [a for a in applied_ever if a["stage"] in ("assessment", "interview", "offer", "rejected")]
    interviews = [a for a in apps if a["stage"] in ("interview", "offer")]
    follow = [a for a in apps if a["stage"] == "applied" and a["follow_up_at"] and a["follow_up_at"] <= today]
    funnel = [
        {"label": "Jobs found", "n": (db.one("SELECT COUNT(*) n FROM jobs") or {"n": 0})["n"]},
        {"label": "Queued / tailored", "n": len(apps)},
        {"label": "Applied", "n": len(applied_ever)},
        {"label": "Responses", "n": len(responded)},
        {"label": "Assessments", "n": sum(1 for a in applied_ever if a["stage"] in ("assessment", "interview", "offer")) },
        {"label": "Interviews", "n": len(interviews)},
        {"label": "Offers", "n": by_stage.get("offer", 0)},
    ]
    profile = db.get("profile", {}) or {}
    target = int((db.get("autopilot", {}) or {}).get("daily_target", 15))
    return {
        "today": {
            "applied": sum(1 for a in applied_ever if _day(a["applied_at"]) == today),
            "failed": sum(1 for a in apps if a["stage"] == "failed" and _day(a["failed_at"]) == today),
            "needs_you": by_stage.get("needs_you", 0),
            "ready": by_stage.get("ready", 0),
            "new_jobs": (db.one("SELECT COUNT(*) n FROM jobs WHERE substr(found_at,1,10)=?", (today,)) or {"n": 0})["n"],
            "target": target,
        },
        "totals": {
            "applied": len(applied_ever), "interviews": len(interviews), "assessments": by_stage.get("assessment", 0),
            "offers": by_stage.get("offer", 0), "rejected": by_stage.get("rejected", 0), "failed": by_stage.get("failed", 0),
            "response_rate": round(100 * len(responded) / len(applied_ever)) if applied_ever else 0,
            "interview_rate": round(100 * len(interviews) / len(applied_ever)) if applied_ever else 0,
            "streak": _streak(applied_ever),
        },
        "by_stage": by_stage,
        "series": series,
        "funnel": funnel,
        "follow_ups": [{"id": a["id"], "company": a["company"], "title": a["title"], "applied_at": a["applied_at"]} for a in follow][:10],
        "needs_you": [{"id": a["id"], "company": a["company"], "title": a["title"], "why": a["failed_reason"]} for a in apps if a["stage"] == "needs_you"][:10],
        "failed_today": [{"id": a["id"], "company": a["company"], "title": a["title"], "why": a["failed_reason"]} for a in apps if a["stage"] == "failed" and _day(a["failed_at"]) == today][:10],
        "emails": db.q("SELECT e.*, j.company FROM emails e LEFT JOIN applications a ON a.id=e.app_id LEFT JOIN jobs j ON j.id=a.job_id ORDER BY e.ts DESC LIMIT 8"),
        "activity": db.q("SELECT * FROM activity WHERE level!='debug' ORDER BY id DESC LIMIT 12"),
        "situation": profile.get("situation", ""),
        "name": profile.get("first_name", ""),
        "last_discovery": db.get("last_discovery"),
        "last_email_sync": db.get("last_email_sync"),
    }


def _streak(applied: list[dict]) -> int:
    days = {_day(a["applied_at"]) for a in applied}
    n, d = 0, datetime.now().date()
    if d.isoformat() not in days:
        d -= timedelta(days=1)
    while d.isoformat() in days:
        n += 1
        d -= timedelta(days=1)
    return n


# ------------------------------------------------------------------ autopilot


def pick_jobs(room: int, min_score: int, sponsor_block: str = "") -> list[dict]:
    """Best-scoring new jobs, with a recruiter's spacing rules: at most 2 applications per company per day
    (more looks like spam to the same recruiter), and companies applied to in the last 14 days are skipped
    unless the match is very strong (85+)."""
    if room <= 0:
        return []
    today = datetime.now().date().isoformat()
    per_co = {r["company"].lower(): r["n"] for r in db.q(
        "SELECT j.company, COUNT(*) n FROM applications a JOIN jobs j ON j.id=a.job_id WHERE substr(a.created_at,1,10)=? GROUP BY j.company", (today,))}
    recent = {r["company"].lower() for r in db.q(
        "SELECT DISTINCT j.company FROM applications a JOIN jobs j ON j.id=a.job_id WHERE a.applied_at >= ?",
        ((datetime.now() - timedelta(days=14)).isoformat(),))}
    picks = []
    for p in db.q(f"SELECT id, company, score FROM jobs WHERE status='new' AND score>=?{sponsor_block} ORDER BY score DESC LIMIT 400", (min_score,)):
        co = (p["company"] or "").lower()
        if per_co.get(co, 0) >= 2 or (co in recent and p["score"] < 85):
            continue
        per_co[co] = per_co.get(co, 0) + 1
        picks.append(p)
        if len(picks) >= room:
            break
    return picks


def autopilot_cycle(force_discovery: bool = False) -> str:
    cfg = db.get("autopilot", {}) or {}
    if not cfg.get("enabled") and not force_discovery:
        return "autopilot off"
    last = db.get("last_discovery")
    hours = float(cfg.get("every_hours", 12))
    if force_discovery or not last or (datetime.now().astimezone() - datetime.fromisoformat(last)).total_seconds() > hours * 3600:
        discover()
    if not cfg.get("enabled"):
        return "discovery only"
    profile = db.get("profile", {}) or {}
    target = int(cfg.get("daily_target", 15))
    min_score = int(cfg.get("min_score", 60))
    s = stats()["today"]
    room = max(0, target - s["applied"] - s["ready"] - s["needs_you"])
    hide = profile.get("needs_sponsorship") == "yes" and cfg.get("sponsorship_mode") == "hide"
    sponsor_block = " AND sponsorship NOT IN ('no','citizen')" if hide else ""
    # a laptop CPU needs ~10 minutes per tailored application: work in small batches (prepare, apply, repeat
    # on the next scheduler tick) so the first applications go out quickly and email sync isn't held up for hours
    picks = pick_jobs(min(room, int(cfg.get("batch", 5))), min_score, sponsor_block)
    for p in picks:
        app_id = queue_job(p["id"])
        try:
            prepare(app_id)
        except Exception as e:  # noqa: BLE001
            db.log(f"Could not prepare documents for application #{app_id}: {e}", "error")
    if picks:
        db.log(f"Autopilot queued {len(picks)} best-match jobs (score >= {min_score}) with tailored resumes.")
    if cfg.get("auto_apply"):
        run_apply_queue(limit=int(cfg.get("batch", 5)))
    return f"queued {len(picks)}"


def run_apply_queue(limit: int = 5) -> int:
    from .browser import worker

    cfg = db.get("autopilot", {}) or {}
    ready = db.q("SELECT id FROM applications WHERE stage='ready' ORDER BY id LIMIT ?", (limit,))
    for r in ready:
        try:
            prepare(r["id"])
            worker().submit(worker().apply(r["id"], bool(cfg.get("auto_submit")))).result(1800)
        except Exception as e:  # noqa: BLE001
            mark_failed(r["id"], f"Could not start application: {str(e)[:120]}")
    return len(ready)
