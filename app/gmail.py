"""Read-only Gmail sync over IMAP with a Google App Password (no cloud project, nothing leaves the laptop
except the IMAP connection to Gmail itself). Classifies recruiting emails and moves applications forward."""
from __future__ import annotations

import email
import imaplib
import re
from datetime import datetime, timedelta
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime

from . import db, pipeline

CATEGORIES = [
    ("offer", r"(pleased|happy|excited|delighted) to (extend|offer)|offer letter|formal offer|offer of employment|compensation package"),
    ("rejected", r"(unfortunately|regret to inform|not (be )?moving forward|decided to (move|pursue|proceed) (forward )?with other|other candidates|not selected|position has been filled|will not be proceeding|no longer under consideration|not a (match|fit) at this time)"),
    ("interview", r"(schedule|book|set up|arrange).{0,40}(interview|call|chat|conversation|time to (talk|speak|connect))|interview (invitation|request)|phone screen|next round|onsite|on-site|meet (with )?the team|calendly\.com|goodtime\.io|availability for|your availability"),
    ("assessment", r"(online assessment|coding (challenge|assessment|test)|hackerrank|codesignal|codility|hirevue|take-?home|skills (test|assessment)|complete (the|an|this) assessment|testgorilla|pymetrics|karat)"),
    ("applied", r"(thank(s| you) for (applying|your application|your interest)|received your application|application (has been )?(received|submitted)|we('|’)ve received)"),
]
RECRUITING_HINT = r"(application|applying|candidate|interview|recruit|talent|position|role|opportunity|hiring|career|assessment|offer)"
ATS_DOMAINS = ("greenhouse", "lever.co", "ashbyhq", "myworkday", "workday", "smartrecruiters", "icims", "jobvite", "taleo", "successfactors", "breezy", "workable", "bamboohr", "rippling", "hire.lever")


def _tls():
    # python.org Python on macOS has no trusted certificates until "Install Certificates" is run; use certifi's.
    import ssl

    try:
        import certifi

        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _dec(s) -> str:
    try:
        return str(make_header(decode_header(s or "")))
    except Exception:
        return s or ""


def _body(msg) -> str:
    parts = []
    for part in msg.walk() if msg.is_multipart() else [msg]:
        ct = part.get_content_type()
        if ct in ("text/plain", "text/html") and "attachment" not in str(part.get("Content-Disposition", "")):
            try:
                txt = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", errors="ignore")
            except Exception:
                continue
            if ct == "text/html":
                txt = re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style).*?</\1>", " ", txt))
            parts.append(txt)
            if ct == "text/plain":
                break
    return re.sub(r"\s+", " ", " ".join(parts))[:6000]


def classify(subject: str, body: str, sender: str) -> str | None:
    text = f"{subject} {body}".lower()
    is_ats = any(d in sender.lower() for d in ATS_DOMAINS)
    if not is_ats and not re.search(RECRUITING_HINT, text):
        return None
    for cat, rx in CATEGORIES:
        if re.search(rx, text):
            return cat
    return "update" if is_ats else None


def match_application(sender: str, subject: str, body: str) -> int | None:
    name, addr = parseaddr(sender)
    domain = addr.split("@")[-1].lower() if "@" in addr else ""
    hay = f"{name} {domain} {subject} {body[:2500]}".lower()
    best, best_len = None, 0
    for a in db.q("SELECT a.id, j.company, a.applied_at FROM applications a JOIN jobs j ON j.id=a.job_id ORDER BY a.applied_at IS NULL, a.applied_at DESC"):
        comp = (a["company"] or "").lower().strip()
        if len(comp) < 2:
            continue
        core = re.sub(r"\b(inc|llc|corp|corporation|co|ltd|technologies|labs|group)\b\.?", "", comp).strip()
        variants = {comp, core, core.replace(" ", "")}
        for v in variants:
            if len(v) >= 3 and re.search(r"(?<![a-z])" + re.escape(v) + r"(?![a-z])", hay) and len(v) > best_len:
                best, best_len = a["id"], len(v)
    return best


def sync(days: int = 30) -> dict:
    addr = (db.get("gmail", {}) or {}).get("address", "")
    pw = db.get_secret("gmail_app_password")
    if not addr or not pw:
        return {"ok": False, "error": "Connect Gmail in Settings first."}
    since = db.get("last_email_sync")
    since_dt = datetime.fromisoformat(since) - timedelta(days=1) if since else datetime.now() - timedelta(days=days)
    stats = {"scanned": 0, "matched": 0, "updated": 0}
    try:
        M = imaplib.IMAP4_SSL("imap.gmail.com", 993, ssl_context=_tls())
        M.login(addr, pw.replace(" ", ""))
    except imaplib.IMAP4.error as e:
        return {"ok": False, "error": f"Gmail login failed - check the address and App Password ({e})."}
    try:
        M.select("INBOX", readonly=True)
        typ, data = M.search(None, f'(SINCE "{since_dt.strftime("%d-%b-%Y")}")')
        ids = data[0].split()[-400:]
        for i in ids:
            typ, raw = M.fetch(i, "(BODY.PEEK[])")
            if typ != "OK" or not raw or not raw[0]:
                continue
            msg = email.message_from_bytes(raw[0][1])
            mid = msg.get("Message-ID", "") or f"{i.decode()}-{msg.get('Date','')}"
            if db.one("SELECT id FROM emails WHERE msg_id=?", (mid,)):
                continue
            stats["scanned"] += 1
            subject, sender = _dec(msg.get("Subject")), _dec(msg.get("From"))
            body = _body(msg)
            cat = classify(subject, body, sender)
            if not cat:
                continue
            try:
                ts = parsedate_to_datetime(msg.get("Date")).astimezone().isoformat(timespec="seconds")
            except Exception:
                ts = db.now()
            app_id = match_application(sender, subject, body)
            db.ex("INSERT OR IGNORE INTO emails(msg_id,ts,sender,subject,snippet,category,app_id) VALUES(?,?,?,?,?,?,?)",
                  (mid, ts, sender, subject, body[:400], cat, app_id))
            if app_id:
                stats["matched"] += 1
                if _advance(app_id, cat, subject):
                    stats["updated"] += 1
    finally:
        try:
            M.logout()
        except Exception:
            pass
    db.put("last_email_sync", db.now())
    db.log(f"Gmail sync: {stats['scanned']} new emails, {stats['matched']} linked to applications, {stats['updated']} stage updates.")
    return {"ok": True, **stats}


def _advance(app_id: int, cat: str, subject: str) -> bool:
    a = db.one("SELECT stage FROM applications WHERE id=?", (app_id,))
    if not a:
        return False
    cur = a["stage"]
    rank = pipeline.STAGE_RANK
    if cat == "applied" and cur in ("ready", "applying", "needs_you", "failed"):
        pipeline.mark_applied(app_id, f"Confirmation email: {subject}")
        return True
    if cat == "rejected" and cur not in ("rejected", "offer", "withdrawn"):
        pipeline.set_stage(app_id, "rejected", f"Email: {subject}", "gmail")
        return True
    if cat in ("assessment", "interview", "offer") and rank.get(cat, 0) > rank.get(cur, 0):
        pipeline.set_stage(app_id, cat, f"Email: {subject}", "gmail")
        return True
    db.event(app_id, f"email:{cat}", subject)
    return False
