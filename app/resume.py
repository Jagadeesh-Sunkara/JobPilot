"""Resume intake, master template, role suggestions, per-job tailoring and cover letters."""
from __future__ import annotations

import io
import json
import re
from pathlib import Path

from . import db, knowledge as K, llm

# ---------------------------------------------------------------- text extraction


def extract_text(filename: str, data: bytes) -> str:
    name = filename.lower()
    if name.endswith(".pdf"):
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        return "\n".join((p.extract_text() or "") for p in reader.pages)
    if name.endswith(".docx"):
        import docx

        d = docx.Document(io.BytesIO(data))
        parts = [p.text for p in d.paragraphs]
        for t in d.tables:
            for row in t.rows:
                parts.append(" | ".join(c.text for c in row.cells))
        return "\n".join(parts)
    return data.decode("utf-8", errors="ignore")


# ---------------------------------------------------------------- rule-based parsing (no AI)

SECTION_RX = {
    "summary": r"^(professional\s+)?(summary|profile|objective|about me)\b",
    "experience": r"^(professional\s+|work\s+|relevant\s+)?(experience|employment|work history)\b",
    "education": r"^education\b",
    "skills": r"^(technical\s+|core\s+|key\s+)?(skills|competencies|technologies|tech stack)\b",
    "projects": r"^(academic\s+|personal\s+|key\s+)?projects\b",
    "certifications": r"^(certifications?|licenses?)\b",
    "awards": r"^(awards|honors|achievements|leadership|activities|volunteer)\b",
}
DATE_RX = r"((?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{4}|\d{1,2}/\d{4}|\d{4})"
RANGE_RX = re.compile(DATE_RX + r"\s*(?:-|–|—|to)\s*(" + DATE_RX[1:-1] + r"|present|current|now)", re.I)


def heuristic_parse(text: str) -> dict:
    lines = [l.strip() for l in text.splitlines()]
    lines = [l for l in lines if l]
    basics = {"name": "", "email": "", "phone": "", "location": "", "linkedin": "", "github": "", "website": "", "headline": ""}
    m = re.search(r"[\w.+-]+@[\w-]+\.[\w.-]+", text)
    basics["email"] = m.group(0) if m else ""
    m = re.search(r"(\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}", text)
    basics["phone"] = m.group(0).strip() if m else ""
    m = re.search(r"(https?://)?(www\.)?linkedin\.com/in/[\w-]+/?", text, re.I)
    basics["linkedin"] = m.group(0) if m else ""
    m = re.search(r"(https?://)?(www\.)?github\.com/[\w-]+/?", text, re.I)
    basics["github"] = m.group(0) if m else ""
    m = re.search(r"\b([A-Z][a-zA-Z .]+,\s*(?:" + "|".join(K.US_STATES) + r"))\b", text)
    basics["location"] = m.group(1).strip() if m else ""
    for l in lines[:5]:
        if not re.search(r"[@\d|]", l) and 1 < len(l.split()) <= 5:
            basics["name"] = l.title() if l.isupper() else l
            break

    sections: dict[str, list[str]] = {"header": []}
    cur = "header"
    for l in lines:
        clean = re.sub(r"[^a-zA-Z &]", "", l).strip().lower()
        hit = None
        if len(clean) < 40:
            for key, rx in SECTION_RX.items():
                if re.match(rx, clean):
                    hit = key
                    break
        if hit:
            cur = hit
            sections.setdefault(cur, [])
        else:
            sections.setdefault(cur, []).append(l)

    def bullets_and_heads(block):
        items, curr = [], None
        for l in block:
            is_bullet = bool(re.match(r"^[•\-\*▪●◦·–]\s*", l))
            txt = re.sub(r"^[•\-\*▪●◦·–]\s*", "", l)
            if not is_bullet and curr is not None and not curr["lines"] and not curr.get("sub") and RANGE_RX.search(l) and not RANGE_RX.search(curr["head"]):
                curr["sub"] = txt  # dates on the second header line
                continue
            if not is_bullet and (RANGE_RX.search(l) or (curr is None)) and len(l) < 140:
                curr = {"head": txt, "lines": []}
                items.append(curr)
            elif curr is None:
                curr = {"head": "", "lines": [txt]}
                items.append(curr)
            else:
                short_head = not is_bullet and len(txt) < 90 and not txt.rstrip().endswith(".")
                if short_head and not curr["lines"] and not curr.get("sub") and not txt.lower().startswith(("gpa", "coursework", "relevant")):
                    curr["sub"] = txt  # second header line (e.g. company / degree on its own line)
                    continue
                if short_head and curr["lines"] and not re.match(r"^(gpa|coursework|relevant|honors)", txt.lower()):
                    curr = {"head": txt, "lines": []}  # a new entry with no dates (common for projects)
                    items.append(curr)
                    continue
                curr["lines"].append(txt)
        return items

    experience = []
    for it in bullets_and_heads(sections.get("experience", [])):
        head = it["head"]
        rng = RANGE_RX.search(head + " " + it.get("sub", ""))
        start, end = (rng.group(1), rng.group(2)) if rng else ("", "")
        head_clean = RANGE_RX.sub("", head).strip(" |,-–")
        parts = [p.strip() for p in re.split(r"\s+[|,–—-]\s+|\s{2,}|\t", head_clean) if p.strip()]
        title = parts[0] if parts else head_clean
        company = parts[1] if len(parts) > 1 else RANGE_RX.sub("", it.get("sub", "")).strip(" |,-–")
        experience.append({
            "company": company, "title": title, "location": "", "start": start, "end": end,
            "bullets": [b for b in it["lines"] if len(b) > 3],
        })

    education = []
    deg_rx = re.compile(r"\b(M\.?S\.?|B\.?S\.?|B\.?A\.?|M\.?A\.?|B\.?E\.?|B\.?Tech|M\.?Tech|MBA|Ph\.?D\.?|Bachelor|Master|Associate)\b.*", re.I)
    for it in bullets_and_heads(sections.get("education", [])):
        rng = RANGE_RX.search(it["head"])
        head = RANGE_RX.sub("", it["head"]).strip(" |,-–")
        school, degree, field = head, it.get("sub", ""), ""
        m = deg_rx.search(head)
        if m and m.start() > 0:
            school, degree = head[: m.start()].strip(" ,|-–"), m.group(0).strip()
        if degree:
            dm = re.match(r"(.+?)\s+(?:in|of)\s+(.+)", degree)
            parts = degree.split(" ", 1)
            if dm:
                degree, field = dm.group(1), dm.group(2)
            elif len(parts) == 2 and re.match(r"^[A-Z][\w.]*$", parts[0]):
                degree, field = parts
        gpa = ""
        details = []
        for d in it["lines"]:
            g = re.search(r"GPA[:\s]*([\d.]+(?:\s*/\s*[\d.]+)?)", d, re.I)
            if g and not gpa:
                gpa = g.group(1)
                d = re.sub(r"GPA[:\s]*[\d.]+(?:\s*/\s*[\d.]+)?[;,]?\s*", "", d, flags=re.I).strip()
            if d:
                details.append(d)
        education.append({
            "school": school, "degree": degree, "field": field, "location": "",
            "start": rng.group(1) if rng else "", "end": rng.group(2) if rng else "", "gpa": gpa, "details": details,
        })

    projects = []
    for it in bullets_and_heads(sections.get("projects", [])):
        name, _, tech = it["head"].partition(" | ")
        projects.append({"name": name.strip(), "tech": tech.strip(), "link": "", "bullets": it["lines"]})

    skills_text = " ".join(sections.get("skills", []))
    groups = []
    for l in sections.get("skills", []):
        if ":" in l:
            g, items = l.split(":", 1)
            groups.append({"group": g.strip(" •-"), "items": [s.strip() for s in re.split(r"[,;|•]", items) if s.strip()]})
    if not groups:
        found = K.extract_skills(skills_text or text)
        groups = [{"group": "Skills", "items": found}]

    return {
        "basics": basics,
        "summary": " ".join(sections.get("summary", []))[:1200],
        "skills": groups,
        "experience": experience,
        "education": education,
        "projects": projects,
        "certifications": sections.get("certifications", []),
        "extras": [{"title": "Leadership & Activities", "items": sections["awards"]}] if sections.get("awards") else [],
    }


# ---------------------------------------------------------------- master template

RECRUITER_SYSTEM = (
    "You are a senior US technical and corporate recruiter with 25+ years of experience placing new grads, "
    "international students on F-1 OPT/STEM OPT, career changers and laid-off professionals. You write clean, "
    "ATS-friendly resumes for the US market: one column, standard headings, strong action verbs, quantified "
    "impact, no photos, no age/marital status, US date and phone formats. You NEVER invent employers, titles, "
    "dates, degrees, metrics or tools that are not supported by the candidate's own material. When a metric is "
    "missing you keep the bullet qualitative rather than making a number up. Never put visa or immigration status "
    "(OPT, STEM OPT, F-1, H-1B, sponsorship, green card, citizenship) anywhere in the resume or summary: work "
    "authorization is answered on the application form, and on a resume it invites early screening-out."
)

MASTER_SCHEMA = """{
 "basics": {"name": "", "email": "", "phone": "", "location": "City, ST", "linkedin": "", "github": "", "website": "", "headline": "short target headline"},
 "summary": "3 lines max",
 "skills": [{"group": "Languages", "items": ["..."]}],
 "experience": [{"company": "", "title": "", "location": "", "start": "Mon YYYY", "end": "Mon YYYY or Present", "bullets": ["..."]}],
 "education": [{"school": "", "degree": "", "field": "", "location": "", "start": "", "end": "", "gpa": "", "details": ["relevant coursework / honors"]}],
 "projects": [{"name": "", "tech": "", "link": "", "bullets": ["..."]}],
 "certifications": ["..."],
 "extras": [{"title": "Leadership & Activities", "items": ["..."]}]
}"""


def build_master(resume_text: str, profile: dict, use_ai: bool = True) -> tuple[dict, str]:
    """Returns (master_resume, mode) where mode is 'ai' or 'rules'."""
    if use_ai and llm.enabled():
        try:
            prompt = (
                f"Candidate situation: {K.SITUATIONS.get(profile.get('situation',''), 'unknown')}\n"
                f"Target notes from candidate: {profile.get('target_notes','')}\n\n"
                "Convert this resume into a MASTER resume JSON with this exact schema:\n"
                f"{MASTER_SCHEMA}\n\nRules: keep every real role, project and degree; rewrite bullets to "
                "'Action verb + what + how + measurable result' where the source supports it; group skills sensibly; "
                "include ALL experience (this master is a superset we tailor from later). Order experience newest first.\n\n"
                f"RESUME TEXT:\n{resume_text}"
            )
            data = normalize(llm.complete_json(RECRUITER_SYSTEM, prompt, effort="medium"))
            rough = heuristic_parse(resume_text)
            if len(data["experience"]) < len(rough["experience"]) or len(data["education"]) < len(rough["education"]) or not data["basics"].get("name"):
                db.log("AI master resume looked incomplete - using the rule-based version instead (edit it on the Master resume page).", "warn")
                return normalize(rough), "rules"
            return data, "ai"
        except llm.LLMUnavailable as e:
            db.log(f"AI master resume failed, using rules: {e}", "warn")
    return normalize(heuristic_parse(resume_text)), "rules"


_VISA_RX = re.compile(r"\s*(?:[|,;\u2022\u00b7-]\s*)?\b(?:on\s+)?(?:F-?1\s*)?(?:STEM\s+OPT|OPT|CPT|F-?1|H-?1B|H-?4(?:\s+EAD)?|EAD|green card(?: holder)?|"
                      r"(?:US|U\.S\.)\s+citizen|visa sponsorship|requires? sponsorship|work authori[sz]ation|authori[sz]ed to work[^.,;|]*)\b(?:\s+eligible)?", re.I)


def _no_visa(text: str) -> str:
    """Remove immigration-status mentions a model may add to a headline or summary."""
    out = _VISA_RX.sub("", text or "")
    out = re.sub(r"\s*\(\s*\)", "", out)
    out = re.sub(r"\s*([|,;])\s*(?=[|,;]|$)", "", out).strip(" |,;-")
    return re.sub(r"\s{2,}", " ", out)


def normalize(r: dict) -> dict:
    r = dict(r or {})
    b = r.get("basics") or {}
    r["basics"] = {k: b.get(k, "") or "" for k in ("name", "email", "phone", "location", "linkedin", "github", "website", "headline")}
    r["summary"] = _no_visa(r.get("summary") or "")
    r["basics"]["headline"] = _no_visa(r["basics"]["headline"])
    r["skills"] = [{"group": g.get("group", "Skills"), "items": [str(i) for i in g.get("items", []) if i]} for g in (r.get("skills") or []) if isinstance(g, dict)]
    r["experience"] = [{**{"company": "", "title": "", "location": "", "start": "", "end": "", "bullets": []}, **e} for e in (r.get("experience") or [])]
    r["education"] = [{**{"school": "", "degree": "", "field": "", "location": "", "start": "", "end": "", "gpa": "", "details": []}, **e} for e in (r.get("education") or [])]
    r["projects"] = [{**{"name": "", "tech": "", "link": "", "bullets": []}, **p} for p in (r.get("projects") or [])]
    r["certifications"] = [str(c) for c in (r.get("certifications") or [])]
    r["extras"] = [x for x in (r.get("extras") or []) if isinstance(x, dict)]
    return r


def resume_plaintext(r: dict) -> str:
    out = [r["basics"].get("headline", ""), r.get("summary", "")]
    for g in r.get("skills", []):
        out.append(", ".join(g["items"]))
    for e in r.get("experience", []):
        out.append(f"{e['title']} {e['company']}")
        out += e.get("bullets", [])
    for p in r.get("projects", []):
        out.append(f"{p['name']} {p.get('tech','')}")
        out += p.get("bullets", [])
    for ed in r.get("education", []):
        out.append(f"{ed['degree']} {ed['field']} {ed['school']}")
        out += ed.get("details", [])
    out += r.get("certifications", [])
    return "\n".join(x for x in out if x)


def years_experience(r: dict) -> float:
    total = 0.0
    for e in r.get("experience", []):
        ys = re.findall(r"(19|20)\d{2}", f"{e.get('start','')}")
        ye = re.findall(r"(19|20)\d{2}", f"{e.get('end','')}")
        try:
            s = int(re.search(r"(?:19|20)\d{2}", e.get("start", "")).group(0)) if ys else None
            en = int(re.search(r"(?:19|20)\d{2}", e.get("end", "")).group(0)) if ye else 2026
        except AttributeError:
            continue
        if s:
            title = (e.get("title") or "").lower()
            w = 0.5 if any(x in title for x in ("intern", "assistant", "student")) else 1.0
            total += max(0, en - s) * w
    return round(min(total, 40), 1)


# ---------------------------------------------------------------- role suggestions


def suggest_roles(master: dict, profile: dict, use_ai: bool = True) -> tuple[list[dict], str]:
    if use_ai and llm.enabled():
        try:
            prompt = (
                f"Candidate situation: {K.SITUATIONS.get(profile.get('situation',''), '')}\n"
                f"Work authorization: {profile.get('work_auth','')} | Needs sponsorship: {profile.get('needs_sponsorship','')}\n"
                f"Preferred locations: {profile.get('locations','')} | Remote: {profile.get('remote','')}\n"
                f"Candidate's own goals: {profile.get('target_notes','')}\n\n"
                f"MASTER RESUME:\n{json.dumps(master)[:30000]}\n\n"
                "Suggest exactly 30 US job titles this person can realistically land in the next 90 days, "
                "ranked by fit. Mix: ~15 core-fit titles, ~10 adjacent titles, ~5 stretch titles. Use the exact "
                "titles recruiters post on LinkedIn/Indeed (e.g. 'Data Analyst', not 'Data Ninja'). For "
                "international candidates favor roles and industries that commonly sponsor H-1B and are E-Verify "
                "employers. Return JSON: {\"roles\": [{\"title\": \"\", \"category\": \"\", \"fit\": 0-100, "
                "\"level\": \"Entry|Mid|Senior\", \"tier\": \"core|adjacent|stretch\", \"why\": \"one sentence\", "
                "\"search_terms\": [\"2-3 alternate titles\"], \"keywords\": [\"6-10 skills recruiters screen for\"], "
                "\"gaps\": \"what to strengthen\"}]}"
            )
            data = llm.complete_json(RECRUITER_SYSTEM, prompt, effort="medium")
            roles = data.get("roles", data if isinstance(data, list) else []) if isinstance(data, (dict, list)) else []
            roles = clean_roles(roles, master, profile)
            if len(roles) >= 10:
                return roles, "ai"
            db.log("AI role suggestions were too thin - using the built-in recruiter list.", "warn")
        except llm.LLMUnavailable as e:
            db.log(f"AI role suggestions failed, using rules: {e}", "warn")
    return heuristic_roles(master), "rules"


def _role_key(title: str) -> str:
    k = re.sub(r"[^a-z ]+", " ", title.lower())
    k = re.sub(r"\b(i{1,3}|iv|[1-4]|level)\b", " ", k)  # "Data Analyst II" searches the same as "Data Analyst"
    return re.sub(r"\s+", " ", k).strip()


def clean_roles(roles: list, master: dict, profile: dict) -> list[dict]:
    """Recruiter sanity checks on AI role ideas (small local models drift): no internships for graduates,
    nothing far above the candidate's level, no duplicates, and topped up to 30 from the rule-based list."""
    yrs = years_experience(master)
    student = profile.get("situation") == "student"
    out, seen = [], set()
    for r in roles:
        if not isinstance(r, dict) or not r.get("title"):
            continue
        t = re.sub(r"\s*\([^)]*\)\s*$", "", str(r["title"])).strip()  # "(Remote)", "(NYC)" are not titles
        r["title"] = t
        key = _role_key(t)
        if key in seen:
            continue
        if not student and re.search(r"\b(intern(ship)?|co-?op|apprentice)\b", t, re.I):
            continue
        if yrs < 5 and re.search(r"\b(senior|sr\.?|lead|principal|staff|director|head of|manager|vp)\b", t, re.I):
            continue
        if yrs >= 3 and re.search(r"\b(entry[- ]level|junior|jr\.?|graduate program|new grad)\b", t, re.I):
            continue
        seen.add(key)
        r.setdefault("tier", "core")
        r.setdefault("search_terms", [])
        r.setdefault("keywords", [])
        out.append(r)
    for r in heuristic_roles(master):
        if len(out) >= 30:
            break
        key = _role_key(r["title"])
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out[:30]


def heuristic_roles(master: dict) -> list[dict]:
    text = resume_plaintext(master).lower()
    have = set(K.extract_skills(text))
    yrs = years_experience(master)
    level = "Entry" if yrs < 2 else ("Mid" if yrs < 6 else "Senior")
    titles_held = " ".join(e.get("title", "") for e in master.get("experience", [])).lower()
    scored = []
    for title, (cat, kw) in K.ROLES.items():
        kws = [k for k in K.extract_skills(kw)] or kw.split()
        overlap = [k for k in kws if k in have]
        s = len(overlap) / max(len(kws), 1)
        if any(w in titles_held for w in title.lower().split() if len(w) > 3):
            s += 0.25
        scored.append((s, title, cat, kws, overlap))
    scored.sort(reverse=True)
    out = []
    for i, (s, title, cat, kws, overlap) in enumerate(scored[:30]):
        fit = int(min(97, 35 + s * 70))
        prefix = {"Entry": "Junior ", "Mid": "", "Senior": "Senior "}[level] if cat in ("Engineering", "Data & AI") else ""
        out.append({
            "title": (prefix + title).strip(), "category": cat, "fit": fit, "level": level,
            "tier": "core" if i < 15 else ("adjacent" if i < 25 else "stretch"),
            "why": f"Matches {len(overlap)} of {len(kws)} core skills: {', '.join(overlap[:6]) or 'transferable skills'}.",
            "search_terms": [title], "keywords": kws[:10],
            "gaps": ", ".join(k for k in kws if k not in overlap)[:120],
        })
    return out


# ---------------------------------------------------------------- per-job tailoring


def jd_keywords(jd: str) -> list[str]:
    return K.extract_skills(jd)


def keyword_report(resume: dict, jd: str) -> dict:
    want = jd_keywords(jd)
    have = set(K.extract_skills(resume_plaintext(resume)))
    matched = [k for k in want if k in have]
    missing = [k for k in want if k not in have]
    cov = round(100 * len(matched) / len(want)) if want else 0
    return {"matched": matched, "missing": missing, "coverage": cov}


_BOILERPLATE = re.compile(
    r"\n\s*(?:#+\s*)?(?:benefits|perks|what we offer|our benefits|compensation(?: and benefits)?|pay (?:range|transparency)|"
    r"salary range|equal (?:employment )?opportunity|eeo|we are an equal|accommodations?|privacy notice|"
    r"about (?:us|the company)|life at|why join us|disclaimer|e-verify)\b.*", re.I | re.S)


def jd_for_ai(text: str) -> str:
    """The parts of a job description that matter for tailoring. Benefits, legal boilerplate and 'about us'
    sections are cut, and local models get a shorter text: on a laptop CPU every 1,000 characters of prompt
    costs about 10 seconds."""
    t = re.sub(r"\n{3,}", "\n\n", text or "")
    head, tail = t[:600], t[600:]
    t = head + _BOILERPLATE.sub("", tail)  # the opening lines often name the team; never cut those
    limit = 4500 if llm.config()["provider"] == "ollama" else 15000
    return t[:limit]


def compact(obj) -> str:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


def tailor(master: dict, job: dict, profile: dict) -> tuple[dict, str]:
    if llm.enabled():
        try:
            prompt = (
                f"TARGET JOB: {job['title']} at {job['company']} ({job.get('location','')})\n\n"
                f"JOB DESCRIPTION:\n{jd_for_ai(job.get('description') or '')}\n\n"
                f"MASTER RESUME JSON:\n{compact(master)}\n\n"
                "Create the tailored one-page US resume for this job (two pages only if 8+ years experience). "
                "Same JSON schema as the master. Rules:\n"
                "1. Use only facts from the master. Reword, reorder, and drop - never invent.\n"
                "2. Mirror the JD's exact terminology where the candidate genuinely has the skill (ATS match).\n"
                "3. Headline = the job's title. Summary = 2-3 lines aimed at this role, describing the candidate by a "
                "title they actually held (e.g. 'Data analyst with...'), never claiming the target title as their own.\n"
                "4. Put the most relevant skills group first; drop irrelevant skills.\n"
                "5. Keep 3-6 bullets for recent/relevant roles, 1-3 for older ones; lead with the most relevant bullet.\n"
                "6. Include projects only if they strengthen the match (especially for new grads).\n"
                "Return JSON: {\"resume\": {...}, \"notes\": \"2 sentences on what you emphasized\"}"
            )
            data = llm.complete_json(RECRUITER_SYSTEM, prompt, effort="medium")
            res = data.get("resume", data) if isinstance(data, dict) else {}
            return guard_tailored(normalize(res), master, job), "ai"
        except llm.LLMUnavailable as e:
            db.log(f"AI tailoring failed for {job['company']}, using rules: {e}", "warn")
    return heuristic_tailor(master, job), "rules"


_STOPW = set("""a an and the of for to in on with by from at as into via using used use over per across within
our their your this that these those its it was were is are be been built build developed develop led lead
created create improved improve delivered deliver designed design managed manage worked work helped help
team teams data business new more than""".split())


def _words(t: str) -> set:
    return {w for w in re.findall(r"[a-z][a-z0-9+#./-]{2,}", (t or "").lower()) if w not in _STOPW}


def _nums(t: str) -> set:
    return set(re.findall(r"\d+(?:\.\d+)?", t or ""))


def _all_text(r: dict) -> str:
    return json.dumps(r, ensure_ascii=False).lower()


def _fact_check_bullets(ai_bullets: list, src_bullets: list, src_text: str, min_keep: int = 2) -> tuple[list, int]:
    """Keep a reworded bullet only if it is clearly one of the candidate's real bullets: it shares most of its
    words with one real bullet, adds at most 2 new words, and every number in it belongs to that bullet.
    Otherwise use the real bullet's own wording. Each real bullet is used once."""
    out, used, fixed = [], set(), 0
    for b in ai_bullets or []:
        bw = _words(b)
        best_i, score = None, 0.0
        for i, sb in enumerate(src_bullets):
            sc = len(bw & _words(sb)) / max(1, len(bw))
            if sc > score:
                best_i, score = i, sc
        if best_i is None or best_i in used:
            fixed += 1
            continue
        best = src_bullets[best_i]
        added = bw - _words(best)
        if score >= 0.5 and len(added) <= 2 and _nums(b) <= _nums(best):
            out.append(b)
        else:
            fixed += 1
            if score < 0.25:
                continue  # nothing like any real bullet: drop it
            out.append(best)  # rewritten too freely: the original wording
        used.add(best_i)
    for i, sb in enumerate(src_bullets):  # never leave a job thin because of the check
        if len(out) >= min(min_keep, len(src_bullets)):
            break
        if i not in used:
            out.append(sb)
            used.add(i)
    return out, fixed


def fact_check(ai: dict, master: dict, job: dict) -> dict:
    """Small local models copy requirements from the job post into the resume ('designed modular data
    models', 'dbt') or claim the target title. A recruiter or background check catches that, so every
    bullet, skill and claim must trace back to the master resume."""
    src_text = _all_text({k: v for k, v in master.items() if k != "basics"})  # links in basics are not skills
    jd_words = _words(job.get("description", ""))
    fixed = 0
    by_company = {(e.get("company") or "").strip().lower(): e for e in master.get("experience", [])}
    for e in ai.get("experience", []):
        src = by_company.get((e.get("company") or "").strip().lower())
        if src:
            e["title"] = src.get("title", e.get("title"))  # titles are facts, never reworded
            e["start"], e["end"] = src.get("start", e.get("start")), src.get("end", e.get("end"))
            first = src is (master.get("experience") or [None])[0]
            e["bullets"], n = _fact_check_bullets(e.get("bullets"), src.get("bullets", []), src_text, 3 if first else 2)
            fixed += n
    src_proj = [b for pr in master.get("projects", []) for b in pr.get("bullets", [])]
    for pr in ai.get("projects", []):
        pr["bullets"], n = _fact_check_bullets(pr.get("bullets"), src_proj, src_text)
        fixed += n
    groups = []
    for g in ai.get("skills", []):
        items = [i for i in g.get("items", []) if i and i.strip().lower() in src_text]
        fixed += len(g.get("items", [])) - len(items)
        if items:
            groups.append({**g, "items": items})
    have = {i.lower() for g in groups for i in g["items"]}
    if len(have) < 8:  # a 4-item skills line looks thin: keep the AI's picks first, then the rest of the real ones
        for g in master.get("skills", []):
            extra = [i for i in g.get("items", []) if i.lower() not in have]
            if extra:
                same = next((x for x in groups if x.get("group") == g.get("group")), None)
                if same:
                    same["items"] += extra
                else:
                    groups.append({**g, "items": extra})
                have |= {i.lower() for i in extra}
    ai["skills"] = groups or master.get("skills", [])
    # summary: no borrowed title, no wrong years
    summ = ai.get("summary", "")
    held = [e.get("title", "") for e in master.get("experience", []) if e.get("title")]
    target = (job.get("title") or "").strip()
    if target and summ.lower().startswith(target.lower()) and target.lower() not in [h.lower() for h in held]:
        summ = (held[0] if held else "Professional") + summ[len(target):]
        fixed += 1
    borrowed = {w for w in _words(summ) & jd_words if w not in src_text}
    if (len(borrowed) >= 2 or _nums(summ) - _nums(src_text)) and master.get("summary"):
        summ = master["summary"]  # words lifted from the job post ("modular", "governance") mean a made-up claim
        fixed += 1
    yrs = years_experience(master)
    if yrs >= 1:  # years are computed from the dates, never trusted from the text
        real = f"{int(yrs)}+" if yrs - int(yrs) >= 0.5 else f"{int(yrs)}"
        summ2 = re.sub(r"\b\d+\+?\s+years?\b", f"{real} years", summ, count=1)
        fixed += summ2 != summ
        summ = summ2
    ai["summary"] = summ
    if fixed:
        db.log(f"Fact check on the {job.get('company')} resume: fixed {fixed} item(s) the AI added that are not in "
               "your master resume.", "info")
    return ai


def guard_tailored(ai: dict, master: dict, job: dict) -> dict:
    """Small local models sometimes drop jobs, degrees or contact details. Never let that reach a recruiter:
    contact details always come from the master, and if any employer or school went missing we keep the
    rule-based tailored version and only borrow the AI's summary."""
    ai["basics"] = {**master.get("basics", {}), "headline": ai["basics"].get("headline") or job.get("title", "")}
    def keys(r, sec, f):
        return {(x.get(f) or "").strip().lower() for x in r.get(sec, []) if x.get(f)}
    lost = (keys(master, "experience", "company") - keys(ai, "experience", "company")) or \
           (keys(master, "education", "school") - keys(ai, "education", "school"))
    empty = not ai.get("experience") and master.get("experience")
    if lost or empty:
        safe = heuristic_tailor(master, job)
        if 40 < len(ai.get("summary", "")) < 700:
            safe["summary"] = ai["summary"]
        db.log(f"AI resume for {job.get('company')} dropped details - kept the safe version with the AI summary.", "warn")
        return fact_check(safe, master, job)
    return fact_check(ai, master, job)


def heuristic_tailor(master: dict, job: dict) -> dict:
    jd = (job.get("description") or "").lower()
    want = set(jd_keywords(jd))
    jd_words = set(re.findall(r"[a-z][a-z+#.]{2,}", jd))

    def score(text: str) -> float:
        t = text.lower()
        s = sum(2 for k in want if k in t)
        s += len(set(re.findall(r"[a-z][a-z+#.]{2,}", t)) & jd_words) * 0.1
        if re.search(r"\d", t):
            s += 0.5
        return s

    r = json.loads(json.dumps(master))
    r["basics"]["headline"] = job.get("title", r["basics"].get("headline", ""))
    for i, e in enumerate(r["experience"]):
        bs = sorted(e.get("bullets", []), key=score, reverse=True)
        e["bullets"] = bs[: (6 if i < 2 else 3)]
    for p in r["projects"]:
        p["bullets"] = sorted(p.get("bullets", []), key=score, reverse=True)[:3]
    r["projects"] = sorted(r["projects"], key=lambda p: score(p["name"] + " " + p.get("tech", "") + " " + " ".join(p["bullets"])), reverse=True)[:3]
    for g in r["skills"]:
        g["items"] = sorted(g["items"], key=lambda s: (s.lower() not in want, 0))
    r["skills"].sort(key=lambda g: -sum(1 for s in g["items"] if s.lower() in want))
    if not r.get("summary"):
        top = [s for g in r["skills"] for s in g["items"] if s.lower() in want][:4]
        r["summary"] = f"{job.get('title','')} candidate with hands-on experience in {', '.join(top) or 'the core skills of this role'}."
    return r


def _fact_check_letter(text: str, resume: dict, job: dict) -> str:
    """Drop sentences where the letter claims experience the resume doesn't show: a sentence about the
    candidate (not about 'you'/the company) that uses 2+ job-post words the resume never uses."""
    src = _all_text({k: v for k, v in resume.items() if k != "basics"})
    jd = _words(job.get("description", ""))
    company = (job.get("company") or "").lower()
    paras = []
    for para in text.split("\n\n"):
        keep = []
        for sent in re.split(r"(?<=[.!?])\s+", para.strip()):
            low = sent.lower()
            about_them = bool(re.search(r"\byou(r)?\b", low)) or (company and company in low)
            borrowed = {w for w in _words(sent) & jd if w not in src}
            if not about_them and len(borrowed) >= 2 and not low.startswith(("dear", "sincerely", "thank")):
                continue
            keep.append(sent)
        if keep:
            paras.append(" ".join(keep))
    return "\n\n".join(paras)


def cover_letter(resume: dict, job: dict, profile: dict) -> str:
    name = resume["basics"].get("name", "")
    if llm.enabled():
        try:
            prompt = (
                f"Write a concise US cover letter (200-260 words, 3 short paragraphs) for {name} applying to "
                f"{job['title']} at {job['company']}. Specific, warm, confident, zero clichés ('I am writing to express'). "
                "Reference 2 concrete accomplishments from the resume that map to the JD. Do not mention visa status. "
                "Do not invent facts, and never describe the candidate with a job title they have not held "
                "(say 'As a data analyst at Infosys', not 'As a Data Engineer'). Plain text, start with "
                "'Dear Hiring Team,' and end with the candidate's name.\n\n"
                f"JD:\n{jd_for_ai(job.get('description') or '')[:3500]}\n\nRESUME:\n{resume_plaintext(resume)}"
            )
            text = llm.complete(RECRUITER_SYSTEM, prompt, max_tokens=4000, effort="low").strip()
            if "Dear" in text:
                text = text[text.index("Dear"):]  # drop any notes the model wrote before the letter
            text = _fact_check_letter(text, resume, job)
            text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)  # no markdown bold in a letter
            if 100 <= len(text.split()) <= 450 and text.startswith("Dear"):
                return text
            db.log("AI cover letter came out malformed, using the template.", "warn")
        except llm.LLMUnavailable as e:
            db.log(f"AI cover letter failed, using template: {e}", "warn")
    exp = resume.get("experience") or []
    top_bullets = [b for e in exp[:2] for b in e.get("bullets", [])[:1]]
    recent = f"as {exp[0]['title']} at {exp[0]['company']}" if exp else "through my academic and project work"
    skills = [s for g in resume.get("skills", []) for s in g["items"]][:4]
    return (
        f"Dear Hiring Team,\n\n"
        f"I'm excited to apply for the {job['title']} role at {job['company']}. {recent[:1].upper() + recent[1:]}, I've built "
        f"strength in {', '.join(skills)}, which lines up closely with what your team is looking for.\n\n"
        + ("A few highlights: " + " ".join(b.rstrip(".") + "." for b in top_bullets) + "\n\n" if top_bullets else "")
        + f"I'd welcome the chance to bring the same focus and ownership to {job['company']}. Thank you for your "
        f"time and consideration - I look forward to speaking with you.\n\nSincerely,\n{name}"
    )


def answer_question(question: str, job: dict, master: dict, profile: dict) -> str:
    """Short answer for a free-text application question (only used when AI is on)."""
    if not llm.enabled():
        return ""
    try:
        prompt = (
            f"Application question for {job['title']} at {job['company']}: \"{question}\"\n"
            f"Candidate profile: {json.dumps({k: profile.get(k) for k in ('situation','work_auth','needs_sponsorship','salary','start_date','relocate')})}\n"
            f"Resume: {json.dumps(master)[:12000]}\n"
            "Answer in first person, 40-90 words, honest, specific, no invented facts. Plain text only."
        )
        return llm.complete(RECRUITER_SYSTEM, prompt, max_tokens=1500, effort="low").strip()
    except llm.LLMUnavailable:
        return ""


def files_dir_for(app_id: int) -> Path:
    p = db.FILES_DIR / "applications" / str(app_id)
    p.mkdir(parents=True, exist_ok=True)
    return p
