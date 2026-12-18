"""Render a resume JSON to ATS-friendly HTML (-> PDF via headless Chromium) and to DOCX."""
from __future__ import annotations

import html
from pathlib import Path

TEMPLATES = {
    "classic": {"label": "Classic (serif, conservative - finance, consulting, gov)", "font": "Georgia, 'Times New Roman', serif", "accent": "#111", "rule": "#111"},
    "modern": {"label": "Modern (clean sans - tech, product, startups)", "font": "Calibri, 'Segoe UI', Arial, sans-serif", "accent": "#1f3a8a", "rule": "#c7d2fe"},
    "compact": {"label": "Compact (fits more on one page)", "font": "Arial, Helvetica, sans-serif", "accent": "#0f172a", "rule": "#94a3b8"},
}


def e(s) -> str:
    return html.escape(str(s or ""))


def _dates(x: dict) -> str:
    s, en = x.get("start", ""), x.get("end", "")
    return f"{s} – {en}" if s and en else (s or en)


def resume_html(r: dict, template: str = "modern") -> str:
    t = TEMPLATES.get(template, TEMPLATES["modern"])
    b = r.get("basics", {})
    compact = template == "compact"
    contact = " &nbsp;|&nbsp; ".join(
        e(x) for x in [b.get("location"), b.get("phone"), b.get("email"), _short(b.get("linkedin")), _short(b.get("github")), _short(b.get("website"))] if x
    )
    parts = [f"<h1>{e(b.get('name'))}</h1>", f"<div class='contact'>{contact}</div>"]
    if r.get("summary"):
        parts.append(f"<h2>Summary</h2><p>{e(r['summary'])}</p>")
    if r.get("skills"):
        rows = "".join(f"<div><b>{e(g['group'])}:</b> {e(', '.join(g['items']))}</div>" for g in r["skills"] if g.get("items"))
        parts.append(f"<h2>Skills</h2><div class='skills'>{rows}</div>")
    if r.get("experience"):
        parts.append("<h2>Experience</h2>")
        for x in r["experience"]:
            parts.append(
                f"<div class='item'><div class='row'><span><b>{e(x.get('title'))}</b>, {e(x.get('company'))}"
                f"{(' – ' + e(x['location'])) if x.get('location') else ''}</span><span class='date'>{e(_dates(x))}</span></div>"
                + _ul(x.get("bullets")) + "</div>"
            )
    if r.get("projects"):
        parts.append("<h2>Projects</h2>")
        for p in r["projects"]:
            tech = f" <span class='muted'>| {e(p['tech'])}</span>" if p.get("tech") else ""
            parts.append(f"<div class='item'><div class='row'><span><b>{e(p.get('name'))}</b>{tech}</span><span class='date'>{e(_short(p.get('link')))}</span></div>{_ul(p.get('bullets'))}</div>")
    if r.get("education"):
        parts.append("<h2>Education</h2>")
        for d in r["education"]:
            deg = ", ".join(x for x in [d.get("degree"), d.get("field")] if x)
            gpa = f" – GPA {e(d['gpa'])}" if d.get("gpa") else ""
            parts.append(
                f"<div class='item'><div class='row'><span><b>{e(d.get('school'))}</b>{(' – ' + e(deg)) if deg else ''}{gpa}</span>"
                f"<span class='date'>{e(_dates(d))}</span></div>{_ul(d.get('details'))}</div>"
            )
    if r.get("certifications"):
        parts.append(f"<h2>Certifications</h2>{_ul(r['certifications'])}")
    for x in r.get("extras", []):
        if x.get("items"):
            parts.append(f"<h2>{e(x.get('title'))}</h2>{_ul(x['items'])}")
    fs = "10pt" if compact else "10.5pt"
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>{e(b.get('name'))} Resume</title><style>
@page {{ size: Letter; margin: {'0.45in' if compact else '0.6in'}; }}
body {{ font-family: {t['font']}; font-size: {fs}; color: #111; line-height: 1.32; margin: 0; }}
h1 {{ font-size: 20pt; margin: 0; text-align: center; color: {t['accent']}; letter-spacing: .5px; }}
.contact {{ text-align: center; font-size: 9.5pt; margin: 3px 0 6px; color: #333; }}
h2 {{ font-size: 11pt; text-transform: uppercase; letter-spacing: 1px; color: {t['accent']}; border-bottom: 1.2px solid {t['rule']}; margin: {'7px' if compact else '10px'} 0 4px; padding-bottom: 1px; }}
p {{ margin: 0; }}
.item {{ margin-bottom: {'3px' if compact else '6px'}; page-break-inside: avoid; }}
.row {{ display: flex; justify-content: space-between; gap: 12px; }}
.date {{ white-space: nowrap; color: #333; }}
.muted {{ color: #444; font-weight: normal; }}
ul {{ margin: 2px 0 0 0; padding-left: 16px; }}
li {{ margin: 0 0 1px 0; }}
.skills div {{ margin-bottom: 1px; }}
</style></head><body>{''.join(parts)}</body></html>"""


def _ul(items) -> str:
    items = [i for i in (items or []) if str(i).strip()]
    return "<ul>" + "".join(f"<li>{e(i)}</li>" for i in items) + "</ul>" if items else ""


def _short(url) -> str:
    return (url or "").replace("https://", "").replace("http://", "").replace("www.", "").rstrip("/")


def letter_html(text: str, r: dict) -> str:
    b = r.get("basics", {})
    paras = "".join(f"<p>{e(p)}</p>" for p in text.split("\n\n"))
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><style>
@page {{ size: Letter; margin: 0.9in; }} body {{ font-family: Calibri, 'Segoe UI', Arial, sans-serif; font-size: 11pt; line-height: 1.45; }}
p {{ margin: 0 0 12px; white-space: pre-line; }} .hdr {{ margin-bottom: 22px; }} .hdr b {{ font-size: 14pt; }}
</style></head><body><div class="hdr"><b>{e(b.get('name'))}</b><br>{e(' | '.join(x for x in [b.get('email'), b.get('phone'), b.get('location')] if x))}</div>{paras}</body></html>"""


def resume_docx(r: dict, path: Path) -> None:
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt, Inches

    d = docx.Document()
    for s in d.sections:
        s.left_margin = s.right_margin = Inches(0.7)
        s.top_margin = s.bottom_margin = Inches(0.6)
    st = d.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(10.5)
    st.paragraph_format.space_after = Pt(0)

    b = r.get("basics", {})
    p = d.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = p.add_run(b.get("name", ""))
    run.bold = True
    run.font.size = Pt(18)
    p = d.add_paragraph(" | ".join(x for x in [b.get("location"), b.get("phone"), b.get("email"), _short(b.get("linkedin")), _short(b.get("github"))] if x))
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    def head(t):
        p = d.add_paragraph()
        p.paragraph_format.space_before = Pt(8)
        r_ = p.add_run(t.upper())
        r_.bold = True
        r_.font.size = Pt(11)

    def bullets(items):
        for i in items or []:
            if str(i).strip():
                d.add_paragraph(str(i), style="List Bullet")

    def line(left, right=""):
        p = d.add_paragraph()
        p.paragraph_format.tab_stops.add_tab_stop(Inches(7.1), alignment=2)
        rr = p.add_run(left)
        rr.bold = True
        if right:
            p.add_run("\t" + right)

    if r.get("summary"):
        head("Summary")
        d.add_paragraph(r["summary"])
    if r.get("skills"):
        head("Skills")
        for g in r["skills"]:
            if g.get("items"):
                p = d.add_paragraph()
                p.add_run(g["group"] + ": ").bold = True
                p.add_run(", ".join(g["items"]))
    if r.get("experience"):
        head("Experience")
        for x in r["experience"]:
            line(f"{x.get('title','')}, {x.get('company','')}" + (f" – {x['location']}" if x.get("location") else ""), _dates(x))
            bullets(x.get("bullets"))
    if r.get("projects"):
        head("Projects")
        for x in r["projects"]:
            line(x.get("name", "") + (f" | {x['tech']}" if x.get("tech") else ""), _short(x.get("link")))
            bullets(x.get("bullets"))
    if r.get("education"):
        head("Education")
        for x in r["education"]:
            deg = ", ".join(y for y in [x.get("degree"), x.get("field")] if y)
            line(x.get("school", "") + (f" – {deg}" if deg else "") + (f" – GPA {x['gpa']}" if x.get("gpa") else ""), _dates(x))
            bullets(x.get("details"))
    if r.get("certifications"):
        head("Certifications")
        bullets(r["certifications"])
    for x in r.get("extras", []):
        if x.get("items"):
            head(x.get("title", ""))
            bullets(x["items"])
    d.save(str(path))
