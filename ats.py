"""ATS check: how well a LaTeX resume matches a job on the things an ATS's first filter looks at.

There's no single universal ATS score. This estimates what most systems and recruiters screen on:
the job's keywords (required ones weigh most), the job title, years of experience, a degree if one
is asked for, and whether the resume's layout can be read cleanly by an ATS.

Score out of 100: required keywords 45, nice-to-have keywords 10, job title 10,
years of experience 10, education 5, ATS-readable layout 20.
"""
import re
from datetime import date

import jobs

# Skills and terms an ATS is likely to filter on. "Display": regex (case-insensitive unless listed in CASE_SENSITIVE).
SKILLS = {
    "Python": r"python", "Java": r"\bjava\b(?!\s*script)", "JavaScript": r"javascript|\bjs\b", "TypeScript": r"typescript",
    "C++": r"c\+\+", "C#": r"c#|\.net\b", "Go": r"golang|\bGo\b(?=[,/ ]|$)", "Rust": r"\brust\b", "Scala": r"\bscala\b",
    "Kotlin": r"kotlin", "Swift": r"\bswift\b", "Ruby": r"\bruby\b", "PHP": r"\bphp\b", "R": r"\bR\b(?![&-])",
    "SQL": r"\bsql\b", "NoSQL": r"nosql", "Bash": r"\bbash\b|shell script",
    "React": r"\breact(\.js)?\b(?!ive)", "Angular": r"angular", "Vue": r"\bvue", "Node.js": r"node\.?js|\bnode\b",
    "HTML": r"\bhtml", "CSS": r"\bcss\b", "GraphQL": r"graphql", "REST APIs": r"\brest(ful)?\b", "Microservices": r"micro-?services",
    "AWS": r"\baws\b|amazon web services", "GCP": r"\bgcp\b|google cloud", "Azure": r"\bazure\b", "Kubernetes": r"kubernetes|\bk8s\b",
    "Docker": r"docker", "Terraform": r"terraform", "CI/CD": r"ci\s*/\s*cd", "Jenkins": r"jenkins", "Linux": r"linux", "Git": r"\bgit\b",
    "Spark": r"\bspark\b|pyspark", "Airflow": r"airflow", "dbt": r"\bdbt\b", "Kafka": r"kafka", "Snowflake": r"snowflake",
    "BigQuery": r"bigquery", "Redshift": r"redshift", "Databricks": r"databricks", "ETL": r"\belt\b|\betl\b",
    "Data modeling": r"data model(l)?ing", "Data warehouse": r"data ?warehous", "Tableau": r"tableau", "Power BI": r"power\s?bi",
    "Looker": r"looker", "Excel": r"\bexcel\b", "Pandas": r"pandas", "NumPy": r"numpy", "scikit-learn": r"scikit|sklearn",
    "TensorFlow": r"tensorflow", "PyTorch": r"pytorch", "Machine learning": r"machine learning|\bml\b", "Deep learning": r"deep learning",
    "NLP": r"\bnlp\b|natural language", "LLMs": r"\bllms?\b|large language model|gen(erative)?\s?ai", "Statistics": r"statistic",
    "A/B testing": r"a/?b test", "Data analysis": r"data analy", "Dashboards": r"dashboard|data visuali[sz]",
    "MongoDB": r"mongo", "PostgreSQL": r"postgres", "MySQL": r"mysql", "Redis": r"\bredis\b", "Elasticsearch": r"elastic\s?search",
    "Product management": r"product management", "Roadmap": r"roadmap", "User research": r"user research|customer research|user interviews",
    "Figma": r"figma", "Jira": r"\bjira\b", "Agile": r"\bagile\b", "Scrum": r"\bscrum\b", "KPIs": r"\bkpis?\b", "OKRs": r"\bokrs?\b",
    "Product analytics": r"product analytics", "Mixpanel": r"mixpanel", "Amplitude": r"amplitude", "Go-to-market": r"go[\s-]to[\s-]market|\bgtm\b",
    "B2B": r"\bb2b\b", "B2C": r"\bb2c\b", "SaaS": r"\bsaas\b", "PRDs": r"\bprds?\b|requirements? doc", "Stakeholder management": r"stakeholder",
    "UX": r"\bux\b|user experience", "Prototyping": r"prototyp",
    "Salesforce": r"salesforce", "HubSpot": r"hubspot", "CRM": r"\bcrm\b", "Negotiation": r"negotiat", "Pipeline management": r"pipeline",
    "Forecasting": r"forecast", "Quota": r"\bquota", "Account management": r"account management", "Business development": r"business development|biz\s?dev",
    "Lead generation": r"lead gen|prospecting", "Financial modeling": r"financial model", "Budgeting": r"budget", "FP&A": r"fp&a",
    "GAAP": r"\bgaap\b", "IFRS": r"\bifrs\b", "Presentation skills": r"presentation", "Project management": r"project management",
    "Cross-functional": r"cross[\s-]functional", "Communication skills": r"communication", "Leadership": r"leadership|\bmentor",
    "Problem solving": r"problem[\s-]solving", "Analytical skills": r"analytical",
    "Cybersecurity": r"cyber\s?security|information security|infosec", "SIEM": r"\bsiem\b", "Networking": r"network(ing)? (security|protocols)|tcp/ip",
    "Penetration testing": r"penetration|pen[\s-]?test", "Cloud security": r"cloud security",
    "iOS": r"\bios\b", "Android": r"android", "Test automation": r"test automation|automation (testing|framework)|automated test",
    "Selenium": r"selenium", "Playwright": r"playwright", "Cypress": r"cypress", "QA": r"\bqa\b|quality assurance",
    "Distributed systems": r"distributed systems", "System design": r"system design|software architecture", "Algorithms": r"algorithm",
    "Data structures": r"data structures", "OOP": r"object[\s-]oriented|\boop\b", "APIs": r"\bapis?\b",
    "English": r"english", "Hebrew": r"hebrew",
}
CASE_SENSITIVE = {"Go", "R"}
SKILL_RE = {k: re.compile(v, 0 if k in CASE_SENSITIVE else re.I) for k, v in SKILLS.items()}

NICE_HEADING = re.compile(r"^(nice[\s-]to[\s-]have|advantages?|bonus( points)?|preferred( qualifications)?|it'?s a plus|pluses)\b", re.I)
REQ_HEADING = re.compile(r"^(requirements|qualifications|what you('ll)? (bring|need)|must[\s-]have|who you are|about you|you have|skills)\b", re.I)
DEGREE_ASKED = re.compile(r"\b(b\.?sc|bachelor|m\.?sc|master'?s|ph\.?d|degree|graduate of)\b", re.I)
DEGREE_HAVE = re.compile(r"\b(b\.?sc|b\.?a\b|bachelor|m\.?sc|m\.?a\b|master|ph\.?d|degree|b\.?eng|mba|bs\b|ms\b)", re.I)
TITLE_FILLER = {"senior", "junior", "sr", "jr", "lead", "i", "ii", "iii", "of", "and", "the", "a", "an", "for", "to", "in",
                "with", "maternity", "cover", "leave", "temporary", "intern", "student", "team", "-", "&", "/"}
STANDARD_HEADINGS = {
    "experience": r"experience|employment|work history",
    "education": r"education|academic",
    "skills": r"skills|technologies|tech stack|tools",
}
HEADING_LINE = re.compile(r"^(summary|profile|about( me)?|objective|(work |professional |relevant )?experience|employment( history)?|"
                          r"work history|education|academic.*|(technical )?skills|projects|certifications?|languages|military service|"
                          r"volunteer(ing)?|awards|publications|interests)$", re.I)
MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}
MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?"
RANGE = re.compile(
    rf"(?:{MONTH}\s*|(\d{{1,2}})/)?((?:19|20)\d{{2}})\s*(?:-+|–|—|to|until)\s*(?:(?:{MONTH}\s*|(\d{{1,2}})/)?((?:19|20)\d{{2}})|(present|current|now|today))",
    re.I,
)


# ---------- reading the resume ----------

def latex_to_text(src):
    src = re.sub(r"(?<!\\)%.*", "", src)
    body = src.split(r"\begin{document}", 1)[-1].split(r"\end{document}", 1)[0]
    # Sections become plain heading lines.
    body = re.sub(r"\\(?:sub)*section\*?\{([^}]*)\}", r"\n\1\n", body)
    body = re.sub(r"\\href\{[^}]*\}\{([^}]*)\}", r"\1", body)
    body = re.sub(r"\\url\{([^}]*)\}", r"\1", body)
    body = re.sub(r"\\(?:v|h)(?:space|skip)\*?\{[^}]*\}|\\(?:setlength|addtolength)\{[^}]*\}\{[^}]*\}|\\rule\{[^}]*\}\{[^}]*\}", " ", body)
    body = re.sub(r"\\(?:begin|end)\{[^}]*\}(\[[^\]]*\])?(\{[^}]*\})*", "\n", body)
    body = body.replace("\\\\", "\n").replace("~", " ").replace("---", "—").replace("--", "–")
    body = re.sub(r"\\item\b", "\n• ", body)
    body = re.sub(r"\\([&%$#_{}])", r"\1", body)
    body = re.sub(r"\\[a-zA-Z@]+\*?(\[[^\]]*\])?", " ", body)
    body = re.sub(r"\[\d+(\.\d+)?(pt|em|ex|mm|cm|in)\]", " ", body)
    body = re.sub(r"\}\s*\{", " ", body)  # \role{Title}{Company} -> "Title Company"
    body = body.replace("{", "").replace("}", "")
    return "\n".join(" ".join(line.split()) for line in body.splitlines() if line.strip())


def split_sections(text):
    """{heading (lowercase): text} using standard heading lines; text before the first heading is 'top'."""
    sections, name = {"top": []}, "top"
    for line in text.splitlines():
        if len(line) <= 40 and HEADING_LINE.match(line.strip(" :")):
            name = line.strip(" :").lower()
            sections.setdefault(name, [])
        else:
            sections[name].append(line)
    return {k: "\n".join(v) for k, v in sections.items()}


def resume_years(text):
    """Total years covered by date ranges (overlaps merged), in years with one decimal."""
    today = date.today()
    spans = []
    for m in RANGE.finditer(text):
        m1, n1, y1, m2, n2, y2, ongoing = m.groups()
        start = int(y1) * 12 + (MONTHS.get(m1[:3].lower(), 1) if m1 else int(n1 or 1)) - 1
        end = (today.year * 12 + today.month - 1) if ongoing else int(y2) * 12 + (MONTHS.get(m2[:3].lower(), 12) if m2 else int(n2 or 12)) - 1
        if end >= start:
            spans.append((start, end + 1))
    total, cur_start, cur_end = 0, None, None
    for s, e in sorted(spans):
        if cur_end is None or s > cur_end:
            if cur_end is not None:
                total += cur_end - cur_start
            cur_start, cur_end = s, e
        else:
            cur_end = max(cur_end, e)
    if cur_end is not None:
        total += cur_end - cur_start
    return round(total / 12, 1)


# ---------- reading the requirements ----------

def job_keywords(requirements):
    """(required, nice_to_have, alternatives) skill names found in the job text.
    alternatives: groups of skills from lines like "Looker or Tableau", where having one is enough."""
    required, nice, alternatives = set(), set(), []
    in_nice = False
    for line in (requirements or "").splitlines():
        stripped = line.strip(" •-*:\t")
        if not stripped:
            continue
        if len(stripped) < 60 and NICE_HEADING.match(stripped):
            in_nice = True
            continue
        if len(stripped) < 60 and REQ_HEADING.match(stripped):
            in_nice = False
            continue
        bucket = nice if in_nice or jobs.NICE_TO_HAVE.search(stripped) else required
        found = {name for name, rx in SKILL_RE.items() if rx.search(stripped)}
        bucket |= found
        if len(found) > 1 and re.search(r"\bor\b|/|\beither\b|\bsuch as\b|e\.g\.", stripped, re.I):
            alternatives.append(found)
    return sorted(required), sorted(nice - required), alternatives


# ---------- the check ----------

def analyze(source, engine, requirements, job_title, pdf_bytes=None):
    text = latex_to_text(source)
    sections = split_sections(text)
    tips = []  # (priority, text): 1 = do this first

    # Keywords
    required, nice, alternatives = job_keywords(requirements)
    in_resume = lambda name: bool(SKILL_RE[name].search(text))
    # A skill listed with alternatives ("Looker or Tableau") counts as covered when you have any of them.
    has = lambda name: in_resume(name) or any(name in g and any(in_resume(o) for o in g) for g in alternatives)
    req_hit = [k for k in required if has(k)]
    req_miss = [k for k in required if not has(k)]
    nice_hit = [k for k in nice if has(k)]
    nice_miss = [k for k in nice if not has(k)]
    req_pts = 45 * len(req_hit) / len(required) if required else 45
    nice_pts = 10 * len(nice_hit) / len(nice) if nice else 10
    if req_miss:
        tips.append((1, f"Add these required skills, if you have them: {', '.join(req_miss)}. ATS filters match exact words, "
                        "so use the job's own wording, in your Skills section and in a bullet that shows you using it."))
    if nice_miss:
        tips.append((3, f"Nice-to-haves you could mention if they're true: {', '.join(nice_miss)}."))
    if not required and not nice:
        tips.append((1, "No skills were recognised in the requirements. Paste the full job description, including the requirements list."))

    # Job title
    title_words = [w for w in re.findall(r"[a-z0-9+#]+", (job_title or "").lower()) if w not in TITLE_FILLER]
    if title_words:
        found = [w for w in title_words if re.search(rf"(?<![a-z0-9]){re.escape(w)}", text, re.I)]
        title_pts = 10 * len(found) / len(title_words)
        if len(found) < len(title_words):
            tips.append((2, f"Use the job title \"{job_title.strip()}\" in your headline or summary. Recruiters often search the ATS by title."))
    else:
        title_pts = 10

    # Years of experience
    need = jobs.required_years(requirements)
    exp_text = "\n".join(v for k, v in sections.items() if re.search(STANDARD_HEADINGS["experience"] + "|military", k)) or text
    have = resume_years(exp_text)
    if need is None:
        years_pts = 10
    elif have >= need:
        years_pts = 10
    elif have >= need - 1:
        years_pts = 6
        tips.append((2, f"The job asks for {need}+ years and your resume shows about {have:g}. Make sure every relevant role "
                        "(including internships, army service and freelance work) has start and end dates."))
    else:
        years_pts = 0
        tips.append((1, f"The job asks for {need}+ years of experience; your resume shows about {have:g}. Many ATS filters cut on this. "
                        "Add any missing relevant roles with dates, or treat this as a stretch application."))

    # Education
    if DEGREE_ASKED.search(requirements or "") and not DEGREE_HAVE.search(text):
        edu_pts = 0
        tips.append((1, "The job asks for a degree, and the ATS can't find one. Write it out in full (e.g. \"B.Sc. in Industrial Engineering\") in an Education section."))
    else:
        edu_pts = 5

    # ATS-readable layout
    layout_pts = 0
    headings = {k: any(re.search(rx, h) for h in sections) for k, rx in STANDARD_HEADINGS.items()}
    layout_pts += 5 * sum(headings.values()) / 3
    if not all(headings.values()):
        missing = [k.title() for k, ok in headings.items() if not ok]
        tips.append((2, f"Use standard section headings an ATS recognises: {', '.join(missing)}. Creative headings can make it skip a section."))

    email = re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text)
    phone = re.search(r"\+?\d[\d\s().-]{7,}\d", text)
    layout_pts += 2 * bool(email) + 2 * bool(phone)
    if not (email and phone):
        tips.append((1, "Put your email and phone number as plain text at the top. The ATS uses them to create your candidate profile."))

    columns = re.search(r"\\begin\{(multicols|paracol)\}", source) or len(re.findall(r"\\begin\{minipage\}", source)) >= 2
    graphics = re.search(r"\\includegraphics|\\begin\{tikzpicture\}", source)
    tables = re.search(r"\\begin\{(tabular|tabularx|longtable)\}", source)
    if columns or graphics:
        tips.append((1, "Avoid two-column layouts and images or graphics. Many ATS read columns out of order and can't read images at all."))
    elif tables:
        layout_pts += 3
        tips.append((3, "Tables are used for layout. Most ATS cope with simple one-line tables, but plain text with \\hfill is safest."))
    else:
        layout_pts += 5

    icons = re.search(r"\\fa[A-Z]\w*|\\faIcon|\\usepackage(\[[^\]]*\])?\{fontawesome", source)
    header = re.search(r"\\fancy(head|foot)\[[^\]]*\]\{[^}]+\}", source)
    layout_pts += 0 if (icons or header) else 3
    if icons:
        tips.append((2, "Icons (Font Awesome) next to contact details can come out as junk characters in an ATS. Use words like \"Email:\" instead."))
    if header:
        tips.append((2, "Content in the page header or footer is often skipped by an ATS. Keep your name and contact details in the main text."))

    unicode_ok = engine != "pdflatex" or re.search(r"\\pdfgentounicode\s*=\s*1", source)
    layout_pts += 3 if unicode_ok else 0
    if not unicode_ok:
        tips.append((2, "Add \\input{glyphtounicode} and \\pdfgentounicode=1 to the preamble so ligatures like \"fi\" and bullets "
                        "come out as real text when an ATS reads the PDF."))

    # Extra advice that doesn't change the score
    bullets = [l for l in text.splitlines() if l.startswith("•")]
    if bullets and sum(bool(re.search(r"\d", b)) for b in bullets) / len(bullets) < 0.3:
        tips.append((3, "Few bullets have numbers. Quantified results (\"cut load time by 40%\") help once a person reads it."))
    if pdf_bytes:
        pages = len(re.findall(rb"/Type\s*/Page[^s]", pdf_bytes))
        if pages > 2:
            tips.append((3, f"The resume is {pages} pages. Aim for 1–2."))

    edits = build_edits(source, {
        "req_miss": req_miss,
        "nice_miss": nice_miss,
        "title": job_title.strip() if title_words and title_pts < 10 else "",
        "years": (need, have) if need is not None and have < need else None,
        "degree": edu_pts == 0,
        "headings": [k for k, ok in headings.items() if not ok],
        "contact": not (email and phone),
        "columns": bool(columns or graphics),
        "tables": bool(tables) and not (columns or graphics),
        "icons": bool(icons),
        "header": bool(header),
        "unicode": not unicode_ok,
        "few_numbers": bool(bullets) and sum(bool(re.search(r"\d", b)) for b in bullets) / len(bullets) < 0.3,
    })

    score = round(req_pts + nice_pts + title_pts + years_pts + edu_pts + layout_pts)
    verdict = ("Strong match: likely to pass" if score >= 80 else "Good: a few gaps to close" if score >= 65
               else "Borderline: may be filtered out" if score >= 50 else "Unlikely to pass yet")
    return {
        "score": score,
        "verdict": verdict,
        "breakdown": [
            {"label": "Required keywords", "points": round(req_pts), "max": 45},
            {"label": "Nice-to-have keywords", "points": round(nice_pts), "max": 10},
            {"label": "Job title", "points": round(title_pts), "max": 10},
            {"label": "Years of experience", "points": round(years_pts), "max": 10},
            {"label": "Education", "points": edu_pts, "max": 5},
            {"label": "ATS-readable layout", "points": round(layout_pts), "max": 20},
        ],
        "keywords": {"required": {"matched": req_hit, "missing": req_miss}, "nice": {"matched": nice_hit, "missing": nice_miss}},
        "years": {"required": need, "resume": have},
        "suggestions": [{"priority": p, "text": t} for p, t in sorted(tips, key=lambda x: x[0])],
        "edits": edits,
    }


# ---------- suggestions marked on the resume's own lines ----------

SECTION_CMD = re.compile(r"\\(?:sub)?section\*?\{([^}]*)\}")
ICON_CMD = re.compile(r"(\\faIcon(\[[^\]]*\])?\{[^}]*\}|\\fa[A-Z][A-Za-z]*(\[[^\]]*\])?(\{[^}]*\})?)(\\ |~)?\s*")
# Section names that probably mean a standard section, so they can be renamed to it.
LOOKS_LIKE = {
    "experience": r"work|career|employ|position|professional|history|jobs|roles",
    "education": r"school|stud|degree|academ|universit|learning",
    "skills": r"tool|tech|stack|expertise|competenc|abilit",
}


def latex_escape(text):
    return re.sub(r"([&%$#_])", r"\\\1", text)


def build_edits(source, ctx):
    """Suggestions tied to lines of the LaTeX source. Each has a 1-based `line`, a `kind` and a `message`:
    replace (with `original` and `text`), append (`append` goes at the end of the line, before any \\\\),
    insert_after / insert_before (`text`), or note (advice only)."""
    lines = source.split("\n")
    code = lambda i: re.sub(r"(?<!\\\\)%.*", "", lines[i])
    edits = []

    def find(rx, start=0, end=None):
        return next((i for i in range(start, len(lines) if end is None else end) if re.search(rx, code(i))), None)

    def add(i, kind, message, priority, **kw):
        edits.append({"line": i + 1, "kind": kind, "message": message, "priority": priority, **kw})

    begin = find(r"\\begin\{document\}") or 0
    end = find(r"\\end\{document\}", begin) or len(lines) - 1
    sections = [(i, m.group(1)) for i in range(begin, end) if (m := SECTION_CMD.search(code(i)))]

    def section(rx):
        for k, (i, name) in enumerate(sections):
            if re.search(rx, name, re.I):
                return i, (sections[k + 1][0] if k + 1 < len(sections) else end)
        return None

    name_line = find(r"\\(LARGE|Huge|huge|Large)\b|\\name\{", begin, end)
    top = name_line if name_line is not None else begin

    # Missing keywords: add them to the skills line (the line in the Skills section with the longest list).
    skills = section(STANDARD_HEADINGS["skills"])
    skills_line = None
    if skills:
        rows = [i for i in range(skills[0] + 1, skills[1])
                if re.search(r"[A-Za-z]", code(i)) and not re.match(r"\s*\\(begin|end|vspace|section)\b", lines[i])]
        skills_line = max(rows, key=lambda i: (code(i).count(","), i)) if rows else None
    note = " Only add what you really have, in the job's exact wording."
    if skills_line is not None:
        if ctx["req_miss"]:
            add(skills_line, "append", "Required skills from the job are missing." + note, 1, append=latex_escape(", ".join(ctx["req_miss"])))
        if ctx["nice_miss"]:
            add(skills_line, "append", "Nice-to-haves from the job." + note, 3, append=latex_escape(", ".join(ctx["nice_miss"])))
    elif ctx["req_miss"] or ctx["nice_miss"]:
        kws = ctx["req_miss"] + ctx["nice_miss"]
        add(end, "insert_before", "Add a Skills section with the job's keywords." + note, 1,
            text="\\section*{Skills}\n" + latex_escape(", ".join(kws)))

    # Job title as a headline under the name.
    if ctx["title"]:
        title = re.sub(r"\s*[(\[].*?[)\]]", "", ctx["title"]).strip()
        if name_line is not None:
            add(name_line, "insert_after", f"Add the job title as a headline under your name. Recruiters search the ATS by title.", 2,
                text="{\\large " + latex_escape(title) + "}\\\\[4pt]")
        else:
            add(top, "note", f"Use the job title \"{title}\" near the top, in a headline or your summary.", 2)

    # Text the ATS can read.
    if ctx["unicode"]:
        cls = find(r"\\documentclass")
        if cls is not None:
            add(cls, "insert_after", "Lets the ATS read ligatures (like \"fi\") and bullets in the PDF as real text.", 2,
                text="% Lets ATS software read the PDF's text correctly\n\\input{glyphtounicode}\n\\pdfgentounicode=1")
    if ctx["icons"]:
        for i in [i for i in range(begin, end) if ICON_CMD.search(code(i))][:6]:
            add(i, "replace", "Icons can come out as junk characters in an ATS. Use words instead (e.g. \"Email:\").", 2,
                original=lines[i], text=re.sub(r"  +", " ", ICON_CMD.sub("", lines[i])))
    if ctx["columns"]:
        i = find(r"\\begin\{(multicols|paracol|minipage|tikzpicture)\}|\\includegraphics", begin, end)
        if i is not None:
            add(i, "note", "Columns and images are often read out of order, or not at all, by an ATS. A single column of plain text is safest.", 1)
    elif ctx["tables"]:
        i = find(r"\\begin\{(tabular|tabularx|longtable)\}", begin, end)
        if i is not None:
            add(i, "note", "A table is used for layout here. Simple one-line tables are usually fine, but plain text with \\hfill is safest.", 3)
    if ctx["header"]:
        i = find(r"\\fancy(head|foot)\[")
        if i is not None:
            add(i, "note", "The ATS may skip the page header and footer. Keep your name and contact details in the main text.", 2)
    if ctx["contact"]:
        add(top, "note", "Add your email and phone number here as plain text. The ATS uses them to create your profile.", 1)

    # Standard headings: rename a section that probably means the missing one.
    for missing in ctx["headings"]:
        match = next(((i, name) for i, name in sections
                      if re.search(LOOKS_LIKE[missing] + "|" + STANDARD_HEADINGS[missing], name, re.I)
                      and name.strip().lower() != missing), None)
        if match:
            i, name = match
            add(i, "replace", f"An ATS looks for a section called \"{missing.title()}\". Use the standard name.", 2,
                original=lines[i], text=lines[i].replace("{" + name + "}", "{" + missing.title() + "}", 1))
        else:
            add(sections[0][0] if sections else top, "note", f"There's no \"{missing.title()}\" section. An ATS looks for one by that name.", 2)

    exp = section(STANDARD_HEADINGS["experience"])
    if ctx["years"]:
        need, have = ctx["years"]
        add(exp[0] if exp else top, "note", f"The job asks for {need}+ years; the dates here add up to about {have:g}. "
            "Add relevant roles you've left out (internships, army service, freelance), with dates.", 1)
    if ctx["degree"]:
        edu = section(STANDARD_HEADINGS["education"])
        add(edu[0] if edu else end, "note", "The job asks for a degree. Write yours out in full here, e.g. \"B.Sc. in Industrial Engineering\".", 1)
    if ctx["few_numbers"]:
        plain = [i for i in range(begin, end) if re.match(r"\s*\\item\b", lines[i]) and not re.search(r"\d", code(i))]
        for i in plain[:3]:
            add(i, "note", "Add a number to this one: how much, how many, how fast?", 3)

    return sorted(edits, key=lambda e: (e["line"], e["priority"]))
