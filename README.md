# 🚀 JobPilot — your personal job-search copilot

JobPilot runs **on your own laptop**. It reads your resume, suggests the 30 US job titles you fit best,
builds a clean master resume, finds matching jobs every day, writes a **tailored resume + cover letter for
each job**, fills in the application forms for you, reads your Gmail for replies, and shows the whole
search on one dashboard.

Nothing is hosted online. Your resume, applications and passwords never leave your computer.

---

## 1. Install (one time, about 5 minutes)

**Windows**
1. Install Python from <https://www.python.org/downloads/>. On the first installer screen, **tick “Add python.exe to PATH”**.
2. Unzip the JobPilot folder somewhere permanent, e.g. `Documents\JobPilot`.
3. Double-click **`Start JobPilot (Windows).bat`**. The first start installs everything, including the free local AI
   (Ollama), in 2–5 minutes and opens JobPilot in your browser. If Windows asks whether to allow the Ollama installer, click **Yes**.

**Mac**
1. Install Python from <https://www.python.org/downloads/>.
2. Unzip the JobPilot folder into `Documents`.
3. Right-click **`Start JobPilot (Mac).command`** → **Open** (only the first time, to get past the security prompt).
   The first start installs everything, including the free local AI (Ollama, into Applications).

After that, double-click the same file whenever you want to use JobPilot. **Keep the black window open** while
you use it; close it to stop JobPilot. The app lives at <http://127.0.0.1:8765>.

## 2. First run: a 6-step setup

1. **Upload your resume** (PDF or Word).
2. **About you**: contact details, work authorization, sponsorship, salary, start date, locations. These answers fill application forms for you.
3. **AI helper**: **free local AI with Ollama**, installed for you by the start file. It runs on the laptop, costs
   nothing, and nothing leaves the computer.
   - On first start JobPilot downloads the AI model in the background (one time, 2.6 GB): **Qwen3 4B** on most
     laptops (8–16 GB RAM), **Qwen3 8B** only on laptops with 24 GB RAM or more. Settings → AI shows the progress and
     lets you switch models. Don't pick an 8B model on a 16 GB laptop: Windows runs out of memory and it gets very slow.
   - Until the model is ready, JobPilot uses its built-in rules and switches to AI automatically when it is.
   - A tailored resume and cover letter take about 10 minutes on a typical laptop CPU, so let Autopilot work in the
     background (it applies to 10–15 jobs a day this way). Every AI resume is fact-checked against your master resume:
     anything the AI copied from the job post instead of your real experience is put back to your own words.
   - While Autopilot is on, JobPilot keeps the laptop from going to sleep on its own. Plug it in, leave JobPilot open,
     and keep the lid open. Closing the lid still puts it to sleep, and Autopilot carries on when you open it.
   - Prefer speed? Use a Claude API key instead (Haiku 5.5 is about $1–3 a month), or choose No AI.
4. **Master resume**: your CV becomes a clean, ATS-friendly master resume. Edit it any time.
5. **Target roles**: 30 suggestions (core, adjacent, stretch). Tick 5–10.
6. **Gmail + Autopilot** (both optional).

## 3. Your daily routine (15–30 minutes)

1. Open the **Dashboard**. It shows today's goal, what was applied, what couldn't be applied, what needs you, interviews and follow-ups.
2. **Find jobs** → review the top matches → **Tailor & queue** (or turn on Autopilot to do this automatically).
3. Click **⚡ Apply to queue**. JobPilot opens each application in its own browser window, fills every field it can,
   attaches the tailored resume and cover letter, and waits. You check it and click **Submit**; JobPilot detects the
   confirmation and logs it as applied.
   *Auto-submit* (Settings → Autopilot) submits by itself when every required field is filled and there's no CAPTCHA.

   **🤖 The AI apply agent** (on by default) works through the form page by page, clicking Next/Continue. The profile
   answers the standard questions (name, work authorization, sponsorship, EEO). The AI answers the rest: custom
   screening questions, dropdowns, "years of experience with X" and "why this company". It only uses facts from the
   resume and profile. When it doesn't know a fact, it leaves the field blank and asks you. Every AI answer is listed
   on the application's timeline.

   **🔑 Career-site accounts** (on by default, needs Gmail connected). Workday, iCIMS, Taleo and similar sites make
   you create an account per company. JobPilot does this for you:
   - It signs up with your email and a strong, unique password for each site (never your Gmail password).
   - It keeps the password in this computer's secure store (Windows Credential Manager / macOS Keychain).
   - It accepts that site's candidate terms for you.
   - It reads the verification code or link from Gmail.
   - Next time it signs in by itself.
   - Settings → Career-site accounts lists every account; **Show password** lets you sign in yourself.
   - If a sign-up page shows a CAPTCHA, or you already had an account there, the application waits for you.
   Greenhouse, Lever and Ashby (most of the preloaded companies) don't need accounts at all.

   **LinkedIn Easy Apply assist** (off by default, Settings → Autopilot). Save a LinkedIn job with the *Save to
   JobPilot* button and queue it. JobPilot opens Easy Apply in its browser window, fills every step, and **stops
   at the final review so you click "Submit application" yourself**. The first time, sign in to LinkedIn in that
   window. JobPilot never types your password, and it remembers the sign-in. There is a daily limit (10 by default,
   25 maximum).
   ⚠️ LinkedIn's User Agreement does not allow automated tools, and LinkedIn can restrict accounts it thinks are
   automated. Keep the limit low, stay at the computer while it runs, and use it at your own risk.
4. Replies (confirmations, assessments, interview invites, rejections, offers) are read from Gmail and move each
   application along automatically.

## 4. Where the jobs come from

- **Company career sites** (most reliable): Greenhouse, Lever, Ashby, SmartRecruiters and Workday boards. About 40 well-known
  employers are preloaded. Add any company under **Companies & sources** by pasting its careers link.
- **Job boards**: Remotive and Jobicy (remote jobs), plus optional free keys for **Adzuna** (millions of US listings) and **USAJOBS** (federal).
- **LinkedIn & Indeed**: their terms forbid automated scraping and they block bots, which can get your account restricted.
  So JobPilot doesn't scrape them. Instead, drag the **“Save to JobPilot”** button (Settings) to your bookmarks bar and click it
  on any LinkedIn/Indeed job you're viewing. The job is captured, scored and tailored instantly.

## 5. Visa sponsorship

JobPilot reads every job description and flags, but never hides:
- **“Says no sponsorship”** (including “citizens or green card holders only”). This is employer policy. For a strong fit,
  hiring managers often make exceptions, so these jobs are included like any other. A referral helps most here.
- **“Citizenship / clearance required”** (security clearance, ITAR, export control). This is usually a legal requirement the employer can't waive.

Application forms are always answered honestly: on OPT/STEM OPT, “authorized to work now” is *Yes* and “will you need
sponsorship” is *Yes*. To rank these jobs lower or hide them instead, change it in Settings → Autopilot.

## 6. Gmail (read-only)

Settings → Gmail. You need a Google **App Password**:
1. Turn on 2-Step Verification at myaccount.google.com → Security.
2. Open myaccount.google.com/apppasswords, create one named “JobPilot”, and paste the 16 letters into JobPilot.

JobPilot only reads job-related emails and never sends or deletes anything. Revoke the password on that page any time.

## 7. Privacy & safety

- Server listens on `127.0.0.1` only, so no other device can reach it.
- Data: the `data` folder next to the app (SQLite database + every resume and cover letter generated).
- API keys and the Gmail password are kept in your operating system's secure credential store (Windows Credential Manager / macOS Keychain).
- JobPilot never solves CAPTCHAs or works around website protections. When a site shows one, the application is left for you.
- **Back up / move to a new laptop:** copy the `data` folder. **Start over:** close JobPilot and delete `data`.

## 8. Troubleshooting

| Problem | Fix |
|---|---|
| “Python is not installed” | Install it from python.org and tick “Add to PATH”, then restart the laptop. |
| A browser window didn't open | Go to <http://127.0.0.1:8765> yourself. |
| “Could not read text from this file” | It's a scanned PDF. Upload the Word version. |
| A company shows “error” in Companies | It moved careers platforms. Remove it and add its new careers link. |
| Workday applications stop at a login page | Workday needs an account per company. Create it once in the JobPilot browser window and it's remembered. |
| “Ollama isn't running” | Open the Ollama app once (Start menu / Applications), then click Check again. |
| AI is slow | ~10 minutes per application is normal on a laptop CPU. If it takes much longer, choose **Qwen3 4B** in Settings → AI and close other heavy apps (many browser tabs, games). |
| Port already in use | Another JobPilot is running. Close the other black window. |

## 9. Recruiter advice built in

The **Recruiter playbook** page has advice for each situation: international Master's graduates on OPT/STEM OPT
(sponsorship filtering, E-Verify, cap-exempt employers), new grads, and experienced people after a layoff
(unemployment filing, COBRA, how to explain a layoff, networking cadence).
