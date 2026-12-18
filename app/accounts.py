"""Career-site accounts (Workday, iCIMS, Taleo, SuccessFactors...).

Some employer portals make you create an account before you can apply. JobPilot can do that for the candidate:
* one strong, unique password per site, generated here and kept in the computer's secure credential store
  (Windows Credential Manager / macOS Keychain), never in a file and never the Gmail password;
* the verification code or link the site emails is read from the candidate's Gmail (read-only, same App Password
  as the Email updates page);
* the candidate can see every account and its password on Settings > Career-site accounts.
CAPTCHAs are never solved: if a sign-up page shows one, the application is handed to the candidate.
"""
from __future__ import annotations

import email
import imaplib
import os
import re
import secrets
import string
import time
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path

from . import db


def gen_password() -> str:
    # Meets the usual portal rules: 16+ chars, upper, lower, digit, special.
    alphabet = string.ascii_letters + string.digits + "!@#$%&*?"
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(18))
        if (any(c.islower() for c in pw) and any(c.isupper() for c in pw) and any(c.isdigit() for c in pw)
                and any(c in "!@#$%&*?" for c in pw)):
            return pw


def login_email() -> str:
    g = (db.get("gmail", {}) or {}).get("address", "")
    return g or (db.get("profile", {}) or {}).get("email", "")


def get(host: str) -> dict | None:
    meta = (db.get("site_accounts", {}) or {}).get(host)
    if not meta:
        return None
    pw = db.get_secret(f"site:{host}")
    return {**meta, "password": pw} if pw else None


def save(host: str, email_addr: str, password: str, company: str = "") -> None:
    db.set_secret(f"site:{host}", password)
    allm = db.get("site_accounts", {}) or {}
    allm[host] = {"host": host, "email": email_addr, "company": company, "created": db.now(), "verified": False}
    db.put("site_accounts", allm)
    db.log(f"Created a career-site account on {host} ({company}) for {email_addr}. Password saved in your secure store.")


def mark(host: str, **kw) -> None:
    allm = db.get("site_accounts", {}) or {}
    if host in allm:
        allm[host].update(kw)
        db.put("site_accounts", allm)


def forget(host: str) -> None:
    allm = db.get("site_accounts", {}) or {}
    allm.pop(host, None)
    db.put("site_accounts", allm)
    db.set_secret(f"site:{host}", "")


def list_all() -> list[dict]:
    return sorted((db.get("site_accounts", {}) or {}).values(), key=lambda a: a.get("created", ""), reverse=True)


# ------------------------------------------------------------------ verification email
LINK_RX = re.compile(r"https?://[^\s\"'<>]+", re.I)
GOOD_LINK = re.compile(r"(verif|confirm|activat|validat|token|registration|account)", re.I)
BAD_LINK = re.compile(r"(unsubscribe|privacy|terms|help|support|facebook|twitter|linkedin\.com|\.png|\.jpg|\.gif)", re.I)
CODE_RX = re.compile(r"(?:code|passcode|pin|otp|one[- ]time)\D{0,40}?\b([0-9]{4,8}|(?-i:(?=[A-Z]*[0-9])[A-Z0-9]{6,8}))\b", re.I)
VERIFY_HINT = re.compile(r"(verif|confirm|activat|validat|one[- ]time|security code|passcode|sign[- ]?in code|your code)", re.I)


def _messages_since(since: datetime) -> list[tuple[str, str, str, datetime]]:
    """(from, subject, body, date) of recent inbox messages."""
    from .gmail import _body, _dec, _tls

    test_dir = os.environ.get("JOBPILOT_TEST_INBOX")  # used only by the automated tests
    if test_dir:
        out = []
        for p in sorted(Path(test_dir).glob("*.eml")):
            m = email.message_from_bytes(p.read_bytes())
            out.append((_dec(m.get("From")), _dec(m.get("Subject")), _body(m), datetime.fromtimestamp(p.stat().st_mtime)))
        return [x for x in out if x[3] >= since]
    addr = (db.get("gmail", {}) or {}).get("address", "")
    pw = db.get_secret("gmail_app_password")
    if not addr or not pw:
        return []
    M = imaplib.IMAP4_SSL("imap.gmail.com", 993, ssl_context=_tls())
    try:
        M.login(addr, pw.replace(" ", ""))
        M.select("INBOX", readonly=True)
        typ, data = M.search(None, f'(SINCE "{since.strftime("%d-%b-%Y")}")')
        out = []
        for i in data[0].split()[-40:]:
            typ, raw = M.fetch(i, "(BODY.PEEK[])")
            if typ != "OK" or not raw or not raw[0]:
                continue
            m = email.message_from_bytes(raw[0][1])
            try:
                d = parsedate_to_datetime(m.get("Date")).astimezone().replace(tzinfo=None)
            except Exception:
                d = datetime.now()
            if d >= since:
                out.append((_dec(m.get("From")), _dec(m.get("Subject")), _body(m), d))
        return out
    finally:
        try:
            M.logout()
        except Exception:
            pass


def wait_for_verification(started: datetime, host: str, company: str, timeout: int = 240) -> dict:
    """Poll Gmail for the site's verification email. Returns {'link': ...} or {'code': ...} or {}."""
    if not os.environ.get("JOBPILOT_TEST_INBOX") and not db.get_secret("gmail_app_password"):
        return {"error": "Connect Gmail (Settings > Email updates) so JobPilot can read the verification email."}
    since = started - timedelta(minutes=2)
    hints = {w for w in re.split(r"[^a-z0-9]+", (host + " " + company).lower()) if len(w) > 3 and w not in ("www", "jobs", "careers", "myworkdayjobs", "com")}
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            msgs = _messages_since(since)
        except Exception as e:  # noqa: BLE001
            return {"error": f"Couldn't read Gmail: {e}"}
        for frm, subj, body, _d in sorted(msgs, key=lambda x: x[3], reverse=True):
            text = f"{subj}\n{body}"
            if not VERIFY_HINT.search(text):
                continue
            hay = (frm + " " + text).lower()
            if hints and not any(h in hay for h in hints) and not re.search(r"(workday|icims|taleo|successfactors|oracle|jobvite|smartrecruiters)", hay):
                continue
            links = [u.rstrip(").,;") for u in LINK_RX.findall(body) if GOOD_LINK.search(u) and not BAD_LINK.search(u)]
            if links:
                return {"link": links[0], "subject": subj}
            m = CODE_RX.search(text)
            if m:
                return {"code": m.group(1), "subject": subj}
        time.sleep(8)
    return {"error": "The verification email didn't arrive within 4 minutes."}
