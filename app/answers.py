"""Maps an application-form question to the candidate's answer (profile + answer bank + resume)."""
from __future__ import annotations

import json
import re
from difflib import SequenceMatcher

from . import db

# (regex on the question label, profile key or callable)
RULES: list[tuple[str, object]] = [
    (r"\b(legal(ly)?\s+)?authori[sz]ed\s+to\s+work|eligible to work|right to work|work authori[sz]ation\b(?!.*sponsor)", "authorized"),
    (r"sponsor|visa|h-?1b|immigration", "needs_sponsorship"),
    (r"\b(18|eighteen)\s+years", lambda c: "yes"),
    (r"relocat", "relocate"),
    (r"(currently|previously|ever)\s+(been\s+)?(employed|worked)\s+(by|for|at)|former employee", lambda c: "no"),
    (r"non-?compete|restrictive covenant", lambda c: "no"),
    (r"(gender|sex)\b|pronoun", "gender"),
    (r"hispanic|latino", "hispanic"),
    (r"race|ethnic", "race"),
    (r"veteran", "veteran"),
    (r"disabilit", "disability"),
    (r"first\s*name|given name", "first_name"),
    (r"last\s*name|family name|surname", "last_name"),
    (r"preferred\s*(first\s*)?name", "preferred_name"),
    (r"^(full\s*)?name\b|your name|legal name", "full_name"),
    (r"e-?mail", "email"),
    (r"phone|mobile|cell", "phone"),
    (r"linkedin", "linkedin"),
    (r"github", "github"),
    (r"portfolio|website|personal (site|url)|other (link|url)", "website"),
    (r"\bzip|postal", "zip"),
    (r"\bstate\b|province", "state"),
    (r"country", lambda c: "United States"),
    (r"location|city|where are you (located|based)|current address|address", "location"),
    (r"(current|most recent)\s+(company|employer)|company name", "current_company"),
    (r"(current|most recent)\s+(job\s+)?title|position title", "current_title"),
    (r"school|university|college|institution", "school"),
    (r"degree", "degree"),
    (r"discipline|major|field of study", "field"),
    (r"graduat", "grad_date"),
    (r"\bgpa\b", "gpa"),
    (r"salary|compensation|pay expectation|desired pay|expected (base|pay)", "salary"),
    (r"start date|when can you start|available to start|availability|notice period", "start_date"),
    (r"how did you (hear|find|learn)|source|where did you (see|find)", lambda c: c["profile"].get("hear_about") or "LinkedIn"),
    (r"referr|referred by|who referred", lambda c: c["profile"].get("referral") or ""),
    (r"years of (professional |relevant )?experience|how many years", "years_experience"),
    (r"cover letter", "cover_letter_text"),
    (r"pronouns", lambda c: ""),
]


def context(app: dict) -> dict:
    profile = db.get("profile", {}) or {}
    master = db.get("master_resume", {}) or {}
    exp = (master.get("experience") or [{}])[0] if master.get("experience") else {}
    edu = (master.get("education") or [{}])[0] if master.get("education") else {}
    p = dict(profile)
    p.setdefault("full_name", f"{p.get('first_name','')} {p.get('last_name','')}".strip())
    p.setdefault("preferred_name", p.get("first_name", ""))
    p["location"] = p.get("location") or ", ".join(x for x in [p.get("city"), p.get("state")] if x)
    p["current_company"] = p.get("current_company") or exp.get("company", "")
    p["current_title"] = p.get("current_title") or exp.get("title", "")
    p["school"] = p.get("school") or edu.get("school", "")
    p["degree"] = p.get("degree") or edu.get("degree", "")
    p["field"] = p.get("field") or edu.get("field", "")
    p["grad_date"] = p.get("grad_date") or edu.get("end", "")
    p["gpa"] = p.get("gpa") or edu.get("gpa", "")
    p["cover_letter_text"] = app.get("cover_letter", "")
    for k in ("gender", "race", "veteran", "disability", "hispanic"):
        p[k] = p.get(k) or "decline"
    return {"profile": p, "app": app, "job": app["job"], "master": master, "bank": db.get("answer_bank", []) or []}


def _bank(label: str, bank: list[dict]):
    l = _n(label)
    best, score = None, 0.0
    for item in bank:
        q = _n(item.get("q", ""))
        if not q:
            continue
        s = SequenceMatcher(None, l, q).ratio()
        lw, qw = set(l.split()), set(q.split())
        if qw and len(lw & qw) / len(qw) > 0.8:
            s = max(s, 0.85)
        if s > score:
            best, score = item.get("a"), s
    return best if score >= 0.72 else None


def _n(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]", " ", (s or "").lower()).strip()


def answer_for(label: str, ctx: dict, kind: str = "text", use_ai: bool = True):
    if not label:
        return None
    b = _bank(label, ctx["bank"])
    if b is not None:
        return b
    l = label.lower()
    for rx, src in RULES:
        if re.search(rx, l):
            val = src(ctx) if callable(src) else ctx["profile"].get(src, "")
            if src == "gpa" and not val:
                return None
            return val if val not in (None,) else None
    if kind == "long" and re.search(r"(why|tell us|describe|interest|motivat|additional information|anything else)", l):
        from . import resume

        txt = resume.answer_question(label, ctx["job"], ctx["master"], ctx["profile"])
        if txt:
            # remember it so the candidate can reuse/edit it later
            bank = db.get("answer_bank", []) or []
            bank.append({"q": label[:200], "a": txt, "auto": True})
            db.put("answer_bank", bank[-300:])
            return txt
    return None


def file_for(fld: dict, ctx: dict) -> str | None:
    label = (fld.get("label", "") + " " + fld.get("name", "")).lower()
    app = ctx["app"]
    if re.search(r"cover", label):
        return app.get("cover_pdf") or None
    if re.search(r"resume|cv|curriculum", label) or not re.search(r"(transcript|portfolio|photo|other|additional)", label):
        return app.get("resume_pdf") or None
    return None


AGENT_SYSTEM = """You are filling in a job application for a candidate, acting as their careful assistant.
Answer each question the way the candidate would, using ONLY the facts given (profile, resume, job).
Rules:
- Never invent employers, degrees, dates, skills, certifications, numbers or licences. If a fact is not in the
  material, answer "" so the candidate fills it in themselves.
- Work authorization and visa questions: answer exactly per the profile, truthfully (never claim citizenship,
  never deny needing sponsorship when the profile says it is needed).
- Demographic / EEO / disability / veteran questions: choose the "decline to answer" style option.
- For choice / dropdown questions, reply with one option copied EXACTLY from the given options
  (for multi-choice, a list of exact options). Pick the option that matches the facts; if none does, "".
- "Years of experience with X": count from the resume dates only for skills the resume shows; else "".
- Paragraph questions: 60-150 words, first person, specific to this job and company, grounded in the resume.
  Plain and confident, no clichés, no exaggeration.
- Short text: as short as possible (a number, a name, a date, a URL).
Reply as JSON: {"answers": {"<question id>": <answer>, ...}}"""


def ai_answers(questions: list[dict], app: dict) -> dict:
    """The apply agent's brain: answers every question still blank on a page in one AI call."""
    from . import llm, resume

    if not questions or not llm.enabled():
        return {}
    ctx = context(app)
    p = ctx["profile"]
    facts = {k: p.get(k) for k in (
        "full_name", "email", "phone", "location", "city", "state", "zip", "linkedin", "github", "website",
        "work_auth", "authorized", "needs_sponsorship", "relocate", "salary", "start_date", "school", "degree",
        "field", "grad_date", "gpa", "current_company", "current_title", "years_experience", "situation") if p.get(k)}
    job = ctx["job"]
    rj = app.get("resume_json")
    if isinstance(rj, str):
        try:
            rj = json.loads(rj)
        except ValueError:
            rj = None
    prompt = (
        f"CANDIDATE PROFILE:\n{facts}\n\nRESUME:\n{resume.resume_plaintext(rj or ctx['master'])[:6000]}\n\n"
        f"JOB: {job.get('title')} at {job.get('company')} ({job.get('location', '')})\n{(job.get('description') or '')[:3500]}\n\n"
        f"SAVED ANSWERS THE CANDIDATE WROTE BEFORE (reuse when the question matches):\n"
        f"{[{'q': b['q'], 'a': b['a']} for b in ctx['bank'] if not b.get('auto')][:40]}\n\n"
        f"QUESTIONS ON THIS PAGE:\n{questions}"
    )
    try:
        data = llm.complete_json(AGENT_SYSTEM, prompt, effort="low")
    except llm.LLMUnavailable as e:
        db.log(f"AI apply agent unavailable: {e}", "warn")
        return {}
    ans = data.get("answers", data) if isinstance(data, dict) else {}
    out = {}
    bank = db.get("answer_bank", []) or []
    for q in questions:
        v = ans.get(q["id"])
        if v in (None, "", []):
            continue
        if q.get("options"):  # must be a real option - small models sometimes paraphrase
            vals = v if isinstance(v, list) else [v]
            ok = [x for x in vals if any(_n(str(x)) == _n(o) or _n(str(x)) in _n(o) for o in q["options"])]
            if not ok:
                continue
            v = ok if isinstance(v, list) else ok[0]
        out[q["id"]] = v
        if q["type"] == "paragraph" and isinstance(v, str):
            bank.append({"q": q["question"][:200], "a": v, "auto": True})
    db.put("answer_bank", bank[-300:])
    return out
