"""'Report a problem': a small zip the user emails to whoever gave them JobPilot.

It contains only what's needed to debug: versions, settings (no keys or passwords), AI status, the activity log
and the applications that failed or need attention (company, job title, the reason). It never includes the
resume, profile answers, emails, answer bank, cover letters or saved site accounts.
"""
from __future__ import annotations

import io
import json
import platform
import sys
import zipfile

from . import VERSION, db


def report_zip(note: str = "") -> bytes:
    from . import llm

    ai = {k: v for k, v in llm.config().items() if k != "has_key"}
    try:
        oll = llm.ollama_status()
    except Exception as e:  # noqa: BLE001
        oll = {"error": str(e)}
    ap = db.get("autopilot", {}) or {}
    summary = {
        "jobpilot_version": VERSION,
        "os": platform.platform(),
        "python": sys.version.split()[0],
        "ram_gb": round(llm.total_ram_gb(), 1),
        "ai": ai,
        "ollama": {k: oll.get(k) for k in ("running", "version", "models", "model", "model_ready")},
        "gmail_connected": bool(db.get_secret("gmail_app_password")),
        "autopilot": ap,
        "site_accounts": len(db.get("site_accounts", {}) or {}),
        "counts": {r["stage"]: r["n"] for r in db.q("SELECT stage, COUNT(*) n FROM applications GROUP BY stage")},
        "jobs": db.one("SELECT COUNT(*) n FROM jobs")["n"],
        "user_note": note,
    }
    problems = db.q(
        "SELECT a.id, a.stage, a.failed_reason, a.last_update, j.company, j.title, j.source, j.url "
        "FROM applications a JOIN jobs j ON j.id=a.job_id WHERE a.stage IN ('failed','needs_you','applying') "
        "ORDER BY a.last_update DESC LIMIT 60"
    )
    events = db.q(
        "SELECT e.app_id, e.ts, e.kind, e.detail FROM events e WHERE e.app_id IN (%s) AND e.kind!='ai_answer' ORDER BY e.id DESC LIMIT 400"
        % (",".join(str(p["id"]) for p in problems) or "0")
    )
    activity = db.q("SELECT ts, level, msg FROM activity ORDER BY id DESC LIMIT 500")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("summary.json", json.dumps(summary, indent=2, default=str))
        z.writestr("problem_applications.json", json.dumps(problems, indent=2, default=str))
        z.writestr("problem_events.json", json.dumps(events, indent=2, default=str))
        z.writestr("activity_log.txt", "\n".join(f"{a['ts']} [{a['level']}] {a['msg']}" for a in activity))
        z.writestr("README.txt", "JobPilot problem report. Contains no resume, profile answers, emails or passwords.\n")
    return buf.getvalue()
