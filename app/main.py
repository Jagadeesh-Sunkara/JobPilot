"""JobPilot local server. Run:  python -m app.main   (binds to 127.0.0.1 only - never exposed to the network)."""
from __future__ import annotations

import asyncio
import io
import json
import os
import shutil
import threading
import webbrowser
import zipfile
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import Body, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import power, VERSION
from . import db, gmail, knowledge as K, llm, pipeline, render, resume as R
from .sources import boards, detect_ats, ats

PORT = int(os.environ.get("JOBPILOT_PORT", "8765"))
STATIC = db.ROOT / "static"


async def scheduler():
    await asyncio.sleep(20)
    while True:
        try:
            cfg = db.get("autopilot", {}) or {}
            power.keep_awake(bool(cfg.get("enabled")) and cfg.get("keep_awake", True))
            if cfg.get("enabled"):
                await asyncio.to_thread(pipeline.autopilot_cycle)
            g = db.get("gmail", {}) or {}
            last = db.get("last_email_sync")
            mins = float(g.get("every_minutes", 30))
            if g.get("address") and db.get_secret("gmail_app_password") and (
                not last or (datetime.now().astimezone() - datetime.fromisoformat(last)).total_seconds() > mins * 60
            ):
                await asyncio.to_thread(gmail.sync)
        except Exception as e:  # noqa: BLE001
            db.log(f"Scheduler: {e}", "error")
        await asyncio.sleep(120)


@asynccontextmanager
async def lifespan(app):
    pipeline.seed_companies()
    threading.Thread(target=llm.ensure_local_model, daemon=True).start()
    task = asyncio.create_task(scheduler())
    yield
    task.cancel()


app = FastAPI(title="JobPilot", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.middleware("http")
async def no_stale_files(request, call_next):
    # Always revalidate the app's own files, so a new version takes effect without clearing the browser cache.
    resp = await call_next(request)
    if not request.url.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/", response_class=HTMLResponse)
def index():
    return (STATIC / "index.html").read_text(encoding="utf-8")


@app.get("/capture", response_class=HTMLResponse)
def capture_page():
    return (STATIC / "capture.html").read_text(encoding="utf-8")


# ------------------------------------------------------------------ state / profile


@app.get("/api/state")
def state():
    profile = db.get("profile", {}) or {}
    return {
        "profile": profile,
        "has_resume": bool(db.get("resume_text")),
        "has_master": bool(db.get("master_resume")),
        "has_roles": bool(db.get("roles")),
        "onboarded": bool(db.get("onboarded")),
        "ai": llm.config(),
        "version": VERSION,
        "background": BACKGROUND,
        "models": llm.CLAUDE_MODELS,
        "ollama_models": llm.OLLAMA_MODELS,
        "autopilot": db.get("autopilot", {"enabled": False, "daily_target": 15, "min_score": 60, "every_hours": 12, "auto_apply": False, "auto_submit": False, "batch": 5}),
        "gmail": {**(db.get("gmail", {}) or {}), "connected": bool(db.get_secret("gmail_app_password"))},
        "boards_enabled": db.get("boards_enabled", {"remotive": True, "jobicy": True, "adzuna": True, "usajobs": True}),
        "source_keys": {**(db.get("source_keys", {}) or {}), "has_adzuna": bool(db.get_secret("adzuna_key")), "has_usajobs": bool(db.get_secret("usajobs_key"))},
        "situations": K.SITUATIONS,
        "templates": {k: v["label"] for k, v in render.TEMPLATES.items()},
        "data_dir": str(db.DATA_DIR),
    }


@app.post("/api/profile")
def save_profile(p: dict = Body(...)):
    cur = db.get("profile", {}) or {}
    cur.update(p)
    wa = cur.get("work_auth", "")
    if "needs_sponsorship" not in p and wa:
        cur["needs_sponsorship"] = "yes" if wa in ("F-1 OPT", "F-1 STEM OPT", "H-1B", "F-1 (CPT)", "TN", "Other visa") else "no"
    if "authorized" not in p and wa:
        cur["authorized"] = "no" if wa in ("Need visa to work",) else "yes"
    db.put("profile", cur)
    if p.get("finish_onboarding"):
        db.put("onboarded", True)
    return cur


@app.post("/api/resume/upload")
async def upload_resume(file: UploadFile = File(...)):
    data = await file.read()
    if len(data) > 15 * 1024 * 1024:
        raise HTTPException(400, "File too large")
    text = R.extract_text(file.filename, data)
    if len(text.strip()) < 100:
        raise HTTPException(400, "Could not read text from this file. If it is a scanned PDF, upload a Word (.docx) version.")
    dest = db.FILES_DIR / "original"
    dest.mkdir(exist_ok=True)
    (dest / file.filename).write_bytes(data)
    db.put("resume_text", text)
    db.put("resume_file", file.filename)
    parsed = R.heuristic_parse(text)
    b = parsed["basics"]
    prof = db.get("profile", {}) or {}
    first, _, last = (b.get("name") or "").partition(" ")
    for k, v in {"first_name": first, "last_name": last.strip(), "email": b["email"], "phone": b["phone"], "linkedin": b["linkedin"],
                 "github": b["github"], "location": b["location"]}.items():
        if v and not prof.get(k):
            prof[k] = v
    if b.get("location") and "," in b["location"] and not prof.get("city"):
        prof["city"], prof["state"] = [x.strip() for x in b["location"].split(",", 1)]
    db.put("profile", prof)
    return {"chars": len(text), "profile": prof, "preview": text[:1500]}


# ------------------------------------------------------------------ master resume


def _finish_master(master: dict) -> dict:
    prof = db.get("profile", {}) or {}
    b = master["basics"]
    for k, pk in (("email", "email"), ("phone", "phone"), ("linkedin", "linkedin"), ("github", "github")):
        if prof.get(pk):
            b[k] = prof[pk]
    if prof.get("first_name"):
        b["name"] = f"{prof.get('first_name','')} {prof.get('last_name','')}".strip()
    if prof.get("city"):
        b["location"] = f"{prof['city']}, {prof.get('state','')}".strip(", ")
    return master


BACKGROUND = {"master": False, "roles": False}


def _polish_master(started_rev: int):
    """Free local AI is slow on a laptop (minutes), so setup shows the instant rule-based resume and the AI
    version replaces it when ready - unless the candidate edited it in the meantime."""
    BACKGROUND["master"] = True
    try:
        master, mode = R.build_master(db.get("resume_text"), db.get("profile", {}) or {})
        if mode == "ai" and (db.get("master_rev", 0) or 0) == started_rev:
            db.put("master_resume", _finish_master(master))
            db.log("✨ Your free local AI finished polishing your master resume (Master resume page).")
            if not (db.get("roles_edited") or False) and not BACKGROUND["roles"]:
                _polish_roles()
    finally:
        BACKGROUND["master"] = False


def _polish_roles():
    BACKGROUND["roles"] = True
    try:
        roles, mode = R.suggest_roles(db.get("master_resume"), db.get("profile", {}) or {})
        if mode == "ai" and not db.get("roles_edited"):
            for i, r in enumerate(roles):
                r["selected"] = i < 8
            db.put("roles", roles)
            pipeline.rescore_all()
            db.log("✨ AI refined your 30 role suggestions (Target roles page).")
    finally:
        BACKGROUND["roles"] = False


@app.post("/api/master/build")
def build_master(fast: bool = False):
    text = db.get("resume_text")
    if not text:
        raise HTTPException(400, "Upload a resume first")
    if fast and llm.enabled():
        master, mode = R.build_master(text, db.get("profile", {}) or {}, use_ai=False)
        db.put("master_resume", _finish_master(master))
        rev = (db.get("master_rev", 0) or 0) + 1
        db.put("master_rev", rev)
        threading.Thread(target=_polish_master, args=(rev,), daemon=True).start()
        return {"master": master, "mode": "rules", "polishing": True}
    master, mode = R.build_master(text, db.get("profile", {}) or {})
    db.put("master_resume", _finish_master(master))
    db.put("master_rev", (db.get("master_rev", 0) or 0) + 1)
    return {"master": master, "mode": mode}


@app.post("/api/master")
def save_master(m: dict = Body(...)):
    m = R.normalize(m)
    db.put("master_resume", m)
    db.put("master_rev", (db.get("master_rev", 0) or 0) + 1)  # the candidate's edits win over a pending AI polish
    return m


@app.get("/api/master/preview", response_class=HTMLResponse)
def master_preview(template: str = ""):
    m = db.get("master_resume")
    if not m:
        return "<p style='font-family:sans-serif;padding:20px'>No master resume yet.</p>"
    return render.resume_html(m, template or (db.get("profile", {}) or {}).get("template", "modern"))


@app.get("/api/master/download/{kind}")
def master_download(kind: str):
    from .browser import worker

    m = db.get("master_resume")
    if not m:
        raise HTTPException(404)
    name = (m["basics"].get("name") or "Resume").replace(" ", "_")
    out = db.FILES_DIR / "master"
    out.mkdir(exist_ok=True)
    if kind == "pdf":
        p = out / f"{name}_Master_Resume.pdf"
        worker().submit(worker().pdf(render.resume_html(m, (db.get("profile", {}) or {}).get("template", "modern")), p)).result(120)
    else:
        p = out / f"{name}_Master_Resume.docx"
        render.resume_docx(m, p)
    return FileResponse(p, filename=p.name)


@app.get("/api/master/score")
def master_score():
    """Recruiter-style resume checklist."""
    m = db.get("master_resume") or {}
    if not m:
        return {"score": 0, "checks": []}
    bullets = [b for e in m.get("experience", []) for b in e.get("bullets", [])] + [b for p in m.get("projects", []) for b in p.get("bullets", [])]
    quant = sum(1 for b in bullets if any(ch.isdigit() for ch in b))
    weak = sum(1 for b in bullets if b.lower().startswith(("responsible for", "worked on", "helped", "assisted", "duties")))
    b = m.get("basics", {})
    checks = [
        ("Contact: email, phone, city/state", bool(b.get("email") and b.get("phone") and b.get("location"))),
        ("LinkedIn URL included", bool(b.get("linkedin"))),
        ("Summary present (2-3 lines)", 40 < len(m.get("summary", "")) < 600),
        ("At least 8 skills listed", sum(len(g["items"]) for g in m.get("skills", [])) >= 8),
        ("Half or more bullets show a number/metric", bool(bullets) and quant / len(bullets) >= 0.5),
        ("No weak openers ('Responsible for', 'Helped')", weak == 0),
        ("Bullets are concise (< 35 words)", all(len(x.split()) < 35 for x in bullets)),
        ("Education includes dates", all(e.get("end") for e in m.get("education", [])) if m.get("education") else False),
        ("Projects included (important for new grads)", bool(m.get("projects")) or len(m.get("experience", [])) >= 3),
    ]
    return {"score": round(100 * sum(ok for _, ok in checks) / len(checks)), "checks": [{"label": l, "ok": ok} for l, ok in checks],
            "bullets": len(bullets), "quantified": quant}


# ------------------------------------------------------------------ roles


@app.post("/api/roles/suggest")
def suggest_roles(fast: bool = False):
    m = db.get("master_resume")
    if not m:
        raise HTTPException(400, "Create the master resume first")
    db.put("roles_edited", False)
    roles, mode = R.suggest_roles(m, db.get("profile", {}) or {}, use_ai=not fast)
    for i, r in enumerate(roles):
        r["selected"] = i < 8
    db.put("roles", roles)
    return {"roles": roles, "mode": mode}


@app.get("/api/roles")
def get_roles():
    return db.get("roles", []) or []


@app.post("/api/roles")
def save_roles(roles: list = Body(...)):
    db.put("roles", roles)
    untouched = all(bool(r.get("selected")) == (i < 8) for i, r in enumerate(roles)) and not any(r.get("custom") for r in roles)
    db.put("roles_edited", not untouched)  # only a real change stops the AI from refining the list
    threading.Thread(target=pipeline.rescore_all, daemon=True).start()
    return roles


# ------------------------------------------------------------------ jobs


@app.post("/api/jobs/discover")
def discover():
    if pipeline.progress["running"]:
        return pipeline.progress
    threading.Thread(target=pipeline.discover, daemon=True).start()
    return {"started": True}


@app.get("/api/jobs/progress")
def discover_progress():
    return pipeline.progress


@app.get("/api/jobs")
def list_jobs(status: str = "new", q: str = "", min_score: int = 0, sponsor_ok: bool = False, limit: int = 200):
    sql = "SELECT id,source,company,title,location,remote,url,salary,posted_at,found_at,score,score_detail,sponsorship,matched_role,status FROM jobs WHERE 1=1"
    args: list = []
    if status != "all":
        sql += " AND status=?"
        args.append(status)
    if q:
        sql += " AND (title LIKE ? OR company LIKE ? OR location LIKE ?)"
        args += [f"%{q}%"] * 3
    if min_score:
        sql += " AND score>=?"
        args.append(min_score)
    if sponsor_ok:
        sql += " AND sponsorship NOT IN ('no','citizen')"
    sql += " ORDER BY score DESC, id DESC LIMIT ?"
    args.append(limit)
    rows = db.q(sql, args)
    for r in rows:
        r["score_detail"] = json.loads(r["score_detail"] or "{}")
    counts = {r["status"]: r["n"] for r in db.q("SELECT status, COUNT(*) n FROM jobs GROUP BY status")}
    return {"jobs": rows, "counts": counts}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: int):
    j = db.one("SELECT * FROM jobs WHERE id=?", (job_id,))
    if not j:
        raise HTTPException(404)
    j["score_detail"] = json.loads(j["score_detail"] or "{}")
    j["app"] = db.one("SELECT id, stage FROM applications WHERE job_id=?", (job_id,))
    return j


@app.post("/api/jobs/{job_id}/status")
def job_status(job_id: int, body: dict = Body(...)):
    db.ex("UPDATE jobs SET status=? WHERE id=?", (body["status"], job_id))
    return {"ok": True}


@app.post("/api/jobs/{job_id}/queue")
def job_queue(job_id: int, body: dict = Body(default={})):
    app_id = pipeline.queue_job(job_id)
    if body.get("prepare", True):
        try:
            pipeline.prepare(app_id)
        except Exception as e:  # noqa: BLE001
            return {"app_id": app_id, "warning": str(e)}
    return {"app_id": app_id}


@app.post("/api/jobs/import")
def import_job(body: dict = Body(...)):
    url, text = (body.get("url") or "").strip(), (body.get("text") or "").strip()
    if url and not text:
        try:
            j = boards.fetch_page(url)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, f"Could not open that link ({e}). Paste the job description text instead.")
    else:
        j = boards.from_page(url, text=text, title=body.get("title", ""))
    for k in ("title", "company", "location"):
        if body.get(k):
            j[k] = body[k]
    if not j.get("title") or len(j.get("description", "")) < 80:
        raise HTTPException(400, "Couldn't read the job details from that page (LinkedIn/Indeed often need you to be logged in). Paste the description text, title and company instead.")
    j["ext_id"] = url or f"manual-{datetime.now().timestamp()}"
    j["source"] = "linkedin" if "linkedin.com" in url else ("indeed" if "indeed.com" in url else "manual")
    existing = db.one("SELECT id FROM jobs WHERE source=? AND ext_id=?", (j["source"], j["ext_id"]))
    if existing:
        return {"job_id": existing["id"], "existing": True}
    jid = pipeline.save_job(j, pipeline._ctx())
    if not jid:
        row = db.one("SELECT id FROM jobs WHERE lower(company)=lower(?) AND lower(title)=lower(?)", (j.get("company", ""), j["title"]))
        return {"job_id": row["id"] if row else None, "existing": True}
    db.ex("UPDATE jobs SET status='saved' WHERE id=?", (jid,))
    return {"job_id": jid}


@app.post("/api/capture")
def capture(body: dict = Body(...)):
    j = boards.from_page(body.get("url", ""), html=body.get("ld", ""), text=body.get("text", ""), title=body.get("title", ""))
    for k in ("title", "company", "location"):
        if body.get(k):
            j[k] = body[k]
    j["ext_id"] = body.get("url") or j["title"]
    u = body.get("url", "")
    j["source"] = "linkedin" if "linkedin.com" in u else ("indeed" if "indeed.com" in u else "manual")
    ex = db.one("SELECT id FROM jobs WHERE source=? AND ext_id=?", (j["source"], j["ext_id"]))
    jid = ex["id"] if ex else pipeline.save_job(j, pipeline._ctx())
    if jid:
        db.ex("UPDATE jobs SET status='saved' WHERE id=? AND status='new'", (jid,))
        if body.get("queue"):
            app_id = pipeline.queue_job(jid)
            threading.Thread(target=lambda: pipeline.prepare(app_id), daemon=True).start()
    return {"job_id": jid, "job": {k: j.get(k) for k in ("title", "company", "location")}}


@app.post("/api/rescore")
def rescore():
    return {"rescored": pipeline.rescore_all()}


# ------------------------------------------------------------------ applications


@app.get("/api/apps")
def list_apps():
    rows = db.q("SELECT a.id,a.stage,a.created_at,a.applied_at,a.last_update,a.failed_reason,a.follow_up_at,a.keywords,j.id job_id,j.company,j.title,j.location,j.score,j.source,j.url "
                "FROM applications a JOIN jobs j ON j.id=a.job_id ORDER BY a.last_update DESC")
    for r in rows:
        kw = json.loads(r.pop("keywords") or "{}")
        r["coverage"] = kw.get("coverage")
    return rows


@app.get("/api/apps/{app_id}")
def get_app(app_id: int):
    a = pipeline.app_with_job(app_id)
    if not a:
        raise HTTPException(404)
    a["resume_json"] = json.loads(a["resume_json"] or "null")
    a["keywords"] = json.loads(a["keywords"] or "{}")
    a["events"] = db.q("SELECT * FROM events WHERE app_id=? ORDER BY id DESC", (app_id,))
    a["emails"] = db.q("SELECT * FROM emails WHERE app_id=? ORDER BY ts DESC", (app_id,))
    return a


@app.post("/api/apps/{app_id}/prepare")
def app_prepare(app_id: int):
    pipeline.prepare(app_id, force=True)
    return get_app(app_id)


@app.post("/api/apps/{app_id}/save")
def app_save(app_id: int, body: dict = Body(...)):
    a = pipeline.app_with_job(app_id)
    if not a:
        raise HTTPException(404)
    if "notes" in body or "contact" in body:
        db.ex("UPDATE applications SET notes=?, contact=? WHERE id=?", (body.get("notes", a["notes"]), body.get("contact", a["contact"]), app_id))
    if "resume_json" in body or "cover_letter" in body:
        tailored = R.normalize(body.get("resume_json") or json.loads(a["resume_json"] or "{}"))
        letter = body.get("cover_letter", a["cover_letter"] or "")
        pipeline.save_documents(app_id, tailored, letter)
        kw = R.keyword_report(tailored, a["job"].get("description", ""))
        db.ex("UPDATE applications SET keywords=? WHERE id=?", (json.dumps(kw), app_id))
        db.event(app_id, "edited", "Documents edited and regenerated")
    return get_app(app_id)


@app.post("/api/apps/{app_id}/apply")
def app_apply(app_id: int):
    from .browser import worker

    pipeline.prepare(app_id)
    cfg = db.get("autopilot", {}) or {}
    fut = worker().submit(worker().apply(app_id, bool(cfg.get("auto_submit"))))
    return fut.result(1800)


@app.post("/api/apps/{app_id}/stage")
def app_stage(app_id: int, body: dict = Body(...)):
    pipeline.set_stage(app_id, body["stage"], body.get("note", ""))
    return get_app(app_id)


@app.post("/api/apps/{app_id}/followup")
def app_followup(app_id: int, body: dict = Body(default={})):
    days = int(body.get("days", 7))
    from datetime import timedelta

    db.ex("UPDATE applications SET follow_up_at=? WHERE id=?", ((datetime.now() + timedelta(days=days)).date().isoformat(), app_id))
    db.event(app_id, "follow_up", body.get("note", f"Followed up; next reminder in {days} days"))
    return {"ok": True}


@app.delete("/api/apps/{app_id}")
def app_delete(app_id: int):
    a = db.one("SELECT job_id FROM applications WHERE id=?", (app_id,))
    if a:
        db.ex("DELETE FROM applications WHERE id=?", (app_id,))
        db.ex("DELETE FROM events WHERE app_id=?", (app_id,))
        db.ex("UPDATE jobs SET status='saved' WHERE id=?", (a["job_id"],))
        shutil.rmtree(R.files_dir_for(app_id), ignore_errors=True)
    return {"ok": True}


@app.get("/api/apps/{app_id}/file/{kind}")
def app_file(app_id: int, kind: str):
    a = db.one("SELECT resume_pdf, resume_docx, cover_pdf FROM applications WHERE id=?", (app_id,))
    col = {"pdf": "resume_pdf", "docx": "resume_docx", "cover": "cover_pdf"}.get(kind)
    if not a or not col or not a[col] or not Path(a[col]).exists():
        raise HTTPException(404, "Not generated yet")
    p = Path(a[col])
    return FileResponse(p, filename=p.name, content_disposition_type="inline" if kind != "docx" else "attachment")


@app.get("/api/apps/{app_id}/preview", response_class=HTMLResponse)
def app_preview(app_id: int, template: str = ""):
    a = db.one("SELECT resume_json FROM applications WHERE id=?", (app_id,))
    if not a or not a["resume_json"]:
        return "<p style='font-family:sans-serif;padding:20px'>Not tailored yet.</p>"
    return render.resume_html(json.loads(a["resume_json"]), template or (db.get("profile", {}) or {}).get("template", "modern"))


@app.post("/api/apply-queue")
def apply_queue(body: dict = Body(default={})):
    threading.Thread(target=pipeline.run_apply_queue, kwargs={"limit": int(body.get("limit", 5))}, daemon=True).start()
    return {"started": True}


@app.post("/api/autopilot/run")
def autopilot_run():
    threading.Thread(target=pipeline.autopilot_cycle, kwargs={"force_discovery": True}, daemon=True).start()
    return {"started": True}


@app.post("/api/open")
def open_url(body: dict = Body(...)):
    from .browser import worker

    worker().submit(worker().open_url(body["url"]))
    return {"ok": True}


@app.get("/api/stats")
def get_stats():
    return pipeline.stats()


# ------------------------------------------------------------------ settings


@app.post("/api/settings")
def save_settings(body: dict = Body(...)):
    if "ai" in body:
        ai = body["ai"]
        if ai.get("api_key") is not None:
            db.set_secret("anthropic_api_key", ai.pop("api_key").strip())
        cur = db.get("ai", {}) or {}
        cur.update({k: v for k, v in ai.items() if k != "api_key"})
        db.put("ai", cur)
        llm._ready_cache["t"] = 0
    if "autopilot" in body:
        cur = db.get("autopilot", {}) or {}
        changed = cur.get("sponsorship_mode") != body["autopilot"].get("sponsorship_mode", cur.get("sponsorship_mode"))
        cur.update(body["autopilot"])
        db.put("autopilot", cur)
        if changed:
            threading.Thread(target=pipeline.rescore_all, daemon=True).start()
    if "gmail" in body:
        g = body["gmail"]
        if g.get("app_password") is not None:
            db.set_secret("gmail_app_password", g.pop("app_password").strip())
        cur = db.get("gmail", {}) or {}
        cur.update(g)
        db.put("gmail", cur)
    if "boards_enabled" in body:
        db.put("boards_enabled", body["boards_enabled"])
    if "source_keys" in body:
        sk = dict(body["source_keys"])
        for secret in ("adzuna_key", "usajobs_key"):
            if sk.get(secret) is not None:
                db.set_secret(secret, sk.pop(secret).strip())
        cur = db.get("source_keys", {}) or {}
        cur.update(sk)
        db.put("source_keys", cur)
    return state()


@app.post("/api/ai/test")
def ai_test():
    try:
        out = llm.complete("You are a helpful assistant.", "Reply with exactly: ready", max_tokens=2000, effort="low")
        return {"ok": True, "reply": out.strip()[:100]}
    except llm.LLMUnavailable as e:
        return {"ok": False, "error": str(e)}


@app.get("/api/report")
def problem_report(note: str = ""):
    from . import support

    data = support.report_zip(note)
    name = f"jobpilot_problem_report_{datetime.now().strftime('%Y%m%d_%H%M')}.zip"
    return StreamingResponse(io.BytesIO(data), media_type="application/zip", headers={"Content-Disposition": f"attachment; filename={name}"})


@app.get("/api/accounts")
def site_accounts():
    from . import accounts

    return accounts.list_all()


@app.post("/api/accounts/reveal")
def site_account_reveal(body: dict = Body(...)):
    from . import accounts

    a = accounts.get(body.get("host", ""))
    if not a:
        raise HTTPException(404, "No saved account for that site")
    return {"email": a["email"], "password": a["password"]}


@app.post("/api/accounts/forget")
def site_account_forget(body: dict = Body(...)):
    from . import accounts

    accounts.forget(body.get("host", ""))
    return {"ok": True}


@app.get("/api/ollama/status")
def ollama_status():
    return {**llm.ollama_status(), "pull": llm.pull_state}


@app.post("/api/ollama/pull")
def ollama_pull(body: dict = Body(default={})):
    model = body.get("model") or llm.config()["ollama_model"]
    if not llm.pull_state["running"]:
        threading.Thread(target=llm.ollama_pull, args=(model,), daemon=True).start()
    return {"started": True, "model": model}


@app.post("/api/gmail/sync")
def gmail_sync(body: dict = Body(default={})):
    return gmail.sync(int(body.get("days", 30)))


@app.get("/api/emails")
def list_emails():
    return db.q("SELECT e.*, j.company, j.title FROM emails e LEFT JOIN applications a ON a.id=e.app_id LEFT JOIN jobs j ON j.id=a.job_id ORDER BY e.ts DESC LIMIT 300")


@app.post("/api/emails/{email_id}/link")
def link_email(email_id: int, body: dict = Body(...)):
    db.ex("UPDATE emails SET app_id=? WHERE id=?", (body.get("app_id"), email_id))
    e = db.one("SELECT * FROM emails WHERE id=?", (email_id,))
    if body.get("app_id") and e:
        gmail._advance(int(body["app_id"]), e["category"], e["subject"])
    return {"ok": True}


# ------------------------------------------------------------------ companies


@app.get("/api/companies")
def list_companies():
    return db.q("SELECT * FROM companies ORDER BY name")


@app.post("/api/companies")
def add_company(body: dict = Body(...)):
    det = detect_ats(body.get("url", ""))
    if not det:
        raise HTTPException(400, "Paste the careers page link of a company that uses Greenhouse, Lever, Ashby, SmartRecruiters or Workday "
                                 "(e.g. boards.greenhouse.io/acme, jobs.lever.co/acme, acme.wd5.myworkdayjobs.com/External).")
    kind, token, extra = det
    name = body.get("name") or token.replace("-", " ").title()
    extra["name"] = name
    try:
        jobs = ats.fetch(kind, token, extra, ["analyst", "engineer", "manager"])
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"Found {kind} board '{token}' but could not read it: {e}")
    db.ex("INSERT OR IGNORE INTO companies(name,ats,token,extra,last_status) VALUES(?,?,?,?,?)", (name, kind, token, json.dumps(extra), f"ok - {len(jobs)} open roles"))
    return {"ok": True, "ats": kind, "token": token, "open_roles": len(jobs)}


@app.post("/api/companies/{cid}")
def toggle_company(cid: int, body: dict = Body(...)):
    db.ex("UPDATE companies SET enabled=? WHERE id=?", (1 if body.get("enabled") else 0, cid))
    return {"ok": True}


@app.delete("/api/companies/{cid}")
def del_company(cid: int):
    db.ex("DELETE FROM companies WHERE id=?", (cid,))
    return {"ok": True}


# ------------------------------------------------------------------ answer bank / export


@app.get("/api/answers")
def get_answers():
    return db.get("answer_bank", []) or []


@app.post("/api/answers")
def save_answers(items: list = Body(...)):
    db.put("answer_bank", [i for i in items if i.get("q")])
    return db.get("answer_bank")


@app.get("/api/export")
def export():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        rows = db.q("SELECT j.company, j.title, j.location, j.url, a.stage, a.applied_at, a.failed_reason, a.notes FROM applications a JOIN jobs j ON j.id=a.job_id")
        import csv

        s = io.StringIO()
        w = csv.DictWriter(s, fieldnames=list(rows[0].keys()) if rows else ["company"])
        w.writeheader()
        w.writerows(rows)
        z.writestr("applications.csv", s.getvalue())
        for p in db.FILES_DIR.rglob("*"):
            if p.is_file():
                z.write(p, f"files/{p.relative_to(db.FILES_DIR)}")
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/zip", headers={"Content-Disposition": "attachment; filename=jobpilot_export.zip"})


def run():
    import uvicorn

    url = f"http://127.0.0.1:{PORT}"
    print(f"\n  JobPilot {VERSION} is running at {url}\n  Your data is stored in {db.DATA_DIR}\n  Keep this window open. Close it to stop JobPilot.\n", flush=True)
    if not os.environ.get("JOBPILOT_NO_BROWSER"):
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    run()
