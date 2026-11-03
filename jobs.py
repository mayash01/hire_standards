"""Job board: open roles in Israel, pulled from companies' public career-site feeds.

The companies live in job-sources.json; add one with its ATS ("greenhouse", "lever",
"ashby" or "smartrecruiters") and the slug from its careers page URL.

Also here: jobs you save yourself from LinkedIn (via the "Save to Applied" bookmark),
and looking up a job link to fill in an application.
"""
import hashlib
import html
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

SOURCES_FILE = Path(__file__).resolve().parent / "job-sources.json"
# Companies the board tries to find by itself (see discover); the ones posting Israel roles join the board.
CANDIDATES_FILE = Path(__file__).resolve().parent / "company-candidates.json"
RECHECK_DAYS = 30  # a candidate that wasn't found is looked for again after this long
USER_AGENT = "Mozilla/5.0 (personal job-application tracker)"
MAX_AGE_DAYS = 30  # older postings aren't kept on the board

ISRAEL = re.compile(
    r"israel|tel[\s-]?aviv|herzl?iya|haifa|jerusalem|petah|petach|ramat[\s-]gan|ra'?anana|netanya|rehovot|"
    r"yokneam|yoqneam|kfar[\s-]saba|hod[\s-]hasharon|be'?er[\s-]?sheva|beersheba|caesarea|airport city|or yehuda|"
    r"rosh ha'?ayin|modi'?in|holon|bnei brak|givatayim|\blod\b|ness? ziona|\bTLV\b",
    re.I,
)

# Fields come from the job title. The department adds R&D (an engineer in R&D is both), and fills in
# the other fields only when the title alone doesn't place the job. Jobs matching nothing are left out.
FIELDS = ["R&D", "Data", "Product", "Business", "Sales", "Engineering"]
TITLE_RULES = {
    "R&D": r"\bR&D\b|research|algorithm",
    "Data": r"\bdata\b|analyst|analytics|\bBI\b|machine learning|\bML\b|\bAI\b|scientist|algorithm",
    "Product": r"\bproduct (manager|owner|lead|director|designer|analyst|operations|marketing|management)|head of product|VP,? product|chief product|\bUX\b|\bUI\b|\bPM\b",
    "Business": r"business|operations|financ|accountant|controller|FP&A|marketing|partnership|strategy|customer success|growth|revenue|procurement|payroll",
    "Sales": r"sales|account executive|business development rep|\b[SB]DR\b|pre-?sales|solutions? (engineer|consultant|architect)|account manager|channel|partner manager",
    "Engineering": r"engineer|developer|devops|\bSRE\b|\bQA\b|architect|programmer|firmware|hardware|back[\s-]?end|front[\s-]?end|full[\s-]?stack|tech(nical)? lead|\bsoftware\b|test automation|automation (engineer|developer|team)|software testing",
}
DEPT_RULES = {
    "R&D": r"R&D|research|engineering|development|software|algorithm|technology|\bCTO\b",
    "Data": r"\bdata\b|analytics|\bBI\b|machine learning|\bAI\b",
    "Product": r"\bproduct\b",
    "Business": r"business|operations|finance|marketing|partnership|strategy|customer success|G&A",
    "Sales": r"sales|pre-?sales|revenue",
}
NOT_BUSINESS = re.compile(r"\bHR\b|recruit|talent|people partner|human resources", re.I)


def classify(title, department):
    by_title = {f for f in FIELDS if re.search(TITLE_RULES[f], title, re.I)}
    by_dept = {f for f, rule in DEPT_RULES.items() if department and re.search(rule, department, re.I)}
    chosen = by_title | ({"R&D"} & by_dept) if by_title else by_dept
    fields = [f for f in FIELDS if f in chosen]
    if "Business" in fields and NOT_BUSINESS.search(title):
        fields.remove("Business")
    return fields


# ---------- years of experience ----------

YEARS_EN = re.compile(r"(\d{1,2})\s*(?:\+|plus)?\s*(?:(?:-|–|to)\s*\d{1,2}\s*)?\+?\s*(?:years?|yrs?)\b", re.I)
YEARS_HE = re.compile(r"(\d{1,2})\s*\+?\s*שנ(?:ות|ים)")
EXPERIENCE_CONTEXT = re.compile(r"experience|background|track record|hands[\s-]on|working|proven|ניסיון", re.I)
NICE_TO_HAVE = re.compile(r"advantage|nice[\s-]to[\s-]have|preferred|bonus|a plus|desirable|יתרון", re.I)
YEARS_AS_WORK = re.compile(r"\s+(of|in|as|with|working|building|leading|managing|developing)\b", re.I)  # "3+ years in sales"
SENIOR_TITLE = re.compile(r"\b(director|VP|vice president|head of|principal|chief|staff)\b", re.I)


def required_years(text):
    """The most years of experience the job *requires* (ignoring nice-to-haves), or None if it doesn't say."""
    best = None
    for part in re.split(r"\n|•|(?<=[.;])\s", text or ""):
        main = re.sub(r"\([^)]*\)", "", part)  # "(X is a plus)" asides don't make the whole line optional
        if NICE_TO_HAVE.search(main):
            continue
        for m in [*YEARS_EN.finditer(part), *YEARS_HE.finditer(part)]:
            n = int(m.group(1))
            about_work = EXPERIENCE_CONTEXT.search(part) or YEARS_AS_WORK.match(part, m.end())
            if 0 < n <= 20 and about_work:
                best = max(best or 0, n)
    return best


# ---------- fetching ----------

def get_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=25) as res:
        return json.load(res)


def iso_ms(value):
    if not value:
        return None
    try:
        return int(datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp() * 1000)
    except ValueError:
        return None


def job(src, job_id, title, location, url, department, posted):
    title = (title or "").strip()
    return {
        "id": f"{src['ats']}_{src['slug']}_{job_id}",
        "title": title,
        "company": src["company"],
        "location": location,
        "url": url,
        "department": department or "",
        "postedAt": posted,
        "fields": classify(title, department or ""),
    }


class _Text(HTMLParser):
    BLOCK = {"p", "div", "br", "h1", "h2", "h3", "h4", "h5", "ul", "ol", "tr", "section"}

    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_starttag(self, tag, attrs):
        if tag == "li":
            self.parts.append("\n• ")
        elif tag in self.BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        self.parts.append(data)


def html_to_text(markup):
    p = _Text()
    p.feed(markup or "")
    text = "".join(p.parts).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n\s*(\n\s*)+", "\n\n", text)
    return "\n".join(line.strip() for line in text.strip().splitlines())


def lever_text(j):
    parts = [j.get("descriptionPlain", "")]
    for lst in j.get("lists", []):
        parts.append(f"{lst.get('text', '')}\n{html_to_text(lst.get('content', ''))}")
    parts.append(j.get("additionalPlain", ""))
    return "\n\n".join(p.strip() for p in parts if p and p.strip())


def ashby_text(j):
    return j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml", ""))


def details(company_desc="", job_desc="", **extra):
    # Some feeds publish placeholders like "..." instead of a description; treat those as empty.
    real = lambda text: text if len(re.sub(r"[\W_]+", "", text or "")) >= 20 else ""
    return {"companyDesc": real(company_desc)[:1500], "jobDesc": real(job_desc)[:6000], **extra}


def fetch_greenhouse(src):
    data = get_json(f"https://boards-api.greenhouse.io/v1/boards/{src['slug']}/departments")
    seen, out = set(), []
    for dept in data.get("departments", []):
        for j in dept.get("jobs", []):
            loc = (j.get("location") or {}).get("name", "")
            if j["id"] in seen or not ISRAEL.search(loc):
                continue
            seen.add(j["id"])
            dept_name = "" if dept.get("name") == "No Department" else dept.get("name", "")
            out.append(job(src, j["id"], j.get("title"), loc, j.get("absolute_url"), dept_name,
                           iso_ms(j.get("first_published") or j.get("updated_at"))))
    return out


def fetch_lever(src):
    out = []
    for j in get_json(f"https://api.lever.co/v0/postings/{src['slug']}?mode=json"):
        cats = j.get("categories") or {}
        locs = [cats.get("location") or ""] + (cats.get("allLocations") or [])
        il = next((l for l in locs if ISRAEL.search(l)), None)
        if not il:
            continue
        dept = " / ".join(x for x in (cats.get("department"), cats.get("team")) if x)
        item = job(src, j["id"], j.get("text"), il, j.get("hostedUrl"), dept, j.get("createdAt"))
        item["_details"] = details(job_desc=lever_text(j))  # the list already has the description
        out.append(item)
    return out


def fetch_ashby(src):
    out = []
    for j in get_json(f"https://api.ashbyhq.com/posting-api/job-board/{src['slug']}").get("jobs", []):
        if j.get("isListed") is False:
            continue
        locs = [j.get("location") or ""] + [s.get("location", "") for s in j.get("secondaryLocations") or []]
        il = next((l for l in locs if ISRAEL.search(l)), None)
        if not il:
            continue
        dept = " / ".join(x for x in (j.get("department"), j.get("team")) if x)
        item = job(src, j["id"], j.get("title"), il, j.get("jobUrl"), dept, iso_ms(j.get("publishedAt")))
        item["_details"] = details(job_desc=ashby_text(j))
        out.append(item)
    return out


def fetch_smartrecruiters(src):
    out, offset = [], 0
    while True:
        data = get_json(f"https://api.smartrecruiters.com/v1/companies/{src['slug']}/postings?country=il&limit=100&offset={offset}")
        for j in data.get("content", []):
            loc = j.get("location") or {}
            where = ", ".join(x for x in (loc.get("city"), "Israel") if x)
            dept = (j.get("department") or {}).get("label") or (j.get("function") or {}).get("label", "")
            out.append(job(src, j["id"], j.get("name"), where, f"https://jobs.smartrecruiters.com/{src['slug']}/{j['id']}",
                           dept, iso_ms(j.get("releasedDate"))))
        offset += 100
        if offset >= data.get("totalFound", 0) or offset >= 500:
            return out


FETCHERS = {"greenhouse": fetch_greenhouse, "lever": fetch_lever, "ashby": fetch_ashby, "smartrecruiters": fetch_smartrecruiters}
ATS_NAMES = {"greenhouse": "Greenhouse", "lever": "Lever", "ashby": "Ashby", "smartrecruiters": "SmartRecruiters"}


# ---------- LinkedIn ----------
# LinkedIn's public job search (what anyone sees signed out). Kept small and slow on purpose: a few searches per
# refresh with pauses, and if LinkedIn says "too many requests" it stops and the board keeps its earlier LinkedIn
# jobs. Descriptions are read only when someone opens a job.

LINKEDIN = {"company": "LinkedIn", "ats": "linkedin", "slug": "search"}
LINKEDIN_SEARCHES = ["software engineer", "data analyst", "data scientist", "product manager", "business analyst",
                     "sales", "customer success", "devops", "QA engineer", "marketing", "operations", "algorithm"]
LINKEDIN_PAGES = 3  # 10 jobs a page
LINKEDIN_PAUSE = 1.5  # seconds between requests


def fetch_linkedin(src):
    out, seen = [], set()
    for words in LINKEDIN_SEARCHES:
        for page in range(LINKEDIN_PAGES):
            url = ("https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search?"
                   + urllib.parse.urlencode({"keywords": words, "location": "Israel", "f_TPR": f"r{MAX_AGE_DAYS * 86400}",
                                             "start": page * 10}))
            time.sleep(LINKEDIN_PAUSE)
            try:
                cards = fetch_html(url).split("<li")[1:]
            except urllib.error.HTTPError as e:
                raise ValueError(f"LinkedIn isn't answering right now ({e.code}); its jobs from the last refresh stay")
            for card in cards:
                jid = re.search(r"urn:li:jobPosting:(\d+)", card)
                where = _by_class(card, "job-search-card__location", "span")
                if not jid or jid.group(1) in seen or not ISRAEL.search(where):
                    continue
                seen.add(jid.group(1))
                date = re.search(r'datetime="(\d{4}-\d{2}-\d{2})"', card)
                item = job(src, jid.group(1), _by_class(card, "base-search-card__title", "h3"), where,
                           f"https://www.linkedin.com/jobs/view/{jid.group(1)}/", "", iso_ms(date.group(1)) if date else None)
                item.update(company=_by_class(card, "base-search-card__subtitle", "h4"), origin="LinkedIn",
                            _details=None)  # read when opened, not now
                out.append(item)
            if len(cards) < 10:
                break  # last page of this search
    return out


def same_job_key(j):
    company = re.sub(r"\b(ltd|inc|llc|technologies|israel)\b|\.(com|io|ai)\b|[^a-z0-9]", "", (j.get("company") or "").lower())
    return company, re.sub(r"[^a-z0-9]", "", (j.get("title") or "").lower())


def job_key(j):
    return "|".join(same_job_key(j))


# ---------- finding more companies ----------

def slug_variants(name):
    """Guesses for a company's id on the job sites: "Check Point" -> checkpoint, check-point."""
    base = re.sub(r"\.(com|io|ai|co)\b", "", name.lower().replace("&", "and"))
    words = re.findall(r"[a-z0-9]+", base)
    return list(dict.fromkeys(v for v in ("".join(words), "-".join(words)) if v))


def probe(name):
    """(ats, slug, number of Israel roles) for the job site where this company posts the most Israel roles, or None."""
    best = None
    for ats, fetch in FETCHERS.items():
        for slug in slug_variants(name):
            try:
                found = fetch({"company": name, "ats": ats, "slug": slug})
            except Exception:
                continue  # no such company on this site
            if found and (best is None or len(found) > best[2]):
                best = (ats, slug, len(found))
    return best


def add_company(conn, ats, slug, company, origin, url=None):
    """Puts a company on the board (if it isn't already). origin: discovered, link or manual.
    url: the careers page, for companies that list jobs on their own website (ats "site")."""
    # A company you removed from the board comes back only when you add it again yourself.
    if any(s["ats"] == ats and s["slug"].lower() == slug.lower() for s in json.loads(SOURCES_FILE.read_text())):
        return origin == "manual" and bool(conn.execute(
            "DELETE FROM companies WHERE ats = ? AND slug = ? AND origin = 'removed'", (ats, slug)).rowcount)
    return bool(conn.execute(
        """INSERT INTO companies (ats, slug, company, origin, added_at, url) VALUES (?, ?, ?, ?, ?, ?)
           ON CONFLICT (ats, slug) DO UPDATE SET origin = excluded.origin, added_at = excluded.added_at,
           company = excluded.company, url = excluded.url
           WHERE companies.origin = 'removed' AND excluded.origin = 'manual'""",
        (ats, slug, company[:200], origin, int(time.time() * 1000), url)).rowcount)


def remove_company(conn, ats, slug):
    """Takes a company off the board, with its jobs. It's remembered as removed, so it isn't found again."""
    conn.execute("""INSERT INTO companies (ats, slug, company, origin, added_at) VALUES (?, ?, '', 'removed', ?)
                    ON CONFLICT (ats, slug) DO UPDATE SET origin = 'removed'""", (ats, slug, int(time.time() * 1000)))
    conn.execute("DELETE FROM jobs WHERE source = ?", (f"{ats}_{slug}",))
    conn.execute("DELETE FROM hearts WHERE job_id NOT IN (SELECT id FROM jobs)")


BOARD_PAGES = {"greenhouse": "https://job-boards.greenhouse.io/{}", "lever": "https://jobs.lever.co/{}",
               "ashby": "https://jobs.ashbyhq.com/{}", "smartrecruiters": "https://jobs.smartrecruiters.com/{}"}


# ---------- companies' own careers pages ----------
# For companies that list jobs on their own website instead of a job site. Job pages usually describe the job
# in schema.org's JobPosting format (what Google Jobs reads); when they don't, the page's heading and text are used.

JOB_PATH = re.compile(r"/(jobs?|careers?|positions?|openings?|vacanc(y|ies)|roles?)/[^/?#]+", re.I)
MAX_SITE_JOBS = 40


def short_id(text):
    return hashlib.sha1(text.encode()).hexdigest()[:12]


def json_ld_postings(page):
    """The JobPosting objects in a page's JSON-LD, wherever they sit (alone, in a list, in an @graph)."""
    found = []

    def walk(node):
        if isinstance(node, list):
            for x in node:
                walk(x)
        elif isinstance(node, dict):
            kind = node.get("@type")
            if kind == "JobPosting" or (isinstance(kind, list) and "JobPosting" in kind):
                found.append(node)
            for key in ("@graph", "mainEntity", "itemListElement", "item"):
                walk(node.get(key))

    for block in re.findall(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', page, re.S | re.I):
        try:
            walk(json.loads(html.unescape(block.strip())))
        except ValueError:
            continue
    return found


def posting_location(p):
    places = p.get("jobLocation") or []
    parts = []
    for place in places if isinstance(places, list) else [places]:
        address = place.get("address") if isinstance(place, dict) else None
        if isinstance(address, dict):
            for key in ("addressLocality", "addressRegion", "addressCountry"):
                value = address.get(key)
                value = value.get("name") if isinstance(value, dict) else value
                if value:
                    parts.append("Israel" if str(value).upper() in ("IL", "ISR") else str(value))
        elif isinstance(address, str):
            parts.append(address)
    if p.get("jobLocationType") == "TELECOMMUTE":
        parts.append("Remote")
    pieces = [x.strip() for part in parts for x in part.split(",") if x.strip()]
    return ", ".join(dict.fromkeys(pieces))  # "Tel Aviv, Israel" + "IL" -> "Tel Aviv, Israel", not "…, Israel, Israel"


def page_text(page):
    main = re.search(r"<(main|article)\b.*?</\1>", page, re.S | re.I)
    body = main.group(0) if main else page
    body = re.sub(r"<(script|style|nav|header|footer|form)\b.*?</\1>", " ", body, flags=re.S | re.I)
    return html_to_text(body)


def read_site(url):
    """Every job a company's own careers page links to: dicts with title, location, url, postedAt, description."""
    page = fetch_html(url)
    base = urllib.parse.urlparse(url)
    links = []
    for href in re.findall(r'href="([^"#]+)"', page):
        link = urllib.parse.urljoin(url, html.unescape(href))
        parsed = urllib.parse.urlparse(link)
        if parsed.netloc == base.netloc and parsed.path.rstrip("/") != base.path.rstrip("/") and JOB_PATH.search(parsed.path):
            links.append(link.split("?")[0])
    links = list(dict.fromkeys(links))[:MAX_SITE_JOBS]
    jobs, titles = [], set()
    for link in links:
        try:
            job_page = fetch_html(link)
        except Exception:
            continue
        p = (json_ld_postings(job_page) or [{}])[0]
        title = html.unescape(p.get("title") or "")
        if not title:
            h1 = re.search(r"<h1[^>]*>(.*?)</h1>", job_page, re.S)
            title = " ".join(html.unescape(re.sub(r"<[^>]+>", " ", h1.group(1))).split()) if h1 else ""
        if not title:
            continue
        text = page_text(job_page)
        description = html_to_text(html.unescape(p.get("description") or ""))
        if len(description) < 200:  # often just a one-line summary; the page itself has the details
            description = text
        where = posting_location(p) or ("Israel" if ISRAEL.search(text[:3000]) else "")
        titles.add(title.lower())
        jobs.append({"title": title, "location": where, "url": link, "postedAt": iso_ms(p.get("datePosted")),
                     "description": description})
    # Postings the careers page describes but doesn't link to.
    for p in json_ld_postings(page):
        title = html.unescape(p.get("title") or "")
        if title and title.lower() not in titles:
            jobs.append({"title": title, "location": posting_location(p), "url": url, "postedAt": iso_ms(p.get("datePosted")),
                         "description": html_to_text(html.unescape(p.get("description") or ""))})
    return jobs


def site_company(url, page=None):
    page = page if page is not None else fetch_html(url)
    org = next((p.get("hiringOrganization") for p in json_ld_postings(page) if isinstance(p.get("hiringOrganization"), dict)), None)
    name = (org or {}).get("name") or re.search(r'property="og:site_name"\s+content="([^"]+)"', page)
    if hasattr(name, "group"):
        name = html.unescape(name.group(1))
    host = urllib.parse.urlparse(url).netloc.removeprefix("www.")
    return name or host.split(".")[0].title()


def fetch_site(src):
    out = []
    for j in read_site(src["url"]):
        if not ISRAEL.search(j["location"]):
            continue
        item = job(src, short_id(j["url"] + j["title"]), j["title"], j["location"], j["url"], "", j["postedAt"])
        item["_details"] = details(job_desc=j["description"])
        out.append(item)
    return out


# ---------- Workday ----------
# Big companies (Edwards, Intel, Nvidia, Medtronic…) list their jobs on Workday, at
# <tenant>.wd<N>.myworkdayjobs.com/<site>. Those pages read the jobs from a public JSON API under /wday/cxs/,
# which is what's used here. A Workday company's "url" in the companies table is that API's address.

WORKDAY_LINK = re.compile(r"([\w-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([\w-]+)")
WORKDAY_PAGE = 20  # the most Workday returns per request
WORKDAY_MAX = 200
POSTED_ON = re.compile(r"(\d+)(\+?) days? ago|(today)|(yesterday)", re.I)


def find_workday(text):
    """The Workday API address for the first Workday job-site link in a link or page, or None."""
    for tenant, wd, site in WORKDAY_LINK.findall(text):
        if site.lower() not in ("wday", "job", "jobs"):
            return f"https://{tenant}.{wd}.myworkdayjobs.com/wday/cxs/{tenant}/{site}"
    return None


def workday_page_url(api, path=""):
    """The public page for a Workday API address (the company's job list, or one job with its path)."""
    base, rest = api.split("/wday/cxs/")
    return f"{base}/{rest.split('/')[1]}{path}"


def workday_posted(text):
    """ "Posted 9 Days Ago" -> ms; "30+ Days Ago" counts as 31 days."""
    m = POSTED_ON.search(text or "")
    if not m:
        return None
    days = 0 if m.group(3) else 1 if m.group(4) else int(m.group(1)) + (1 if m.group(2) else 0)
    return int(time.time() * 1000) - days * 86400000


def fetch_workday(src):
    api, out, offset, total = src["url"], [], 0, None
    while True:
        body = json.dumps({"appliedFacets": {}, "limit": WORKDAY_PAGE, "offset": offset, "searchText": "Israel"}).encode()
        req = urllib.request.Request(api + "/jobs", data=body, method="POST", headers={
            "User-Agent": USER_AGENT, "Accept": "application/json", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=25) as res:
            data = json.load(res)
        total = total if total is not None else data.get("total", 0)  # only the first page says
        postings = data.get("jobPostings") or []
        for j in postings:
            path = j.get("externalPath") or ""
            # The search also matches jobs that only mention Israel; the path starts with the job's main location.
            where = j.get("locationsText") or ""
            main = path.split("/")[2].replace("-", " ") if path.count("/") >= 3 else ""
            if not (ISRAEL.search(where) or ISRAEL.search(main)):
                continue
            item = job(src, short_id(path), j.get("title"), where if ISRAEL.search(where) else main,
                       workday_page_url(api, path), "", workday_posted(j.get("postedOn")))
            item["api"] = api + path  # where fetch_details reads the description
            out.append(item)
        offset += WORKDAY_PAGE
        if not postings or offset >= min(total, WORKDAY_MAX):
            return out


def workday_details(api_url):
    j = get_json(api_url)
    info = j.get("jobPostingInfo") or {}
    company = re.sub(r"\s*\([^)]*\)$", "", (j.get("hiringOrganization") or {}).get("name") or "")
    return details(job_desc=html_to_text(info.get("jobDescription", "")), title=info.get("title", ""), company=company,
                   postedAt=iso_ms(info.get("startDate")))  # the list only says "30+ days ago"


FEEDS = {**FETCHERS, "linkedin": fetch_linkedin, "site": fetch_site, "workday": fetch_workday}  # everything a refresh reads


# Links to a company's whole job list on a job site, including the "embed" scripts companies put on their own
# careers pages. The embed pattern comes first, or "embed" would be taken for the company's id.
BOARD_LINKS = [
    (re.compile(r"greenhouse\.io/embed/job_board(?:/js)?\?for=([\w-]+)"), "greenhouse"),
    (re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/([\w-]+)"), "greenhouse"),
    (re.compile(r"jobs\.lever\.co/([\w-]+)"), "lever"),
    (re.compile(r"jobs\.ashbyhq\.com/([\w.%-]+)"), "ashby"),
    (re.compile(r"(?:jobs|careers)\.smartrecruiters\.com/([\w-]+)"), "smartrecruiters"),
]
NOT_SLUGS = {"embed", "jobs", "v1", "api", "js", "static"}


def find_board(text):
    for pattern, ats in BOARD_LINKS:
        for m in pattern.finditer(text):
            slug = urllib.parse.unquote(m.group(1))
            if slug.lower() not in NOT_SLUGS:
                return ats, slug
    return None


def board_name(ats, slug):
    if ats == "greenhouse":
        try:
            return get_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}").get("name") or ""
        except Exception:
            pass
    return re.sub(r"[-_]+", " ", slug).title()


def add_company_from_link(conn, url):
    """For "Add company": a link to the company's careers page or its page on a job site."""
    found, workday = find_board(url), find_workday(url)
    if not found and not workday:
        try:
            page = fetch_html(url)
        except Exception as e:
            raise ValueError(f"Couldn't open that page ({e}). Try the link to the company's jobs page.")
        found, workday = find_board(page), find_workday(page)
    if workday and not found:
        return add_workday(conn, workday)
    if not found:
        return add_site(conn, url)
    ats, slug = found
    try:
        israel = len(FETCHERS[ats]({"company": slug, "ats": ats, "slug": slug}))
    except Exception:
        raise ValueError(f"{ATS_NAMES[ats]} has no job list called “{slug}”. Check that the link opens the company's "
                         "jobs, or paste the link to one of its job posts.")
    company = board_name(ats, slug)
    added = add_company(conn, ats, slug, company, "manual")
    return {"company": company, "site": ATS_NAMES[ats], "israelJobs": israel, "added": added}


def add_workday(conn, api):
    src = {"company": "", "ats": "workday", "slug": short_id(api), "url": api}
    try:
        listed = fetch_workday(src)
    except Exception as e:
        raise ValueError(f"Couldn't read the company's jobs on Workday ({e}).")
    company = ""
    if listed:
        try:
            company = workday_details(listed[0]["api"])["company"]
        except Exception:
            pass
    company = company or api.split("/wday/cxs/")[1].split("/")[0].title()
    added = add_company(conn, "workday", src["slug"], company, "manual", url=api)
    return {"company": company, "site": "Workday", "israelJobs": len(listed), "added": added}


def add_site(conn, url):
    """A company that lists jobs on its own careers page."""
    try:
        listed = read_site(url)
    except Exception as e:
        raise ValueError(f"Couldn't open that page ({e}).")
    if not listed:
        raise ValueError("Couldn't find any jobs on that page. If the company's jobs are on another site (like "
                         "Greenhouse or Comeet), paste that link, or the link to one of its job posts.")
    if not any(j["location"] for j in listed):
        raise ValueError("That page doesn't list its jobs in a way the app can read (they load inside the browser). "
                         "Paste the link to one of the company's job posts instead: it usually shows which job site "
                         "the company uses.")
    company = site_company(url)
    israel = sum(1 for j in listed if ISRAEL.search(j["location"]))
    added = add_company(conn, "site", short_id(url), company, "manual", url=url)
    return {"company": company, "site": "their own website", "israelJobs": israel, "added": added}


def fetch_details(job_id, data=None):
    """Description (and title/company when the feed has them) for a feed job id made by job().
    data: the job as stored, for feeds whose ids alone aren't enough (Workday)."""
    ats, slug, jid = job_id.split("_", 2)
    if ats == "workday":
        return workday_details(data["api"]) if data and data.get("api") else details()
    if ats == "linkedin":
        j = read_linkedin_job(jid)
        return details(job_desc=j["description"], title=j["title"], company=j["company"])
    if ats == "greenhouse":
        j = get_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs/{jid}")
        return details(job_desc=html_to_text(html.unescape(j.get("content", ""))), title=j.get("title", ""), company=j.get("company_name", ""))
    if ats == "lever":
        j = get_json(f"https://api.lever.co/v0/postings/{slug}/{jid}")
        return details(job_desc=lever_text(j), title=j.get("text", ""))
    if ats == "ashby":
        board = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}")
        j = next((x for x in board.get("jobs", []) if x.get("id") == jid), {})
        return details(job_desc=ashby_text(j), title=j.get("title", ""))
    if ats == "smartrecruiters":
        j = get_json(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings/{jid}")
        sections = j.get("jobAd", {}).get("sections", {})
        text = lambda k: html_to_text((sections.get(k) or {}).get("text", ""))
        return details(text("companyDescription"), f"{text('jobDescription')}\n\n{text('qualifications')}".strip(),
                       title=j.get("name", ""), company=(j.get("company") or {}).get("name", ""))
    return details()


# ---------- the board: refresh in the background ----------

# Board jobs are shared by everyone; a job you saved yourself is only yours. Takes the user id as its parameter.
VISIBLE = "(source != 'saved' OR user_id = ?)"


class JobBoard:
    def __init__(self, connect):
        self.connect = connect
        self.lock = threading.Lock()
        self.status = {"running": False, "phase": "", "done": 0, "total": 0, "errors": []}

    def load_sources(self, conn=None):
        """The companies in job-sources.json, plus the ones found or added since (the companies table)."""
        own = conn or self.connect()
        try:
            rows = [dict(r) for r in own.execute("SELECT company, ats, slug, url, origin FROM companies ORDER BY added_at")]
        finally:
            if not conn:
                own.close()
        removed = {(r["ats"], r["slug"]) for r in rows if r["origin"] == "removed"}
        builtin = [s for s in json.loads(SOURCES_FILE.read_text()) if (s["ats"], s["slug"]) not in removed]
        return builtin + [r for r in rows if r["origin"] != "removed"]

    def company_list(self, conn):
        """Every company on the board, for the Companies list: where its jobs come from and how many are showing."""
        counts = dict(conn.execute("SELECT source, COUNT(*) FROM jobs WHERE source != 'saved' GROUP BY source").fetchall())
        names = {"site": "Own website", "workday": "Workday", **ATS_NAMES}
        out = []
        for s in self.load_sources(conn):
            ats, slug = s["ats"], s["slug"]
            page = (workday_page_url(s["url"]) if ats == "workday" else s.get("url") if ats == "site"
                    else BOARD_PAGES.get(ats, "").format(slug) or None)
            out.append({"company": s["company"], "ats": ats, "slug": slug, "site": names.get(ats, ats),
                        "origin": s.get("origin") or "starter", "jobs": counts.get(f"{ats}_{slug}", 0), "url": page})
        return sorted(out, key=lambda c: c["company"].lower())

    def discover(self, started):
        """Looks for the candidate companies that are new or weren't found for a while."""
        conn = self.connect()
        checked = {r["name"]: r["checked_at"] for r in conn.execute("SELECT name, checked_at FROM company_checks")}
        conn.close()
        due = [n for n in json.loads(CANDIDATES_FILE.read_text())
               if n not in checked or started - checked[n] > RECHECK_DAYS * 86400000]
        if not due:
            return
        self.set_status(phase="discovering", done=0, total=len(due))
        found = {}

        def check(name):
            try:
                found[name] = probe(name)
            finally:
                self.tick()

        with ThreadPoolExecutor(8) as pool:
            list(pool.map(check, due))
        conn = self.connect()
        with conn:
            for name in due:
                hit = found.get(name)
                conn.execute("""INSERT INTO company_checks (name, checked_at, found) VALUES (?, ?, ?)
                                ON CONFLICT (name) DO UPDATE SET checked_at = excluded.checked_at, found = excluded.found""",
                             (name, started, f"{hit[0]}:{hit[1]}" if hit else ""))
                if hit:
                    add_company(conn, hit[0], hit[1], name, "discovered")
        conn.close()

    def set_status(self, **kw):
        with self.lock:
            self.status.update(kw)

    def tick(self):
        with self.lock:
            self.status["done"] += 1

    def start_refresh(self):
        with self.lock:
            if self.status["running"]:
                return
            self.status = {"running": True, "phase": "starting", "done": 0, "total": 0, "errors": []}
        threading.Thread(target=self._refresh, daemon=True).start()

    def _refresh(self):
        started = int(time.time() * 1000)
        cutoff = started - MAX_AGE_DAYS * 86400000
        results = {}

        def read_feed(src):
            try:
                results[f"{src['ats']}_{src['slug']}"] = FEEDS[src["ats"]](src)
            except Exception as e:
                with self.lock:
                    self.status["errors"].append(f"{src['company']}: {e}")
            finally:
                self.tick()

        try:
            try:
                self.discover(started)
            except Exception as e:
                with self.lock:
                    self.status["errors"].append(f"Looking for more companies failed: {e}")
            sources = self.load_sources()
            self.set_status(phase="companies", done=0, total=len(sources))
            with ThreadPoolExecutor(6) as pool:
                list(pool.map(read_feed, [LINKEDIN] + sources))  # LinkedIn first: it's the slowest
            # A role a company posts on its own job site and on LinkedIn shows once, from the company's site.
            if "linkedin_search" in results:
                on_sites = {same_job_key(j) for source, found in results.items() if source != "linkedin_search" for j in found}
                results["linkedin_search"] = [j for j in results["linkedin_search"] if same_job_key(j) not in on_sites]

            # Keep recent jobs in our fields, and read the description of any we haven't seen before. A company someone
            # added by hand shows all its open roles, however long ago they were posted.
            added_by_hand = {f"{s['ats']}_{s['slug']}" for s in sources if s.get("origin") == "manual"}
            for source, jobs in results.items():
                results[source] = [j for j in jobs if j["fields"] and
                                   (source in added_by_hand or (j["postedAt"] or started) >= cutoff)]
            conn = self.connect()
            cached = {r["id"]: json.loads(r["details"]) for r in conn.execute("SELECT id, details FROM jobs WHERE details IS NOT NULL")}
            conn.close()
            todo = [j for jobs in results.values() for j in jobs if j["id"] not in cached and "_details" not in j]
            self.set_status(phase="descriptions", done=0, total=len(todo))

            def describe(j):
                try:
                    j["_details"] = fetch_details(j["id"], j)
                except Exception:
                    pass  # try again on the next refresh
                finally:
                    self.tick()

            with ThreadPoolExecutor(8) as pool:
                list(pool.map(describe, todo))

            conn = self.connect()
            with conn:
                for source, jobs in results.items():
                    for j in jobs:
                        d = j.pop("_details", None) or cached.get(j["id"])
                        if d and d.get("postedAt"):
                            j["postedAt"] = d["postedAt"]
                        j["years"] = required_years(d["jobDesc"]) if d else None
                        j["senior"] = bool(SENIOR_TITLE.search(j["title"]))
                        conn.execute(
                            """INSERT INTO jobs (id, source, data, details, first_seen, last_seen) VALUES (?, ?, ?, ?, ?, ?)
                               ON CONFLICT(id) DO UPDATE SET data = excluded.data, last_seen = excluded.last_seen,
                               details = COALESCE(excluded.details, jobs.details)""",
                            (j["id"], source, json.dumps(j), json.dumps(d) if d else None, started, started),
                        )
                    # Roles that closed (or got too old) since the last refresh of a feed we just read.
                    conn.execute("DELETE FROM jobs WHERE source = ? AND last_seen < ?", (source, started))
                current = [f"{s['ats']}_{s['slug']}" for s in sources] + ["saved", "linkedin_search"]
                conn.execute(f"DELETE FROM jobs WHERE source NOT IN ({','.join('?' * len(current))})", current)
                conn.execute("DELETE FROM hearts WHERE job_id NOT IN (SELECT id FROM jobs)")  # jobs that closed
                # Hidden jobs are remembered even while they're off the board (a LinkedIn search can drop a job
                # and find it again), but not forever.
                conn.execute("DELETE FROM hidden_jobs WHERE hidden_at < ?", (started - 180 * 86400000,))
                conn.execute("INSERT INTO meta (key, value) VALUES ('jobs_first_refresh', ?) ON CONFLICT DO NOTHING", (str(started),))
                conn.execute("INSERT INTO meta (key, value) VALUES ('jobs_refreshed', ?) ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                             (str(int(time.time() * 1000)),))
            conn.close()
        except Exception as e:
            with self.lock:
                self.status["errors"].append(f"Saving jobs failed: {e}")
        finally:
            self.set_status(running=False, phase="")

    def snapshot(self, conn, uid):
        meta = dict(conn.execute("SELECT key, value FROM meta WHERE key LIKE 'jobs_%'").fetchall())
        first = int(meta.get("jobs_first_refresh", 0))
        now = time.time() * 1000
        jobs = []
        hearts = {r[0]: r[1] for r in conn.execute("SELECT job_id, added_at FROM hearts WHERE user_id = ?", (uid,))}
        hidden_rows = conn.execute("SELECT job_id, job_key, hidden_at FROM hidden_jobs WHERE user_id = ?", (uid,)).fetchall()
        hidden_ids = {r["job_id"]: r["hidden_at"] for r in hidden_rows}
        hidden_keys = {r["job_key"]: r["hidden_at"] for r in hidden_rows if r["job_key"]}
        for row in conn.execute(f"SELECT id, data, source, first_seen FROM jobs WHERE {VISIBLE}", (uid,)):
            j = json.loads(row["data"])
            j["firstSeen"] = row["first_seen"]
            j["heartedAt"] = hearts.get(row["id"])
            # Hidden as not relevant: this job, or the same role from another source (LinkedIn vs the company's site).
            j["hiddenAt"] = hidden_ids.get(row["id"]) or hidden_keys.get(job_key(j))
            j["isNew"] = row["source"] != "saved" and row["first_seen"] > first and now - row["first_seen"] < 3 * 86400000
            jobs.append(j)
        return {
            "jobs": jobs,
            "refreshedAt": int(meta["jobs_refreshed"]) if "jobs_refreshed" in meta else None,
            "companies": len(self.load_sources(conn)),
            "status": self.current_status(),
        }

    def current_status(self):
        with self.lock:
            return dict(self.status, errors=list(self.status["errors"]))

    def job_details(self, conn, uid, job_id):
        row = conn.execute(f"SELECT details, data FROM jobs WHERE id = ? AND {VISIBLE}", (job_id, uid)).fetchone()
        if row is None:
            return None
        if row["details"]:
            d = json.loads(row["details"])
        else:
            d = fetch_details(job_id, json.loads(row["data"]))
            conn.execute("UPDATE jobs SET details = ? WHERE id = ?", (json.dumps(d), job_id))
        return {**d, "jobDesc": role_only(d.get("jobDesc", ""))}

    def hide(self, conn, uid, job_id):
        """Hides a job from this person's board for good (until they bring it back)."""
        row = conn.execute(f"SELECT data FROM jobs WHERE id = ? AND {VISIBLE}", (job_id, uid)).fetchone()
        if not row:
            return False
        conn.execute("""INSERT INTO hidden_jobs (user_id, job_id, job_key, hidden_at) VALUES (?, ?, ?, ?)
                        ON CONFLICT DO NOTHING""", (uid, job_id, job_key(json.loads(row["data"])), int(time.time() * 1000)))
        return True

    def save_job(self, conn, uid, body):
        """A job or hiring post you saved yourself (e.g. from LinkedIn)."""
        title = (body.get("title") or "").strip()[:200]
        description = (body.get("description") or "").strip()
        now = int(time.time() * 1000)
        posted = body.get("postedAt")
        j = {
            "id": f"saved_user_{uuid.uuid4().hex}",
            "title": title,
            "company": (body.get("company") or "").strip()[:200],
            "location": (body.get("location") or "").strip()[:200],
            "url": (body.get("url") or "").strip(),
            "department": "",
            "postedAt": posted if isinstance(posted, int) and 0 < posted <= now else now,
            "fields": classify(title, ""),
            "origin": (body.get("origin") or "Saved").strip()[:40],
            "saved": True,
            "years": required_years(description),
            "senior": bool(SENIOR_TITLE.search(title)),
        }
        conn.execute(
            "INSERT INTO jobs (id, source, data, details, first_seen, last_seen, user_id) VALUES (?, 'saved', ?, ?, ?, ?, ?)",
            (j["id"], json.dumps(j), json.dumps(details(body.get("companyDesc") or "", description)), now, now, uid),
        )
        return j


# ---------- looking up a job link (fills in an application) ----------

JOB_SITES = ("greenhouse.io", "lever.co", "ashbyhq.com", "smartrecruiters.com", "comeet.com", "comeet.co", "linkedin.com",
             "indeed.com", "glassdoor.com", "myworkdayjobs.com", "workday.com", "bamboohr.com", "breezy.hr",
             "workable.com", "recruitee.com", "jobvite.com", "icims.com", "alljobs.co.il", "drushim.co.il")
ATS_LINKS = [
    (re.compile(r"(?:boards|job-boards)\.greenhouse\.io/([\w-]+)/jobs/(\d+)"), "greenhouse"),
    (re.compile(r"jobs\.lever\.co/([\w-]+)/([0-9a-f-]{36})"), "lever"),
    (re.compile(r"jobs\.ashbyhq\.com/([\w.%-]+)/([0-9a-f-]{36})"), "ashby"),
    (re.compile(r"jobs\.smartrecruiters\.com/([\w-]+)/(\d+)"), "smartrecruiters"),
]


class _Meta(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta, self.title, self._in_title = {}, "", False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            if key and a.get("content") and key not in self.meta:
                self.meta[key] = html.unescape(a["content"]).strip()
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def page_meta(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Macintosh) AppleWebKit/537.36 Chrome/130 Safari/537.36",
                                               "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=10) as res:
        if "html" not in (res.headers.get("Content-Type") or ""):
            return {}, ""
        raw = res.read(1_500_000).decode(res.headers.get_content_charset() or "utf-8", errors="replace")
    p = _Meta()
    p.feed(raw)
    return p.meta, " ".join(p.title.split())


def company_homepage(host):
    """careers.acme.co.il -> https://acme.co.il"""
    labels = host.lower().removeprefix("www.").split(".")
    keep = 3 if len(labels) >= 3 and labels[-2] in ("co", "com", "org", "ac", "net", "gov") else 2
    return "https://" + ".".join(labels[-keep:])


def about_section(text, company):
    """The 'About us' part of a job description, if it has one."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]
    heading = re.compile(rf"^(about\b.*|who we are|the company|company description|our story|{re.escape(company or '~')})\s*:?$", re.I)
    for i, p in enumerate(paras[:15]):
        lines = p.splitlines()
        if len(lines[0]) < 50 and heading.match(lines[0].strip()):
            body = " ".join(lines[1:]).strip() or (paras[i + 1] if i + 1 < len(paras) else "")
            if len(body) > 60:
                return trim_sentences(body)
    about_the_job = re.compile(r"looking for|seeking|hiring|join (our|the)|this role|you will|you'll|we're searching", re.I)
    for p in paras[:3]:
        if company and company.lower() in p.lower() and re.search(r"\b(is|are)\b", p) and len(p) > 80 and not about_the_job.search(p):
            return trim_sentences(p)
    return ""


def guess_homepage(company):
    """For jobs hosted on a job site: try the likely company domains, and only accept a page that names the company."""
    name = re.sub(r"[^a-z0-9]", "", (company or "").lower())
    if len(name) < 3:
        return {}
    for tld in ("com", "co.il", "io", "ai"):
        try:
            meta, title = page_meta(f"https://{name}.{tld}")
        except Exception:
            continue
        if name in re.sub(r"[^a-z0-9]", "", (meta.get("og:site_name", "") + title).lower()):
            return meta
    return {}


def trim_sentences(text, limit=700):
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    return cut[: cut.rfind(". ") + 1] or cut + "…"


def lookup_link(conn, uid, url):
    """Company name, title, company description and requirements for a job link, as far as they can be found."""
    out = {"company": "", "title": "", "companyDesc": "", "jobDesc": ""}
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()

    # 1. A job that's already on the board (including ones saved from LinkedIn).
    gh_jid = urllib.parse.parse_qs(parsed.query).get("gh_jid", [None])[0]
    for row in conn.execute(f"SELECT id, data, details FROM jobs WHERE {VISIBLE}", (uid,)):
        d = json.loads(row["data"])
        if d.get("url") == url or (gh_jid and row["id"].startswith("greenhouse_") and row["id"].endswith(f"_{gh_jid}")):
            det = json.loads(row["details"]) if row["details"] else {}
            out.update(company=d["company"], title=d["title"], jobDesc=det.get("jobDesc", ""), companyDesc=det.get("companyDesc", ""))
            break

    # 2. A link to a job-feed site we can read.
    if not out["jobDesc"]:
        for pattern, ats in ATS_LINKS:
            m = pattern.search(url)
            if m:
                slug = urllib.parse.unquote(m.group(1))
                try:
                    det = fetch_details(f"{ats}_{slug}_{m.group(2)}")
                    out.update({k: v for k, v in det.items() if v and not out.get(k)})
                    # Someone's interested in this company, so its other roles join the board too.
                    add_company(conn, ats, slug, out["company"] or board_name(ats, slug), "link")
                except Exception:
                    pass
                break

    # 2a. A Workday job link.
    if not out["jobDesc"] and (api := find_workday(url)) and "/job/" in parsed.path:
        try:
            det = workday_details(api + parsed.path[parsed.path.index("/job/"):])
            out.update({k: v for k, v in det.items() if v and not out.get(k)})
            if det["company"]:
                add_company(conn, "workday", short_id(api), det["company"], "link", url=api)
        except Exception:
            pass

    # 2b. A LinkedIn job page (public pages can be read without signing in).
    if not out["jobDesc"] and host.endswith("linkedin.com") and (m := LINKEDIN_JOB_ID.search(url)):
        try:
            j = read_linkedin_job(m.group(1))
            out.update({k: v for k, v in (("company", j["company"]), ("title", j["title"]), ("jobDesc", j["description"])) if v and not out[k]})
        except Exception:
            pass

    # 3. The page itself, and the company's own homepage.
    on_job_site = any(host == s or host.endswith("." + s) for s in JOB_SITES)
    meta = {}
    if "linkedin.com" not in host:
        try:
            # Page titles on career sites are often just "Careers | Acme", so only the company name is taken from here.
            meta, _ = page_meta(url)
            out["company"] = out["company"] or meta.get("og:site_name", "")
        except Exception:
            pass

    if not out["companyDesc"]:
        out["companyDesc"] = about_section(out["jobDesc"], out["company"])
    if not out["companyDesc"] and host and not on_job_site:
        try:
            home, _ = page_meta(company_homepage(host))
            out["companyDesc"] = home.get("og:description") or home.get("description", "")
        except Exception:
            pass
    if not out["companyDesc"] and not on_job_site:
        out["companyDesc"] = meta.get("og:description") or meta.get("description", "")
    if not out["companyDesc"] and on_job_site:
        home = guess_homepage(out["company"])
        out["companyDesc"] = home.get("og:description") or home.get("description", "")
    out["companyDesc"] = trim_sentences(out["companyDesc"])
    out["jobDesc"] = role_only(out["jobDesc"])
    return out


# ---------- adding a job from a link (LinkedIn, company sites, anything) ----------

LINKEDIN_JOB_ID = re.compile(r"(?:currentJobId=|/jobs/view/(?:[^/?#]*?-)?)(\d{8,})")
AGO = re.compile(r"(\d+)\s+(minute|hour|day|week|month)s?\s+ago", re.I)
AGO_MS = {"minute": 60e3, "hour": 3600e3, "day": 86400e3, "week": 7 * 86400e3, "month": 30 * 86400e3}
HIRING_TITLE = re.compile(r"(?:hiring(?: an?)?:?|looking for|seeking|searching for)\s+(?:an?\s+|our\s+(?:next|new)\s+)?"
                          r"([A-Z][\w/&+.\- ]{2,48}?)(?=[.,!:\n(]|\s+(?:to|who|with|in|at|for)\s|$)", re.I)


def fetch_html(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 "
                                                             "(KHTML, like Gecko) Chrome/130 Safari/537.36", "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=12) as res:
        return res.read(2_000_000).decode(res.headers.get_content_charset() or "utf-8", errors="replace")


def _by_class(page, cls, tags="h1|h2|h3|a|span|div"):
    m = re.search(rf'class="[^"]*\b{cls}\b[^"]*"[^>]*>(.*?)</({tags})>', page, re.S)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", m.group(1))).split()) if m else ""


def read_linkedin_job(job_id):
    url = f"https://www.linkedin.com/jobs/view/{job_id}/"
    page = fetch_html(url)
    desc = re.search(r'class="[^"]*show-more-less-html__markup[^"]*"[^>]*>(.*?)</div>', page, re.S)
    ago = AGO.search(_by_class(page, "posted-time-ago__text"))
    out = {
        "url": url,
        "title": _by_class(page, "top-card-layout__title"),
        "company": _by_class(page, "topcard__org-name-link") or _by_class(page, "topcard__flavor"),
        "location": _by_class(page, "topcard__flavor--bullet"),
        "description": html_to_text(desc.group(1)) if desc else "",
        "postedAt": int(time.time() * 1000 - int(ago.group(1)) * AGO_MS[ago.group(2).lower()]) if ago else None,
        "origin": "LinkedIn job",
    }
    if not out["title"]:  # LinkedIn sometimes answers with a sign-in page instead
        raise ValueError("LinkedIn didn't show this job without signing in")
    return out


def read_job_link(conn, uid, url):
    """Everything we can fill in for the 'Add from link' dialog. `readable` is False when the page couldn't be read."""
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if host.endswith("linkedin.com"):
        m = LINKEDIN_JOB_ID.search(url)
        if m:
            try:
                job = read_linkedin_job(m.group(1))
                home = guess_homepage(job["company"])
                return {**job, "description": role_only(job["description"]), "companyDesc": trim_sentences(home.get("og:description") or home.get("description", "")), "readable": True}
            except Exception as e:
                return {"url": url, "origin": "LinkedIn job", "readable": False, "message": f"{e}. Paste the job text below instead."}
        # A post: public posts show their text in the page's description.
        try:
            meta, _ = page_meta(url)
        except Exception:
            meta = {}
        text = meta.get("og:description") or meta.get("description", "")
        title = HIRING_TITLE.search(text)
        author = re.sub(r"\s+on LinkedIn.*$", "", meta.get("og:title", ""), flags=re.S).strip()
        return {
            "url": url, "origin": "LinkedIn post", "title": title.group(1).strip() if title else "",
            "description": f"Posted by {author}\n\n{text}".strip() if author and text else text,
            "readable": bool(text),
            "message": "" if text else "LinkedIn didn't show this post without signing in. Paste the post text below instead.",
        }
    info = lookup_link(conn, uid, url)
    title = info["title"]
    if not title:
        try:
            meta, page_title = page_meta(url)
            title = meta.get("og:title") or page_title
        except Exception:
            pass
    return {
        "url": url, "origin": host.removeprefix("www."), "title": title, "company": info["company"],
        "description": info["jobDesc"], "companyDesc": info["companyDesc"], "readable": bool(title or info["jobDesc"]),
        "message": "" if info["jobDesc"] else "Couldn't find the job description on that page. Paste it below if you want it saved.",
    }


# ---------- keeping only the role & requirements from a job description ----------

ROLE_HEADING = re.compile(
    r"^(about the (role|job|position|team|opportunity)|the (role|position|opportunity|team)|role (summary|overview|description)|"
    r"position (summary|overview)|job description|(so, )?what'?s the role all about|what you('ll| will) (do|be doing|need|bring)|"
    r"what you (do|have|bring|need)|how (you'll|you will|will you) make an impact|(key |main )?responsibilities|"
    r"your (role|mission|responsibilities|day[- ]to[- ]day)|in this role|day[- ]to[- ]day|requirements|"
    r"(minimum |basic |preferred |required )?qualifications|who (you are|we seek|we're looking for)|what we('re| are) looking for|"
    r"about you|you (have|are|bring|will)|have you got what it takes|to thrive in this role|must[- ]haves?|nice[- ]to[- ]haves?|"
    r"advantages?|bonus( points)?|it'?s a plus|experience( (&|and) skills)?|skills( (&|and) experience)?|(our )?tech stack|why this role)\b",
    re.I,
)
OTHER_HEADING = re.compile(
    r"^(about (us|[^:]{1,40})$|who we are|who [\w .&-]{1,30} is$|our (story|mission|values|culture|privacy)|the company|"
    r"company (description|overview)|why (join|work)|why .{0,40}\?$|why you'?ll love|joining .* is|what'?s in it for you|what we offer|"
    r"we offer|(our |the )?benefits|perks|enjoy |compensation|salary|pay (range|transparency)|equal (employment )?opportunity|eeo|"
    r"diversity|life at|in the news|ready to|how to apply|data privacy|.*privacy (policy|notice)|.*ways of working|"
    r"additional information|our commitment|working at|location)",
    re.I,
)
EEO_TEXT = re.compile(r"equal opportunity|\beeo\b|without regard to|all qualified applicants|reasonable accommodation|"
                      r"privacy (policy|notice)|personal data|we are committed to (building|creating) a diverse", re.I)
ROLE_WORDS = re.compile(r"\b(you|your|looking for|seeking|join|this role|we'?re hiring|position|candidate)\b", re.I)
NOISE_LINE = re.compile(r"^(#\S+|hybrid|remote|on-?site|full[- ]time|part[- ]time)$", re.I)


def role_only(text):
    """Drops the 'about us', benefits, values and legal parts of a job description, keeping the role and requirements."""
    if not text:
        return ""
    text = text.replace("’", "'")
    out, mode, saw_role = [], None, False  # mode: None before any known heading, then "keep" or "drop"
    for line in text.splitlines():
        s = line.strip().strip(":").strip()
        if NOISE_LINE.match(s):
            continue
        heading = 0 < len(s) < 70 and not s.endswith(".") and not s.startswith("•")
        if heading and ROLE_HEADING.match(s):
            mode, saw_role = "keep", True
        elif heading and OTHER_HEADING.match(s):
            mode = "drop"
            continue
        if mode != "drop":
            out.append((mode, line))

    paras, current = [], []
    for mode, line in out + [(None, "")]:
        if line.strip():
            current.append((mode, line))
        elif current:
            paras.append(current)
            current = []
    kept = []
    for p in paras:
        body = "\n".join(l for _, l in p)
        if EEO_TEXT.search(body):
            continue
        # Before the first role heading, keep only paragraphs about the job, not about the company.
        if saw_role and p[0][0] is None and not ROLE_WORDS.search(body):
            continue
        kept.append(body)
    result = "\n\n".join(kept).strip()
    if len(result) < 200 and len(text) > 400:  # didn't recognise the layout; just drop the legal text
        result = "\n\n".join(p for p in re.split(r"\n\s*\n", text) if not EEO_TEXT.search(p)).strip()
    return result
