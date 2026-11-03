# Hire Standards

A personal app for keeping track of every job you've applied to: the company, the role and its requirements, how you applied, where you found it, the date, and which CV you sent. It also has a LaTeX resume editor (like Overleaf) for tailoring your resume to each job.

## Run it

Double-click **`start.command`** (or run `python3 server.py`), then open <http://localhost:8000>.
Keep the Terminal window open while you use the app.

## Accounts

The first time you open the app, click **Create an account**. Everyone who uses the app signs in with their own email and password. Applications, CVs, resumes, saved jobs and hearts are private to each account. The job board itself is shared.

The **first account created** takes over any data that was saved before accounts existed. Passwords are stored scrambled (scrypt), never as plain text. After 5 wrong passwords, that email is locked out for 15 minutes. You stay signed in for 30 days on each device; **Sign out** is at the top right.

## Admin

The first account is the admin and sees an **Admin** button at the top of the app (or go to <http://localhost:8000/admin>). It lists every account (when they joined, when they were last active, and how many applications, resumes, CVs, saved jobs and hearts they have) and a feed of what everyone has done, such as signing up, adding an application or compiling a resume. Click a person to see only their activity. Wrong-password attempts show in red.

Only the kind of action is recorded, never what people wrote or uploaded. Other accounts can't open the admin page.

## Online (Render + Neon, free)

The `Dockerfile` builds the online version, with LaTeX included. Online, there's no Mac or Wi-Fi lock: accounts are the only way in. People need the **invite code** to sign up. Cookies are https-only, and resumes can't read files outside their own folder. lualatex is switched off online (use pdflatex or xelatex). If someone forgets their password, the admin page has **Reset password**.

Render's free web service has no lasting disk, so online all data, uploaded CVs and resume PDFs included, is kept in a free **Neon** Postgres database (`DATABASE_URL`, see `store.py`). Restarts, updates and the free plan's sleeping don't touch it. On the Mac the app keeps using `data/` as before.

`render.yaml` sets up Render (**New → Blueprint**, then pick this repo). It asks for:
- **`DATABASE_URL`**: the Neon connection string (keep it secret: it contains the database password)
- **`INVITE_CODE`**: the code friends need to sign up

**Forgot password:** the sign-in page has a **Forgot password?** link that emails a one-time link, valid for 1 hour, through **Brevo** (free, 300 emails a day). It needs two more Render variables: **`BREVO_API_KEY`** and **`MAIL_FROM`** (a sender address verified in Brevo). Without them, the link tells people to ask the admin, who can use **Reset password** on the Admin page. Each address gets at most 3 reset emails an hour. Reset emails can land in spam.

The free service sleeps after 15 minutes without visitors; the next visit takes about a minute to wake it.

Sign up first, right after the first deploy: the first account becomes the admin. Every push to `main` on GitHub redeploys automatically. The online app has its own data, separate from the `data/` folder on the Mac.

## On your phone

Click **Phone** at the top of the app (on the Mac) and scan the QR code with your phone. Your phone has to be on the **same Wi-Fi** as the Mac, and the Mac has to be awake with the app running. To keep it like an app, add it to your home screen (Safari: Share → Add to Home Screen).

The link contains a private key. Any other device on the network is turned away. If macOS asks whether Python may accept incoming connections, click **Allow**. If the Mac's network address changes (e.g. a different Wi-Fi), open **Phone** again and rescan.

Requirements: Python 3.10+ and a TeX installation (MacTeX) for compiling resumes. Nothing else to install.

## Where your data lives

Everything is in the **`data/`** folder next to this file:

- `data/tracker.db`: your applications and the LaTeX source of your resumes
- `data/cvs/`: the CV files you've sent
- `data/resume-pdfs/`: the latest compiled PDF of each resume

Any browser on this Mac, and your phone, see the same data. Clearing browser data doesn't touch it. To back it up or move it to another computer, copy the `data/` folder.

## Applications

Each application has **Comments** for anything you want to remember (who you talked to, next steps, how it went). They show under the job title in the list, and you can type them straight into the box at the top of an application; they save when you click away. Search looks through them too.

When an application is **Rejected**, choose whether it was **before** or **after an interview** (below the status, or in Edit). Moving an application from Interviewing to Rejected marks it as after an interview by itself.

## Tailoring a resume

1. In **Resumes**, create your main resume from the starter template, or paste in your LaTeX from Overleaf.
2. Open an application and click **Tailor a resume for this job**. This makes a copy linked to that job.
3. Edit on the left, with the job's requirements beside you. Press **⌘S** (or **Compile**) to update the PDF preview.
4. Click **Use as CV for …** to save that PDF as the CV you sent. It's a snapshot, so later edits won't change what you sent.

### ATS check

In the editor, open **ATS check**. Paste the job's requirements (they fill in from the linked application) and click **Check my resume**. You get a score out of 100 for how likely the resume is to pass an ATS's first filter, the keywords you're missing, and a ranked list of fixes. After you've run it once, it re-checks automatically every time you compile.

Suggestions also appear inside the resume, as cards under the lines they're about. Where there's a concrete change (adding missing skills to your Skills line, a job-title headline under your name, renaming a section, removing icons, the ATS text fix), the card shows the before and after with an **Apply** button. Applying recompiles and re-checks, and ⌘Z undoes it. Advice-only cards (add a number to this bullet, missing years) have **Got it** instead. **Show next** in the panel jumps between them.

The score is an estimate. Every ATS works differently, but most first filters screen on the same things: required keywords (45 points), nice-to-haves (10), the job title (10), years of experience (10), a degree if asked (5) and a layout the ATS can read (20).

Use the **XeLaTeX** or **LuaLaTeX** engine for templates that need system fonts or Hebrew.

## Job board

Roles in Israel in R&D, Data, Product, Business, Sales and Engineering, **posted in the last 30 days**, pulled from the public job feeds behind companies' career sites (Greenhouse, Lever, Ashby, SmartRecruiters, Workday) and from LinkedIn's public job search. It refreshes automatically when the list is more than 6 hours old, or whenever you click **Refresh**.

Where the companies come from:
- `job-sources.json`: the starting list.
- **Found automatically.** `company-candidates.json` lists a few hundred more Israeli tech companies. On a refresh, the board checks whether each one posts Israel roles on one of those job sites, and adds the ones that do. A company that isn't found is checked again after 30 days. The first refresh with new candidates takes about 3 minutes. Many big Israeli companies use their own careers sites or Comeet, which can't be found this way; LinkedIn covers those.
- **Learned from links.** When anyone adds a job from a Greenhouse, Lever, Ashby, SmartRecruiters or Workday link, that company joins the board.
- **Companies.** The **Companies** button on the job board lists every company the board reads, with its job site, how it got there and how many of its roles are showing. Click the roles count to see all of that company's roles (any date, any experience). The admin also sees **Remove**, which takes a company and its jobs off the board (for everyone, since the board is shared) until someone adds it again.
- **Add company** (in the Companies window). Paste a company's careers page or one of its job posts. The app finds its job list and adds the company. A company that lists jobs on its own website (not a job site) works too: the app follows the job links on its careers page and reads each job page, using the standard job information pages publish for Google Jobs when it's there. Companies added by hand show all their open roles, not only the last 30 days. Big companies often use **Workday** (`<company>.wd5.myworkdayjobs.com`): their careers pages usually load the jobs in the browser, so paste the link to one of their job posts instead, which names the Workday site. Comeet isn't supported yet: its job lists load after the page opens, without the company's id in the page.

**LinkedIn** jobs come from 12 searches of LinkedIn's public job search, signed out, with pauses between requests. Their descriptions are read only when you open one, so their years of experience are unknown until then. A role that's also on the company's own job site shows once, from the company. If LinkedIn refuses (too many requests, which happens more from servers), the board keeps the LinkedIn jobs from the last refresh. This uses LinkedIn's site in a way its terms don't allow, so it may stop working at any time.

Job descriptions keep only the role and its requirements. The "about us", benefits, values and legal parts are left out.

Each job's description is read to find the years of experience it asks for. By default the board shows jobs asking for **up to 5 years** (change it in the filter). Jobs that don't state years are shown, unless the title is clearly senior (Director, VP, Head of, Principal, Staff).

- **Apply on company site** opens the job on the company's own careers page.
- **Tailor my resume** makes a copy of your main resume for that job, with the job's requirements already in the ATS check, so you can tailor it before applying. The card then shows **Open tailored resume**. When you add the job to your applications, the tailored resume is linked to it and chosen as the CV.
- **Not relevant** hides a job from your board, and it stays hidden when the board refreshes, including when the same role shows up again from another source (LinkedIn or the company's site). It only hides it for you. To bring one back, choose **Hidden as not relevant** in the source menu and click **Show on my board again**. Hidden jobs are forgotten after 180 days.
- **♡ (heart)** saves a job for later. **Saved for later** shows just those jobs, whatever their date or experience filter. A hearted job leaves the list once you add it to your applications.
- **Add to my applications** opens a new application already filled in with the company, title, link and job description. Once a job is in your applications, it leaves the board.
- **Add from link**: paste any job link (a LinkedIn job, a LinkedIn hiring post, a company careers page) into the box at the top of the board. The app reads the page and fills in the title, company, location, description and posting date, and the company description. You check the details, then save it to the board, or save it and add it to your applications in one step. If a page can't be read (LinkedIn sometimes asks to sign in, especially for posts), paste the job text into the description.
- **LinkedIn jobs / LinkedIn hiring posts / Indeed** buttons open matching searches, so you can find jobs to add.

## Job links fill in the company

When you paste a job posting link into an application, the app looks it up and fills in the company description, plus the company name, title and requirements if those are still empty. It reads job-site feeds directly, the "About us" part of job descriptions, and the company's own homepage. LinkedIn job links work too.

To add a company, put it in `job-sources.json` with its ATS and the slug from its careers URL. For example, `boards.greenhouse.io/riskified` becomes `{"company": "Riskified", "ats": "greenhouse", "slug": "riskified"}`.

## Versions

Version 1 (before the job board) is kept as a backup in `~/Desktop/habit-tracker-v1-backup`, with a copy of the data from that moment. It runs on port 8001 (double-click its `start.command`), so it can run alongside this version.

## Files

- `server.py`: local server; stores data and compiles LaTeX (Python standard library only)
- `index.html`, `styles.css`: page structure and look (light and dark mode)
- `app.js`: applications, routing, shared helpers
- `resumes.js`: resume list and LaTeX editor
- `jobs.js`, `jobs.py`: the job board (page and fetching)
- `job-sources.json`: the companies the job board starts with; `company-candidates.json`: companies it tries to find
- `icon.png`: the home-screen icon
- `api.js`: talks to the server; also moves data from the earlier browser-only version
- `db.js`: reads that earlier browser data (used only for that one-time move)
