"""Chromium automation (Playwright) on its own thread + event loop.

* Renders resumes / cover letters to PDF (headless).
* AI apply agent: opens the real application in a visible browser window and works through it page by
  page. Known questions are answered from the profile + answer bank; every other question (custom
  screening questions, dropdowns, "describe a time when...") is answered by the AI from the candidate's
  own resume and profile. It clicks Next/Continue through multi-page forms, attaches the tailored resume
  and cover letter, and submits when the candidate allowed auto-submit and nothing is left blank.
* LinkedIn Easy Apply assist (opt-in, capped per day): same agent inside LinkedIn's Easy Apply dialog,
  but it always stops on the final review step so the candidate clicks "Submit application" themselves.

Career-site accounts (Workday etc.): it creates one with a unique generated password kept in the OS credential
store and reads the verification email from Gmail (see accounts.py). It never solves CAPTCHAs and never hides that
it is automated: those moments are handed to the candidate ("Needs you").
"""
from __future__ import annotations

import asyncio
import json
import re
import sys
import threading
import time
from concurrent.futures import Future
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

from . import db

CONFIRM_RX = re.compile(
    r"(thank(s| you)( so much)? for (applying|your application|your interest)|application (was |has been )?(successfully )?(submitted|received|sent)"
    r"|we('|’)ve received your application|your application is (complete|on its way)|successfully applied|your application was sent)",
    re.I,
)
CLOSED_RX = re.compile(r"(no longer (accepting|available)|position has been filled|job (is )?(closed|expired)|page (you requested )?(was )?not found)", re.I)
CAPTCHA_SEL = 'iframe[src*="recaptcha/api2/anchor"], iframe[src*="hcaptcha.com"], iframe[src*="challenges.cloudflare.com"], .cf-turnstile, .h-captcha'
NEXT_RX = re.compile(r"^\s*(next|continue|review|save (and|&) continue|continue to next step|review your application|proceed)\b", re.I)
SUBMIT_RX = re.compile(r"^\s*(submit( application| my application)?|send application|apply|finish|complete application)\s*$", re.I)
LI_DIALOG = '[role="dialog"]'

COLLECT_JS = r"""
(rootSel) => {
  const root = rootSel ? (document.querySelector(rootSel) || document) : document;
  const vis = el => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    if (el.type === 'file') { const p = el.closest('label, div, span, form') || el.parentElement; return !!(p && p.getClientRects().length); }
    return (r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'); };
  document.querySelectorAll('[data-jp]').forEach(e => e.removeAttribute('data-jp'));   // forget the previous page
  const txt = n => (n ? (n.innerText || n.textContent || '') : '').replace(/\s+/g, ' ').trim();
  const labelFor = el => {
    let t = '';
    if (el.id) { const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`); if (l) t = txt(l); }
    if (!t) { const l = el.closest('label'); if (l) t = txt(l); }
    if (!t) t = el.getAttribute('aria-label') || '';
    if (!t) { const lb = el.getAttribute('aria-labelledby'); if (lb) t = lb.split(' ').map(i => txt(document.getElementById(i))).join(' '); }
    if (!t) { let p = el.parentElement;
      for (let i = 0; i < 5 && p && !t; i++) { const lab = p.querySelector('label, legend, .label, .application-label, [class*="label"]');
        if (lab && !lab.contains(el)) t = txt(lab); p = p.parentElement; } }
    return t.slice(0, 300);
  };
  const groupLabel = el => {
    const same = el.name ? [...root.querySelectorAll(`input[name="${CSS.escape(el.name)}"]`)] : [el];
    if (el.type === 'checkbox' && same.length <= 1) return '';           // a lone checkbox (consent etc.)
    const fs = el.closest('fieldset'); if (fs) { const lg = fs.querySelector('legend'); if (lg) return txt(lg); }
    let p = el.parentElement;
    while (p && !same.every(x => p.contains(x))) p = p.parentElement;    // smallest box holding the whole group
    for (let i = 0; i < 3 && p; i++) {
      const cands = [...p.querySelectorAll('legend, label, [class*="question"], [class*="label"], p, span, div')]
        .filter(n => !same.some(x => n.contains(x)) && !n.querySelector('input,select,textarea') && txt(n).length > 3);
      if (cands.length) return txt(cands[0]);
      p = p.parentElement;
    }
    return '';
  };
  const out = []; let i = 0;
  root.querySelectorAll('input, textarea, select').forEach(el => {
    const type = (el.type || el.tagName).toLowerCase();
    if (['hidden', 'submit', 'button', 'image', 'reset', 'search', 'password'].includes(type)) return;
    if (!vis(el) || el.disabled || el.readOnly && type !== 'file') return;
    el.setAttribute('data-jp', String(i));
    const o = { i: i++, tag: el.tagName.toLowerCase(), type, name: el.name || el.id || '', label: labelFor(el),
      required: el.required || el.getAttribute('aria-required') === 'true' || /\*\s*$/.test(labelFor(el)),
      value: (type === 'checkbox' || type === 'radio') ? el.checked : (el.value || ''), role: el.getAttribute('role') || '' };
    if (el.tagName === 'SELECT') { o.options = [...el.options].map(x => x.text.trim()); o.empty = el.value === '' || /^(select|choose|--|please)/i.test(el.options[el.selectedIndex]?.text || ''); }
    if (type === 'radio' || type === 'checkbox') o.group = groupLabel(el);
    out.push(o);
  });
  return out;
}
"""

BUTTONS_JS = r"""
(rootSel) => {
  const root = rootSel ? (document.querySelector(rootSel) || document) : document;
  document.querySelectorAll('[data-jpb]').forEach(e => e.removeAttribute('data-jpb'));
  const out = []; let i = 0;
  root.querySelectorAll('button, input[type=submit], a[role=button], [role=button]').forEach(b => {
    const r = b.getBoundingClientRect(); if (!r.width || !r.height || b.disabled) return;
    const t = (b.innerText || b.value || b.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim();
    if (!t || t.length > 60) return;
    b.setAttribute('data-jpb', String(i)); out.push({ i: i++, text: t, aria: b.getAttribute('aria-label') || '' });
  });
  return out;
}
"""


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]", " ", (s or "").lower()).strip()


def _is_empty(f: dict) -> bool:
    if f["tag"] == "select":
        return bool(f.get("empty"))
    if f["type"] in ("radio", "checkbox"):
        return not f["value"]
    return not str(f["value"]).strip()


def _tb() -> str:
    """The traceback lines from JobPilot's own code (the Playwright internals are noise)."""
    import traceback
    fr = [f for f in traceback.extract_tb(__import__("sys").exc_info()[2]) if "site-packages" not in f.filename]
    return "".join(traceback.format_list(fr))[-1500:]


class Worker:
    def __init__(self):
        self.loop: asyncio.AbstractEventLoop | None = None
        self._pw = None
        self._headless = None
        self._ctx = None
        self._ready = threading.Event()
        threading.Thread(target=self._run, daemon=True, name="browser-worker").start()
        self._ready.wait(10)

    def _run(self):
        loop = asyncio.ProactorEventLoop() if sys.platform == "win32" else asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self.loop = loop
        self._ready.set()
        loop.run_forever()

    def submit(self, coro) -> Future:
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    async def _playwright(self):
        if self._pw is None:
            from playwright.async_api import async_playwright

            self._pw = await async_playwright().start()
        return self._pw

    # ------------------------------------------------------------------ PDF
    async def pdf(self, html: str, path: Path) -> None:
        pw = await self._playwright()
        if self._headless is None or not self._headless.is_connected():
            self._headless = await pw.chromium.launch(headless=True)
        page = await self._headless.new_page()
        try:
            await page.set_content(html, wait_until="load")
            await page.pdf(path=str(path), format="Letter", print_background=True, prefer_css_page_size=True)
        finally:
            await page.close()

    # ------------------------------------------------------------------ visible browser
    async def context(self):
        pw = await self._playwright()
        if self._ctx is not None:
            return self._ctx  # reset to None by the on-close handler when the window is closed
        prof = db.DATA_DIR / "browser_profile"
        prof.mkdir(exist_ok=True)
        self._ctx = await pw.chromium.launch_persistent_context(
            str(prof), headless=False, viewport=None, args=["--start-maximized"], accept_downloads=False,
        )
        self._ctx.on("close", lambda *_: setattr(self, "_ctx", None))
        return self._ctx

    async def open_url(self, url: str):
        ctx = await self.context()
        page = await ctx.new_page()
        await page.goto(url)

    # ------------------------------------------------------------------ apply (the agent)
    async def apply(self, app_id: int, auto_submit: bool, _retry: bool = True) -> dict:
        from . import pipeline

        app = pipeline.app_with_job(app_id)
        if not app:
            return {"ok": False, "reason": "Application not found"}
        job = app["job"]
        url = apply_url(job)
        linkedin = "linkedin.com" in url
        cfg = db.get("autopilot", {}) or {}
        if linkedin:
            if not cfg.get("linkedin_assist"):
                msg = "LinkedIn Easy Apply assist is off (Settings > Autopilot). Open the posting to apply yourself."
                pipeline.needs_you(app_id, msg)
                return {"ok": False, "needs_you": True, "reason": msg}
            cap = int(cfg.get("linkedin_daily_cap", 10))
            if linkedin_count_today(exclude=app_id) >= cap:
                msg = f"Today's LinkedIn limit ({cap}) reached - it protects your LinkedIn account. Continues tomorrow."
                pipeline.needs_you(app_id, msg)
                return {"ok": False, "needs_you": True, "reason": msg}

        ctx = await self.context()
        page = await ctx.new_page()
        db.ex("UPDATE applications SET stage='applying', last_update=? WHERE id=?", (db.now(), app_id))
        db.event(app_id, "apply_started", url)
        try:
            resp = await page.goto(url, wait_until="domcontentloaded", timeout=45000)
            if resp is not None and resp.status in (404, 410):
                return pipeline.mark_failed(app_id, "Job posting is closed (page not found)")
            await page.wait_for_timeout(2500)
            if CLOSED_RX.search((await page.inner_text("body"))[:5000]):
                return pipeline.mark_failed(app_id, "Job posting is closed")

            root = None
            if linkedin:
                if re.search(r"/(login|authwall|checkpoint|uas/login)", page.url) or await page.locator('input[type="password"]').count():
                    return self._hand_over(page, app_id, "Sign in to LinkedIn in this window once (JobPilot remembers it), then click Auto-fill again.")
                page, root = await self._open_linkedin(page, app_id)
                if page is None:
                    return {"ok": False, "needs_you": True}
                if root is None:
                    linkedin = False  # "Apply on company website" - continue on the employer's site
            elif not await self._has_form(page):
                await self._click_text(page, None, re.compile(r"^\s*(apply( for this job| now)?|apply manually|i'?m interested)\s*$", re.I))
                await page.wait_for_timeout(2500)

            totals = {"filled": [], "ai": [], "pages": 0}
            account_steps = 0
            for _ in range(16):  # page-by-page through multi-step forms
                if await page.locator('input[type="password"]:visible').count():
                    account_steps += 1
                    why = await self._account_step(page, app) if account_steps <= 4 else "Sign-in didn't complete after several tries."
                    if why:
                        return self._hand_over(page, app_id, why + " Do it in this window, then click Auto-fill again - it continues from there.", totals)
                    continue
                if not await self._has_form(page, root) and not await self._find_button(page, root, NEXT_RX):
                    if totals["pages"] == 0:
                        return self._hand_over(page, app_id, "No application form found automatically. The window is open for you.")
                    break
                totals["pages"] += 1
                rep = await self._fill(page, app, root)
                totals["filled"] += rep["filled"]
                if (db.get("autopilot", {}) or {}).get("ai_agent", True):
                    totals["ai"] += await self._ai_fill(page, app, root)
                missing = await self._missing(page, root)
                captcha = await self._captcha(page)
                db.event(app_id, "autofilled", f"page {totals['pages']}: {len(rep['filled'])} known answers, "
                                               f"{len(totals['ai'])} AI answers so far; missing: {', '.join(missing[:6]) or 'none'}; captcha: {captcha}")
                if missing or captcha:
                    why = ("A CAPTCHA is shown - tick it, then click Submit." if captcha else
                           f"Please answer: {', '.join(missing[:5])}")
                    return self._hand_over(page, app_id, why, totals)
                submit = await self._find_button(page, root, SUBMIT_RX)
                if submit is not None:
                    if linkedin:
                        return self._hand_over(page, app_id, "Everything is filled in. Review it in the LinkedIn window and click 'Submit application'.", totals)
                    if auto_submit:
                        if await self._press_submit(page, root, submit):
                            pipeline.mark_applied(app_id, f"Auto-submitted by the JobPilot agent ({totals['pages']} page(s), {len(totals['ai'])} AI answers)")
                            await page.wait_for_timeout(1500)
                            await page.close()
                            return {"ok": True, "submitted": True, **totals}
                        return self._hand_over(page, app_id, "Clicked Submit but the site showed an error. Please check the form.", totals)
                    return self._hand_over(page, app_id, "Everything is filled in. Review the form and click Submit.", totals)
                nxt = await self._find_button(page, root, NEXT_RX)
                if nxt is None:
                    break
                await self._click_btn(page, root, nxt)
                await page.wait_for_timeout(2500)
                if await self._confirmed(page):
                    pipeline.mark_applied(app_id, "Submitted (confirmation detected)")
                    return {"ok": True, "submitted": True, **totals}
            return self._hand_over(page, app_id, "Filled what it could. Please finish the form and click Submit.", totals)
        except Exception as ex:  # noqa: BLE001 - report every failure to the candidate
            if _retry and "has been closed" in str(ex):
                # the browser window was closed or crashed mid-form (seen once in testing): start fresh, once
                db.log(f"Browser window closed during application #{app_id} - starting it again.", "warn")
                self._ctx = None
                db.ex("UPDATE applications SET stage='queued' WHERE id=?", (app_id,))
                return await self.apply(app_id, auto_submit, _retry=False)
            db.log(f"Apply error #{app_id}: {ex}\n{_tb()}", "error")
            return pipeline.mark_failed(app_id, f"Browser error: {str(ex)[:160]}")

    # ------------------------------------------------------------------ career-site accounts
    async def _account_step(self, page, app: dict) -> str:
        """Sign in, or create an account, on an employer portal. Returns '' when done, else why the candidate is needed."""
        from urllib.parse import urlparse

        from . import accounts

        cfg = db.get("autopilot", {}) or {}
        host = urlparse(page.url).hostname or ""
        company = app["job"].get("company", "")
        if re.search(r"(linkedin|indeed|google|microsoft|live|apple|facebook)\.com$", host):
            return f"Please sign in to {host} yourself (JobPilot never creates or signs in to those accounts)."
        if not cfg.get("auto_accounts", True):
            return f"{host} asks you to sign in or create an account (automatic accounts are off in Settings > Autopilot)."
        if await self._captcha(page):
            return f"{host} shows a CAPTCHA on its sign-in page - please complete it."
        pw_fields = page.locator('input[type="password"]:visible')
        n_pw = await pw_fields.count()
        creds = accounts.get(host)
        email_box = page.locator('input[type="email"]:visible, input[autocomplete="username"]:visible, input[autocomplete="email"]:visible, '
                                 'input[name*="email" i]:visible, input[id*="email" i]:visible, input[data-automation-id="email"]:visible, '
                                 'input[name*="user" i]:visible').first
        if n_pw >= 2:  # sign-up form: email + password + confirm password
            addr = creds["email"] if creds else accounts.login_email()
            if not addr:
                return "Add your email in Settings > About you so JobPilot can create site accounts."
            pw = creds["password"] if creds else accounts.gen_password()
            if not creds:
                accounts.save(host, addr, pw, company)  # saved before submitting so it is never lost
            if await email_box.count():
                await email_box.fill(addr)
            for k in range(n_pw):
                await pw_fields.nth(k).fill(pw)
            boxes = page.locator('input[type="checkbox"]:visible')
            for k in range(await boxes.count()):
                b = boxes.nth(k)
                lab = await b.evaluate("e => (e.closest('label')?.innerText || document.querySelector(`label[for='${e.id}']`)?.innerText || e.getAttribute('aria-label') || '')")
                if re.search(r"(agree|accept|terms|privacy|consent|acknowledge)", lab or "", re.I) and not await b.is_checked():
                    await b.check(force=True)
            started = datetime.now()
            btn = await self._find_button(page, None, re.compile(r"^\s*(create (an )?account|sign ?up|register|create)\s*$", re.I))
            if not btn:
                return f"Couldn't find the Create Account button on {host}."
            await self._click_btn(page, None, btn)
            await page.wait_for_timeout(3500)
            body = (await page.inner_text("body"))[:6000]
            if re.search(r"(already (exists|registered|in use|have an account)|account with this email)", body, re.I):
                accounts.forget(host)
                return f"You already have an account on {host} from before. Sign in once (use 'Forgot password' if needed)."
            if await self._captcha(page):
                return f"{host} shows a CAPTCHA - please complete it to finish creating the account."
            db.event(app["id"], "account_created", f"{host} as {addr}")
            if re.search(r"(verify|verification|confirm your (email|account)|activate|check your (email|inbox)|code (was )?sent|enter the code)", body, re.I):
                return await self._verify(page, host, company, started)
            return ""
        # one password box: sign-in
        if creds:
            if await email_box.count():
                await email_box.fill(creds["email"])
            await pw_fields.first.fill(creds["password"])
            btn = await self._find_button(page, None, re.compile(r"^\s*(sign ?in|log ?in|continue|submit|next)\s*$", re.I))
            if not btn:
                await pw_fields.first.press("Enter")
            else:
                await self._click_btn(page, None, btn)
            await page.wait_for_timeout(3500)
            if await page.locator('input[type="password"]:visible').count():
                body = (await page.inner_text("body"))[:5000]
                if re.search(r"(verify|not (been )?(verified|activated)|confirm your email)", body, re.I) and not creds.get("verified"):
                    return await self._verify(page, host, company, datetime.fromisoformat(creds["created"]))
                if re.search(r"(incorrect|invalid|wrong|doesn'?t match|failed)", body, re.I):
                    return f"The saved password for {host} was rejected (see Settings > Career-site accounts)."
            accounts.mark(host, verified=True)
            db.event(app["id"], "signed_in", host)
            return ""
        link = await self._find_button(page, None, re.compile(r"^\s*(create (an )?account|sign ?up|register|new user\??|don'?t have an account\??.*)\s*$", re.I))
        if link is None:
            anchor = page.locator('a:visible', has_text=re.compile(r"(create (an )?account|sign ?up|register)", re.I)).first
            if await anchor.count():
                await anchor.click()
                await page.wait_for_timeout(2500)
                return ""
            return f"{host} asks you to sign in, and JobPilot has no saved account there and couldn't find 'Create Account'."
        await self._click_btn(page, None, link)
        await page.wait_for_timeout(2500)
        return ""

    async def _verify(self, page, host: str, company: str, started: datetime) -> str:
        from . import accounts

        loop = asyncio.get_running_loop()
        got = await loop.run_in_executor(None, accounts.wait_for_verification, started, host, company)
        if got.get("error"):
            return got["error"]
        if got.get("link"):
            vp = await page.context.new_page()
            await vp.goto(got["link"], wait_until="domcontentloaded", timeout=45000)
            await vp.wait_for_timeout(3000)
            await vp.close()
            accounts.mark(host, verified=True)
            await page.reload(wait_until="domcontentloaded")
            await page.wait_for_timeout(2500)
            return ""
        code_box = page.locator('input[autocomplete="one-time-code"]:visible, input[name*="code" i]:visible, input[id*="code" i]:visible, '
                                'input[aria-label*="code" i]:visible, input[placeholder*="code" i]:visible').first
        if not await code_box.count():
            return f"Got the code {got['code']} from Gmail but couldn't find where to type it on {host}."
        await code_box.fill(got["code"])
        btn = await self._find_button(page, None, re.compile(r"^\s*(verify|confirm|continue|submit|next)\b", re.I))
        if btn:
            await self._click_btn(page, None, btn)
        else:
            await code_box.press("Enter")
        await page.wait_for_timeout(3000)
        accounts.mark(host, verified=True)
        return ""

    def _hand_over(self, page, app_id: int, why: str, totals: dict | None = None) -> dict:
        from . import pipeline

        pipeline.needs_you(app_id, why)
        self._watch(page, app_id)
        return {"ok": True, "submitted": False, "needs_you": True, "reason": why, **(totals or {})}

    async def _open_linkedin(self, page, app_id: int):
        """Returns (page, root). root=LI_DIALOG for Easy Apply, None for an external company site,
        page=None if the candidate is needed."""
        easy = page.locator('button.jobs-apply-button, button[aria-label*="Easy Apply" i], button:has-text("Easy Apply")').first
        if await easy.count() and await easy.is_visible():
            await easy.click(timeout=8000)
            await page.wait_for_timeout(2000)
            return page, LI_DIALOG
        ext = page.locator('button[aria-label*="Apply" i], a:has-text("Apply")').first
        if await ext.count() and await ext.is_visible():
            try:
                async with page.context.expect_page(timeout=8000) as new:
                    await ext.click()
                newp = await new.value
                await newp.wait_for_load_state("domcontentloaded")
                await newp.wait_for_timeout(2500)
                db.event(app_id, "external", f"LinkedIn sent us to the company site: {newp.url}")
                return newp, None
            except Exception:
                pass
        if CONFIRM_RX.search((await page.inner_text("body"))[:6000]) or re.search(r"\bapplied\b", (await page.inner_text("body"))[:3000], re.I):
            from . import pipeline

            pipeline.mark_applied(app_id, "LinkedIn shows you already applied")
            return None, None
        self._hand_over(page, app_id, "Couldn't find LinkedIn's Apply button. The window is open for you.")
        return None, None

    def _watch(self, page, app_id: int):
        async def watch():
            from . import pipeline

            deadline = time.time() + 60 * 60
            while time.time() < deadline:
                if page.is_closed():
                    a = db.one("SELECT stage FROM applications WHERE id=?", (app_id,))
                    if a and a["stage"] in ("applying", "needs_you"):
                        db.ex("UPDATE applications SET stage='ready', last_update=? WHERE id=?", (db.now(), app_id))
                        db.event(app_id, "window_closed", "Browser tab closed before a confirmation was seen. Back in your queue - use 'I applied' if you did submit.")
                    return
                try:
                    if await self._confirmed(page):
                        pipeline.mark_applied(app_id, "Submitted by you (confirmation detected)")
                        return
                except Exception:
                    pass
                await asyncio.sleep(3)

        asyncio.ensure_future(watch())

    async def _has_form(self, page, root=None) -> bool:
        for f in page.frames:
            try:
                scope = f.locator(root) if root else f.locator("body")
                n = await scope.locator('input:not([type=hidden]):not([type=search]), textarea, select').count()
                if n >= (1 if root else 2):
                    return True
            except Exception:
                continue
        return False

    async def _find_button(self, page, root, rx) -> tuple | None:
        for f in page.frames:
            try:
                btns = await f.evaluate(BUTTONS_JS, root)
            except Exception:
                continue
            for b in reversed(btns):  # primary actions are usually last
                if rx.search(b["text"]) or rx.search(b["aria"]):
                    if rx is NEXT_RX and SUBMIT_RX.search(b["text"]):
                        continue
                    return (f, b["i"])
        return None

    async def _click_btn(self, page, root, ref):
        f, i = ref
        await f.locator(f'[data-jpb="{i}"]').click(timeout=8000)

    async def _click_text(self, page, root, rx):
        ref = await self._find_button(page, root, rx)
        if ref:
            await self._click_btn(page, root, ref)

    async def _captcha(self, page) -> bool:
        for f in page.frames:
            try:
                loc = f.locator(CAPTCHA_SEL)
                for k in range(await loc.count()):
                    if await loc.nth(k).is_visible():
                        return True
            except Exception:
                continue
        return False

    async def _confirmed(self, page) -> bool:
        if re.search(r"(confirmation|thank|submitted|success)", page.url, re.I):
            return True
        for f in page.frames:
            try:
                if CONFIRM_RX.search((await f.inner_text("body"))[:6000]):
                    return True
            except Exception:
                continue
        return False

    async def _press_submit(self, page, root, ref) -> bool:
        await self._click_btn(page, root, ref)
        for _ in range(20):
            await page.wait_for_timeout(1000)
            if await self._confirmed(page):
                return True
        return False

    async def _missing(self, page, root) -> list[str]:
        out = []
        for f in page.frames:
            try:
                fields = await f.evaluate(COLLECT_JS, root)
            except Exception:
                continue
            groups: dict[str, bool] = {}
            for fld in fields:
                if fld["type"] == "radio":
                    k = fld["group"] or fld["name"]
                    groups[k] = groups.get(k, False) or bool(fld["value"])
                    if fld["required"]:
                        groups.setdefault("__req__" + k, True)
                    continue
                if fld["type"] == "file":
                    continue  # browsers hide the chosen file's value from scripts; checked during the fill
                if fld["required"] and _is_empty(fld):
                    out.append((fld["label"] or fld["name"])[:80])
            for k, v in list(groups.items()):
                if not k.startswith("__req__") and not v and groups.get("__req__" + k):
                    out.append(k[:80])
        return sorted(set(out))

    async def _fill(self, page, app: dict, root=None) -> dict:
        """Pass 1: questions the profile / answer bank already answers (fast, no AI)."""
        from . import answers

        filled, missing = [], []
        plan_ctx = answers.context(app)
        for f in page.frames:
            try:
                fields = await f.evaluate(COLLECT_JS, root)
            except Exception:
                continue
            radios_done = set()
            for fld in fields:
                loc = f.locator(f'[data-jp="{fld["i"]}"]')
                label = fld["label"] or fld["name"]
                try:
                    if fld["type"] == "file":
                        path = answers.file_for(fld, plan_ctx)
                        if path:
                            await loc.set_input_files(path)
                            filled.append(label or "file")
                        elif fld["required"]:
                            missing.append(label or "file upload")
                        continue
                    if fld["type"] in ("radio", "checkbox"):
                        key = fld["group"] or label
                        if fld["type"] == "radio" and key in radios_done:
                            continue
                        if fld["type"] == "checkbox" and not fld["group"]:
                            if re.search(r"(agree|acknowledge|consent|certify|confirm|privacy|terms)", label, re.I) and not fld["value"]:
                                await loc.check(timeout=3000)
                                filled.append(label[:60])
                            continue
                        if any(o["value"] for o in fields if o["type"] == fld["type"] and (o.get("group") or o["label"]) == key):
                            radios_done.add(key)
                            continue  # already answered
                        want = answers.answer_for(fld["group"] or label, plan_ctx, kind="choice", use_ai=False)
                        if want is None:
                            continue
                        opts = [o for o in fields if o["type"] == fld["type"] and (o.get("group") or o["label"]) == key] if fld["group"] else [fld]
                        best = _best_option([o["label"] for o in opts], want)
                        if best is not None:
                            await f.locator(f'[data-jp="{opts[best]["i"]}"]').check(timeout=3000, force=True)
                            filled.append(key[:60])
                            radios_done.add(key)
                        continue
                    if not _is_empty(fld):
                        continue  # site prefilled it (e.g. from resume parsing) - leave as is
                    want = answers.answer_for(label, plan_ctx, kind="select" if fld["tag"] == "select" else ("long" if fld["tag"] == "textarea" else "text"), use_ai=False)
                    if want is None or want == "":
                        continue
                    await self._set_value(page, f, loc, fld, want)
                    filled.append(label[:60])
                except Exception as ex:  # noqa: BLE001
                    db.log(f"Fill skipped '{label[:50]}': {str(ex)[:80]}", "debug")
        return {"filled": filled, "missing_required": sorted(set(missing))}

    async def _set_value(self, page, f, loc, fld, want) -> bool:
        if fld["tag"] == "select":
            best = _best_option(fld.get("options", []), want)
            if best is None:
                return False
            await loc.select_option(index=best, timeout=3000)
        elif fld["role"] == "combobox":
            await loc.fill(str(want), timeout=3000)
            await page.wait_for_timeout(800)
            await loc.press("ArrowDown")
            await loc.press("Enter")
        else:
            await loc.fill(str(want), timeout=3000)
        return True

    async def _ai_fill(self, page, app: dict, root=None) -> list[dict]:
        """Pass 2: the AI agent answers every question still blank on this page."""
        from . import answers, llm

        if not llm.enabled():
            return []
        done = []
        for f in page.frames:
            try:
                fields = await f.evaluate(COLLECT_JS, root)
            except Exception:
                continue
            questions, targets = [], {}
            seen_groups = set()
            for fld in fields:
                if fld["type"] == "file" or (fld["type"] == "checkbox" and not fld["group"]):
                    continue
                if fld["type"] in ("radio", "checkbox"):
                    key = fld["group"] or fld["label"]
                    if key in seen_groups:
                        continue
                    seen_groups.add(key)
                    opts = [o for o in fields if o["type"] == fld["type"] and (o.get("group") or o["label"]) == key]
                    if any(o["value"] for o in opts):
                        continue
                    qid = f"q{len(questions)}"
                    questions.append({"id": qid, "question": key, "type": "multi-choice" if fld["type"] == "checkbox" else "single-choice",
                                      "options": [o["label"] for o in opts], "required": any(o["required"] for o in opts)})
                    targets[qid] = ("group", opts)
                    continue
                if not _is_empty(fld) or not (fld["label"] or fld["name"]):
                    continue
                qid = f"q{len(questions)}"
                q = {"id": qid, "question": fld["label"] or fld["name"], "type": "dropdown" if fld["tag"] == "select" else ("paragraph" if fld["tag"] == "textarea" else "short text"),
                     "required": fld["required"]}
                if fld["tag"] == "select":
                    q["options"] = [o for o in fld.get("options", []) if o and not re.match(r"^(select|choose|--|please)", o, re.I)][:60]
                questions.append(q)
                targets[qid] = ("field", fld)
            if not questions:
                continue
            loop = asyncio.get_running_loop()
            result = await loop.run_in_executor(None, answers.ai_answers, questions, app)
            for qid, val in result.items():
                if val in (None, "", []) or qid not in targets:
                    continue
                kind, tgt = targets[qid]
                try:
                    if kind == "group":
                        vals = val if isinstance(val, list) else [val]
                        for v in vals:
                            best = _best_option([o["label"] for o in tgt], v)
                            if best is not None:
                                await f.locator(f'[data-jp="{tgt[best]["i"]}"]').check(timeout=3000, force=True)
                        qtext = next(q["question"] for q in questions if q["id"] == qid)
                    else:
                        ok = await self._set_value(page, f, f.locator(f'[data-jp="{tgt["i"]}"]'), tgt, val)
                        if not ok:
                            continue
                        qtext = tgt["label"] or tgt["name"]
                    done.append({"q": qtext[:200], "a": val if isinstance(val, str) else ", ".join(map(str, val))})
                    db.event(app["id"], "ai_answer", f"{qtext[:160]} → {str(val)[:300]}")
                except Exception as ex:  # noqa: BLE001
                    db.log(f"AI answer not applied for '{qid}': {str(ex)[:80]}", "debug")
        return done


def linkedin_count_today(exclude: int = 0) -> int:
    today = datetime.now().date().isoformat()
    row = db.one(
        "SELECT COUNT(DISTINCT e.app_id) n FROM events e JOIN applications a ON a.id=e.app_id JOIN jobs j ON j.id=a.job_id "
        "WHERE e.kind='apply_started' AND substr(e.ts,1,10)=? AND e.app_id!=? AND (j.url LIKE '%linkedin.com%' OR j.apply_url LIKE '%linkedin.com%')",
        (today, exclude),
    )
    return row["n"] if row else 0


def _best_option(options: list[str], want) -> int | None:
    if not options:
        return None
    w = _norm(str(want))
    opts = [_norm(o) for o in options]
    if w in ("yes", "no"):
        for i, o in enumerate(opts):
            if o.split(" ")[:1] == [w]:
                return i
        return None
    if w == "decline":
        for i, o in enumerate(opts):
            if re.search(r"(decline|not wish|prefer not|don t wish|do not want|not to (say|answer|disclose)|choose not)", o):
                return i
        return None
    for i, o in enumerate(opts):
        if o and (o == w):
            return i
    for i, o in enumerate(opts):
        if o and (w in o or (len(o) > 2 and o in w)):
            return i
    scores = [SequenceMatcher(None, w, o).ratio() for o in opts]
    i = max(range(len(opts)), key=lambda k: scores[k])
    return i if scores[i] > 0.6 else None


def apply_url(job: dict) -> str:
    url = job.get("apply_url") or job.get("url") or ""
    src = job.get("source", "")
    if src == "greenhouse":
        token, jid = job.get("ext_id", "").split(":", 1) if ":" in job.get("ext_id", "") else ("", "")
        if token and jid:
            return f"https://job-boards.greenhouse.io/embed/job_app?for={token}&token={jid}"
    if src == "lever" and not url.rstrip("/").endswith("/apply"):
        return url.rstrip("/") + "/apply"
    if src == "ashby" and "/application" not in url:
        return url.rstrip("/") + "/application"
    return url


_worker: Worker | None = None


def worker() -> Worker:
    global _worker
    if _worker is None:
        _worker = Worker()
    return _worker
