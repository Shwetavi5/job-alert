#!/usr/bin/env python3
"""
job_alert.py - Fresh data job alerts sent to Telegram, every 15 minutes.

Built for: Data Analyst / Data Engineer / BI / SQL roles,
W2 contract or full-time, San Jose / Bay Area or US remote.

Uses only Python's standard library (no pip install needed). Python 3.8+.

Sources (all official APIs or public job-board feeds - no scraping):
  1. Adzuna API      - aggregates many US job boards (free key: developer.adzuna.com)
  2. JSearch API     - Google for Jobs results, incl. LinkedIn/Indeed/Glassdoor/ZipRecruiter
                       listings (key via RapidAPI: "JSearch" by OpenWeb Ninja; free tier is limited)
  3. Greenhouse / Lever / Ashby - companies' own public career-page feeds (no key needed)

How to run:
  python job_alert.py --test       # send a test message to Telegram, then exit
  python job_alert.py --once       # check once and send new jobs (used by GitHub Actions)
  python job_alert.py              # keep running on your own computer

Keys are read from environment variables (GitHub Actions "Secrets"), so never
type them into this file if the repository is public.
"""

import argparse
import html
import json
import os
import hashlib
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

# =============================== CONFIG ===============================

# --- Telegram (required). See setup steps in the chat / README. ---
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")   # from @BotFather
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")       # your numeric chat id

# --- Adzuna (recommended, free). Leave blank to skip. ---
ADZUNA_APP_ID = os.getenv("ADZUNA_APP_ID", "")
ADZUNA_APP_KEY = os.getenv("ADZUNA_APP_KEY", "")
# Adzuna limits: a new key gets only 25 test calls; "API Access" gives 500 calls/day
# and 5,000/month. Each Adzuna check uses len(ADZUNA_TERMS) x 2 calls (local + remote),
# so 3 terms every 60 minutes = 144 calls/day (~4,300/month) - inside the limit.
ADZUNA_TERMS = ["data analyst", "data engineer", "analytics engineer"]
ADZUNA_EVERY_MINUTES = 60

# --- JSearch on RapidAPI (optional). Leave blank to skip. ---
# The free tier allows only a limited number of requests per month, so by default
# JSearch is checked less often than the other sources (see JSEARCH_EVERY_MINUTES).
JSEARCH_API_KEY = os.getenv("JSEARCH_API_KEY", "")
JSEARCH_EVERY_MINUTES = 720    # twice a day: 3 searches x 2 x 30 days = 180 of the free 200 requests/month

# --- Company career pages (optional, no key needed). ---
# Find the name in a company's careers URL, e.g.
#   https://boards.greenhouse.io/<NAME>   or  https://job-boards.greenhouse.io/<NAME>
#   https://jobs.lever.co/<NAME>
#   https://jobs.ashbyhq.com/<NAME>
#
# These need NO key and are free, so they are the main source on GitHub Actions.
# A wrong name is simply skipped (you'll see "HTTP 404" in the log) - remove it.
GREENHOUSE_BOARDS = [
    # tech (checked and working)
    "airbnb", "stripe", "databricks", "instacart", "robinhood", "lyft", "pinterest",
    "dropbox", "gusto", "coinbase", "doordashusa", "affirm", "brex", "chime", "samsara",
    "asana", "discord", "reddit", "twitch", "roblox", "figma", "flexport", "sofi", "faire",
    "checkr", "verkada", "scaleai", "duolingo", "squarespace", "okta", "zscaler",
    "cloudflare", "mongodb", "elastic", "fivetran",
    # more companies (any wrong name is skipped and logged as HTTP 404)
    # finance / fintech
    "betterment", "carta", "mercury", "gemini", "justworks", "toast",
    # healthcare / health tech
    "oscar", "zocdoc", "flatironhealth", "komodohealth", "doximity",
    # consumer / retail / media
    "peloton", "nextdoor",
    "kickstarter", "medium",
    # software / data / cloud
    "datadog", "twilio", "gitlab", "airtable",
    "webflow", "calendly", "everlaw", "riotgames", "nuro",
]
LEVER_BOARDS = ["palantir", "spotify", "shieldai"]   # name from jobs.lever.co/<name>
ASHBY_BOARDS = ["openai", "ramp", "notion", "replit", "vanta", "linear",
                "deel", "posthog", "supabase", "hex", "modal", "perplexity"]

# Optional: extra boards from environment variables, comma-separated.
GREENHOUSE_BOARDS += [b.strip() for b in os.getenv("GREENHOUSE_BOARDS", "").split(",") if b.strip()]
LEVER_BOARDS += [b.strip() for b in os.getenv("LEVER_BOARDS", "").split(",") if b.strip()]
ASHBY_BOARDS += [b.strip() for b in os.getenv("ASHBY_BOARDS", "").split(",") if b.strip()]

CHECK_EVERY_MINUTES = 15

# Searches sent to Adzuna / JSearch.
SEARCH_TERMS = [
    "associate data engineer",
    "junior data engineer",
    "entry level data engineer",
    "data analyst",
    "data engineer",
    "analytics engineer",
    "business intelligence analyst",
    "BI developer",
    "SQL developer",
    "ETL developer",
    "institutional research analyst",
    "reporting analyst",
]
LOCATIONS = []                      # empty = whole USA (Adzuna's "us" search is US-only)
ADZUNA_DISTANCE_KM = 80             # ~50 miles around each location
INCLUDE_US_REMOTE = True            # also search "remote" across the US

# A job is kept only if its TITLE contains one of these (lowercase).
# Job titles, from best match to stretch. A job is kept if its title contains any of these.
# Each alert is labeled with its tier, and best matches are sent first.
TITLE_TIERS = {
    "⭐ Best match": [
        "data analyst", "junior data analyst", "data analyst i", "data analyst ii",
        "business intelligence", "bi analyst", "bi developer", "bi engineer",
        "reporting analyst", "report developer", "reporting developer",
        "tableau developer", "tableau", "power bi developer", "power bi",
        "analytics engineer", "junior analytics engineer",
        "data engineer", "junior data engineer", "associate data engineer", "data engineer i",
    ],
    "✅ Good match": [
        "sql developer", "t-sql developer", "sql analyst", "database developer",
        "etl developer", "etl engineer", "data integration", "data warehouse",
        "data quality", "data integrity", "data qa", "data operations",
        "data specialist", "data associate", "analytics associate", "analytics specialist",
        "healthcare data", "health data", "clinical data", "dbt", "snowflake",
        "reporting specialist", "decision support analyst", "analytics analyst",
        "data consultant", "analytics consultant", "technology analyst", "technical analyst",
        "application development analyst", "data quality analyst", "business data analyst",
        "azure data engineer", "snowflake developer", "databricks developer", "data warehouse engineer",
    ],
    "🎯 Stretch": [
        "business analyst", "business systems analyst", "it business analyst", "systems analyst",
        "institutional research", "research data analyst", "research analyst",
        "machine learning engineer", "ml engineer", "data scientist", "data science",
        "databricks", "cloud data engineer",
        "product analyst", "operations analyst", "marketing analyst", "sales analyst",
        "intelligence analyst", "insights analyst",
        "financial analyst", "financial data analyst", "finance analyst", "fp&a analyst",
    ],
}
TITLE_MUST_MATCH = [t for tier in TITLE_TIERS.values() for t in tier]


def title_tier(title):
    """Tier of the most specific (longest) matching phrase, e.g. "Clinical Data Analyst"
    is a Good match via "clinical data", not a Best match via "data analyst"."""
    t = title.lower()
    best, best_len = "", 0
    for tier, words in TITLE_TIERS.items():
        for w in words:
            if w in t and len(w) > best_len:
                best, best_len = tier, len(w)
    return best


# Staffing firms: alert reminds you to ask the recruiter for the end client and contract length.
STAFFING_FIRMS = ["robert half", "insight global", "apex systems", "kforce", "teksystems",
                  "randstad", "aerotek", "motion recruitment", "beacon hill", "addison group"]

# IT consulting / services firms that hire directly on W-2 (EAD is fine, no sponsorship needed).
CONSULTING_FIRMS = ["tata consultancy", "tcs", "infosys", "tech mahindra", "hcltech", "hcl technologies",
                    "hcl america", "cognizant", "wipro", "capgemini", "ltimindtree", "lti mindtree",
                    "mphasis", "persistent systems", "hexaware", "ust global", "ust", "birlasoft",
                    "virtusa", "zensar", "epam"]
BAY_AREA = ["san jose", "santa clara", "sunnyvale", "mountain view", "palo alto", "menlo park",
            "cupertino", "milpitas", "fremont", "san francisco", "oakland", "redwood city",
            "san mateo", "pleasanton", "san ramon", "foster city", "south san francisco",
            "hayward", "berkeley", "walnut creek", "emeryville", "campbell", "los gatos", "bay area"]


def is_consulting(company):
    words = re.findall(r"[a-z]+", (company or "").lower())
    name = " ".join(words)
    return any((f in words) if " " not in f and len(f) <= 4 else (f in name) for f in CONSULTING_FIRMS)


# Universities and public agencies use "II"/"III" for normal levels (e.g. SJSU
# "Institutional Research Analyst III" accepts a master's in place of years).
# Titles with these words are allowed even if they contain "III".
LEVEL_OK_WORDS = ["institutional research", "research analyst", "university", "college"]

# Skip titles containing these (too senior for now). Remove words you want to allow.
TITLE_EXCLUDE = [
    "senior", "sr.", "sr ", "lead", "principal", "staff", "manager",
    "director", "head of", "architect", "vp", "intern", " iii", " iv",
]

# Skip jobs whose stated minimum experience is above this (e.g. "4+ years ... experience").
MAX_MIN_YEARS = 3

# Phrases that suggest the employer trains or hires juniors. Jobs with these are
# marked "🌱 Junior-friendly" and sent first.
TRAINING_SIGNALS = [
    "0-2 years", "0–2 years", "1-3 years", "1–3 years", "0-3 years", "1-2 years",
    "entry level", "entry-level", "new grad", "recent graduate", "early career",
    "associate data", "junior", "data engineer i ", "data analyst i ", "analytics engineer i ",
    "will train", "willing to train", "training provided", "mentorship", "mentoring",
    "rotational program", "associate program", "learn on the job",
    "graduate study may be substituted", "may be substituted for the required experience",
]

# ---- Fit score (0-100) against Shwetarani's resume. ----
# 0 = send every job whose title matches (the score is still shown in the alert, so you
# know how much to tailor the resume). Raise it (e.g. 50) to get only close matches.
MIN_SCORE = 0

# Skills you have, with how much each counts when a posting mentions it.
MY_SKILLS = {
    "sql": 14, "t-sql": 6, "sql server": 6, "postgres": 4, "snowflake": 6, "bigquery": 4,
    "tableau": 8, "power bi": 8, "looker": 4, "dashboard": 5, "excel": 3,
    "python": 7, "pandas": 3, "dbt": 8, "airflow": 5, "etl": 6, "elt": 3,
    "data quality": 6, "data validation": 6, "data warehouse": 5, "star schema": 3,
    "data model": 4, "gcp": 3, "azure": 2, "docker": 2, "git": 2, "stored procedure": 4,
    "statistic": 3, "regression": 2,
}
# Tools you don't have yet; each one a posting *requires* lowers the score a little.
MY_GAPS = [
    "spark", "scala", "java ", "kafka", "kubernetes", "aws", "redshift", "databricks",
    "sas", "spss", "stata", " r ", "hadoop", "informatica", "ssis", "salesforce",
]

# Skip a job if its description contains any of these (you have an EAD).
TEXT_EXCLUDE = [
    "c2c only", "corp to corp only", "corp-to-corp only", "1099 only",
    "us citizens only", "u.s. citizens only", "must be a us citizen",
    "must be a u.s. citizen", "green card only", "gc holders only",
    "usc only", "usc/gc only", "security clearance", "active clearance",
    "ts/sci", "secret clearance",
]

# Contract jobs: if True, a contract job is kept only when "W2" appears in it.
# Full-time jobs are always kept.
REQUIRE_W2_FOR_CONTRACT = True

# Only alert on jobs posted within this many hours. GitHub runs the script every 5 minutes,
# so a new posting normally reaches you within about 5-15 minutes of being published.
# 3 hours is a safety margin in case GitHub skips or delays a run - nothing older is sent.
MAX_AGE_HOURS = 3
# JSearch is checked once a day (free plan), so its jobs may be up to 24 h old.
SOURCE_MAX_AGE_HOURS = {"jsearch": 24}

# Where already-sent jobs are remembered (so you never get the same job twice).
# Only hashes are stored, so the file reveals nothing if the repository is public.
STATE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seen_jobs.json")
FORGET_AFTER_DAYS = 45

# ============================ END CONFIG ==============================

USER_AGENT = "job-alert-script/1.0 (personal job search)"
TIMEOUT = 30


def log(msg):
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)


def http_json(url, headers=None, data=None):
    """GET (or POST if data) a URL and return parsed JSON, or None on error."""
    req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as e:
        log(f"HTTP {e.code} for {url.split('?')[0]}")
    except Exception as e:  # network errors, bad JSON, timeouts
        log(f"Error for {url.split('?')[0]}: {e}")
    return None


def parse_time(value):
    """Turn ISO strings or epoch numbers into an aware UTC datetime (or None)."""
    if value is None or value == "":
        return None
    try:
        if isinstance(value, (int, float)):
            # Lever uses milliseconds
            secs = value / 1000 if value > 10_000_000_000 else value
            return datetime.fromtimestamp(secs, tz=timezone.utc)
        s = str(value).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


def strip_tags(text):
    return re.sub(r"<[^>]+>", " ", text or "")


# ------------------------------ Sources -------------------------------

def make_job(source, job_id, title, company, location, url, posted, emp_type, text):
    return {
        "key": f"{source}:{job_id}",
        "source": source,
        "title": (title or "").strip(),
        "company": (company or "").strip() or "Unknown company",
        "location": (location or "").strip(),
        "url": url or "",
        "posted": parse_time(posted),
        "type": (emp_type or "").strip(),
        "text": strip_tags(text).lower(),
    }


def due(name, every_minutes):
    """True if source `name` hasn't run in `every_minutes`; records the run time in STATE."""
    last = STATE["last"].get(name, 0)
    # small grace so a 60-min source still runs on GitHub's slightly early/late schedules
    if time.time() - last < every_minutes * 60 - 120:
        return False
    STATE["last"][name] = time.time()
    return True


def fetch_adzuna():
    if not (ADZUNA_APP_ID and ADZUNA_APP_KEY):
        return []
    if not due("adzuna", ADZUNA_EVERY_MINUTES):
        return []
    jobs = []
    places = [(loc, ADZUNA_DISTANCE_KM) for loc in LOCATIONS] or [("", None)]  # "" = all of the USA
    max_days = max(1, -(-MAX_AGE_HOURS // 24))
    for term in ADZUNA_TERMS:
        for where, dist in places:
            what = term
            params = {
                "app_id": ADZUNA_APP_ID,
                "app_key": ADZUNA_APP_KEY,
                "what": what,
                "results_per_page": 50,
                "max_days_old": max_days,
                "sort_by": "date",
                "content-type": "application/json",
            }
            if where:
                params["where"] = where
                params["distance"] = dist
            url = "https://api.adzuna.com/v1/api/jobs/us/search/1?" + urllib.parse.urlencode(params)
            data = http_json(url)
            for r in (data or {}).get("results", []):
                emp = " ".join(x for x in [r.get("contract_time"), r.get("contract_type")] if x)
                jobs.append(make_job(
                    "adzuna", r.get("id"), r.get("title"),
                    (r.get("company") or {}).get("display_name"),
                    (r.get("location") or {}).get("display_name"),
                    r.get("redirect_url"), r.get("created"), emp,
                    f"{r.get('title', '')} {r.get('description', '')} {emp}",
                ))
            time.sleep(1)  # be polite to the API
    return jobs


def fetch_jsearch():
    if not JSEARCH_API_KEY:
        return []
    if not due("jsearch", JSEARCH_EVERY_MINUTES):
        return []
    jobs = []
    headers = {"X-RapidAPI-Key": JSEARCH_API_KEY, "X-RapidAPI-Host": "jsearch.p.rapidapi.com"}
    # 3 searches per run, twice a day = ~180 requests/month (free plan is 200).
    # 5 searches rotate, so each one runs about every 20 hours (inside the 24 h window).
    all_queries = [
        "entry level data analyst",
        "junior data engineer",
        "business intelligence analyst",
        "data analyst OR data engineer OR SQL developer at Cognizant OR Infosys OR TCS OR Wipro OR HCLTech OR Capgemini OR Tech Mahindra OR LTIMindtree",
        "data analyst OR ETL developer OR business analyst at EPAM OR Persistent Systems OR UST OR Virtusa OR Mphasis OR Hexaware OR Birlasoft OR Zensar",
    ]
    if os.getenv("JSEARCH_QUERIES"):  # manual test: "query one | query two"
        all_queries = [q.strip() for q in os.getenv("JSEARCH_QUERIES").split("|") if q.strip()][:3]
    start = STATE.setdefault("jsearch_turn", 0) % len(all_queries)
    queries = [all_queries[(start + k) % len(all_queries)] for k in range(min(3, len(all_queries)))]
    if not os.getenv("JSEARCH_QUERIES"):
        STATE["jsearch_turn"] = start + 3
    for q in queries:
        params = {
            "query": q,
            "page": 1,
            "num_pages": 1,
            "date_posted": "today",
            "employment_types": "FULLTIME,CONTRACTOR",
            "country": "us",
        }
        url = "https://jsearch.p.rapidapi.com/search-v2?" + urllib.parse.urlencode(params)
        data = http_json(url, headers=headers)
        rows = (data or {}).get("data", []) or []
        if isinstance(rows, dict):  # search-v2 may wrap results, e.g. {"jobs": [...]}
            rows = rows.get("jobs") or rows.get("results") or []
        log(f"JSearch '{q[:40]}...': {len(rows)} jobs" +
            ("" if rows else f" (response keys: {list((data or {}).keys())[:6]})"))
        if rows and os.getenv("JSEARCH_DEBUG"):
            sample = rows[0]
            log("JSearch fields: " + ", ".join(f"{k}={str(v)[:40]!r}" for k, v in sample.items()
                                                if not isinstance(v, (list, dict)))[:1500])
        for r in rows:
            loc = ", ".join(x for x in [r.get("job_city"), r.get("job_state")] if x)
            if r.get("job_is_remote"):
                loc = (loc + " (Remote)").strip()
            jobs.append(make_job(
                "jsearch", r.get("job_id"), r.get("job_title"), r.get("employer_name"),
                loc, r.get("job_apply_link") or r.get("job_google_link"),
                r.get("job_posted_at_datetime_utc"), r.get("job_employment_type"),
                f"{r.get('job_title', '')} {r.get('job_description', '')} {r.get('job_employment_type', '')}",
            ))
        time.sleep(1)
    return jobs


def fetch_greenhouse():
    jobs = []
    for board in GREENHOUSE_BOARDS:
        data = http_json(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true")
        for r in (data or {}).get("jobs", []):
            jobs.append(make_job(
                "greenhouse", r.get("id"), r.get("title"), board,
                (r.get("location") or {}).get("name"), f"https://job-boards.greenhouse.io/{board}/jobs/{r.get('id')}",
                r.get("first_published"), "",
                f"{r.get('title', '')} {html.unescape(r.get('content') or '')}",
            ))
    return jobs


def fetch_lever():
    jobs = []
    for board in LEVER_BOARDS:
        data = http_json(f"https://api.lever.co/v0/postings/{board}?mode=json")
        for r in data or []:
            cat = r.get("categories") or {}
            jobs.append(make_job(
                "lever", r.get("id"), r.get("text"), board, cat.get("location"),
                r.get("hostedUrl"), r.get("createdAt"), cat.get("commitment"),
                f"{r.get('text', '')} {r.get('descriptionPlain', '')} {cat.get('commitment', '')}",
            ))
    return jobs


def fetch_ashby():
    jobs = []
    for board in ASHBY_BOARDS:
        data = http_json(f"https://api.ashbyhq.com/posting-api/job-board/{board}")
        for r in (data or {}).get("jobs", []):
            jobs.append(make_job(
                "ashby", r.get("id"), r.get("title"), board, r.get("location"),
                r.get("jobUrl"), r.get("publishedAt"), r.get("employmentType"),
                f"{r.get('title', '')} {r.get('descriptionPlain', '')} {r.get('employmentType', '')}",
            ))
    return jobs


# ------------------------------ Filtering -----------------------------

US_STATES = {
    "AL": "alabama", "AK": "alaska", "AZ": "arizona", "AR": "arkansas", "CA": "california",
    "CO": "colorado", "CT": "connecticut", "DE": "delaware", "DC": "district of columbia",
    "FL": "florida", "GA": "georgia", "HI": "hawaii", "ID": "idaho", "IL": "illinois",
    "IN": "indiana", "IA": "iowa", "KS": "kansas", "KY": "kentucky", "LA": "louisiana",
    "ME": "maine", "MD": "maryland", "MA": "massachusetts", "MI": "michigan", "MN": "minnesota",
    "MS": "mississippi", "MO": "missouri", "MT": "montana", "NE": "nebraska", "NV": "nevada",
    "NH": "new hampshire", "NJ": "new jersey", "NM": "new mexico", "NY": "new york",
    "NC": "north carolina", "ND": "north dakota", "OH": "ohio", "OK": "oklahoma", "OR": "oregon",
    "PA": "pennsylvania", "RI": "rhode island", "SC": "south carolina", "SD": "south dakota",
    "TN": "tennessee", "TX": "texas", "UT": "utah", "VT": "vermont", "VA": "virginia",
    "WA": "washington", "WV": "west virginia", "WI": "wisconsin", "WY": "wyoming",
}
US_WORDS = ["united states", "usa", "u.s.", "us-remote", "remote us", "remote - us",
            "remote, us", "us remote", "(us)", "us only", "anywhere in the us"]
US_CITIES = ["new york", "san francisco", "seattle", "chicago", "boston", "austin", "denver",
             "atlanta", "los angeles", "san jose", "san diego", "dallas", "houston", "miami",
             "philadelphia", "phoenix", "portland", "nashville", "salt lake city", "pittsburgh",
             "minneapolis", "detroit", "charlotte", "raleigh", "washington, d.c.", "palo alto",
             "mountain view", "sunnyvale", "menlo park", "redwood city", "oakland", "bay area"]
NON_US = ["canada", "toronto", "vancouver", "montreal", "ontario", "mexico", "brazil", "são paulo",
          "argentina", "colombia", "united kingdom", "uk", "england", "london", "ireland", "dublin",
          "germany", "berlin", "munich", "france", "paris", "netherlands", "amsterdam", "spain",
          "madrid", "portugal", "lisbon", "poland", "warsaw", "switzerland", "zurich", "sweden",
          "india", "bengaluru", "bangalore", "hyderabad", "pune", "mumbai", "delhi", "singapore",
          "japan", "tokyo", "korea", "seoul", "china", "hong kong", "taiwan", "australia", "sydney",
          "melbourne", "new zealand", "israel", "tel aviv", "philippines", "emea", "apac", "latam",
          "europe", "worldwide", "global"]


def us_location(job):
    """Return (True, state) for a US job, or (False, "") for a non-US one."""
    raw = job["location"] or ""
    loc = raw.lower()
    words = set(re.findall(r"[a-z]+", loc))
    # 1) Clear US signals: full state names, US cities, "United States"/"US".
    for abbr, name in US_STATES.items():
        if name in loc:
            return True, abbr
    if any(w in loc for w in US_WORDS) or "us" in words or any(c in loc for c in US_CITIES):
        return True, "US"
    # 2) Foreign places (checked before 2-letter codes, so "Bengaluru, IN" isn't Indiana).
    if any((w in words) if " " not in w else (w in loc) for w in NON_US):
        return False, ""
    # 3) 2-letter state codes, e.g. "Austin, TX".
    for abbr in US_STATES:
        if re.search(r"(,|\b)\s*%s\b" % abbr, raw):
            return True, abbr
    # Bare "Remote" (or blank): keep only if the posting itself says US.
    head = job["text"][:1500]
    if any(w in head for w in ["united states", "us-based", "u.s.-based", "based in the us",
                               "remote (us)", "anywhere in the us", "usa"]):
        return True, "US"
    return False, ""


YEARS_RE = re.compile(
    r"(\d{1,2})\s*(?:\+|plus)?\s*(?:(?:-|–|to)\s*\d{1,2}\s*\+?\s*)?years?\s+(?:of\s+)?(?:[a-z/&,-]+\s+){0,4}?experience"
)


def min_years_required(text):
    """Smallest 'N years ... experience' number in the text, or None if not stated."""
    nums = [int(n) for n in YEARS_RE.findall(text) if 0 <= int(n) <= 15]
    return min(nums) if nums else None


CONTRACT_PHRASES = [
    "contract role", "contract position", "contract job", "contract opportunity",
    "contract assignment", "contract-to-hire", "contract to hire", "w2 contract",
    "w-2 contract", "contract (w2)", "contractor role", "temporary position",
    "temp-to-hire", "c2h", "month contract", "months contract", "-month contract",
    "duration:", "contract duration", "contract length", "1099",
]


def classify(job):
    """Return (keep: bool, label: str). Also stores the reason in job["why"]."""
    def skip(reason):
        job["why"] = reason
        return False, ""

    title = job["title"].lower()
    text = job["text"]
    loc = job["location"].lower()

    if not any(k in title for k in TITLE_MUST_MATCH):
        return skip("title not in list")
    level_ok = any(w in f"{title} {text[:300]}" for w in LEVEL_OK_WORDS)
    for k in TITLE_EXCLUDE:
        if k in f" {title} " and not (level_ok and k in (" iii", " iv")):
            return skip(f"senior/excluded title ('{k.strip()}')")
    for k in TEXT_EXCLUDE:
        if k in text:
            return skip(f"description says '{k}'")
    years = min_years_required(text)
    substitutes = "substitut" in text  # e.g. "graduate study may be substituted"
    if years is not None and years > MAX_MIN_YEARS and not substitutes:
        return skip(f"asks {years}+ years")

    is_remote = "remote" in loc or "remote" in title or "remote" in text[:400]
    # USA only: any state, or remote within the US. Adzuna's "us" search is already US-only.
    in_us, state = us_location(job)
    if job["source"] != "adzuna" and not in_us:
        return skip(f"not in USA ('{job['location'][:40]}')")

    # Job type: trust the board's own field first; only clear phrases in the text count.
    typ = job["type"].lower()
    blob = f"{typ} {title} {text}"
    has_w2 = bool(re.search(r"\bw-?2\b", blob))
    is_full_time = any(w in f"{typ} {title} {text}" for w in
                       ["full_time", "full-time", "full time", "fulltime", "permanent"])
    is_contract = (any(w in typ for w in ["contract", "temporary", "temp", "contractor"])
                   or "contract" in title
                   or any(p in text for p in CONTRACT_PHRASES))

    if is_contract and not is_full_time:
        if has_w2:
            label = "W2 contract"
        elif REQUIRE_W2_FOR_CONTRACT:
            return skip("contract without W2")
        else:
            label = "Contract (W2 not stated)"
    elif is_contract and has_w2:
        label = "W2 contract"
    elif is_full_time:
        label = "Full-time"
    else:
        label = "Type not stated"

    if is_remote:
        label += " | Remote"
    if years is not None:
        label += f" | {years}+ yrs asked"
    junior = any(s in f" {title} {text} " for s in TRAINING_SIGNALS)
    tier = title_tier(job["title"])
    if any(f in job["company"].lower() or f in text[:600] for f in STAFFING_FIRMS):
        label += " | 🏢 Staffing firm: ask the recruiter for the end client & contract length"
    if is_consulting(job["company"]):
        label += " | 🏛️ IT consulting firm (W-2 direct hire, EAD OK)"
    if any(c in job["location"].lower() for c in BAY_AREA):
        label = "📍 Bay Area | " + label
    score, matched = fit_score(f" {title} {text} ", years, junior)
    if score < MIN_SCORE:
        return skip(f"fit score {score} below {MIN_SCORE}")
    if junior:
        label = "🌱 Junior-friendly | " + label
    label = f"{tier} | Fit {score}/100 | " + label
    if matched:
        label += "\nMatches: " + ", ".join(matched[:6])
    job["why"] = "SENT"
    return True, label


def fit_score(text, years, junior):
    """Rough 0-100 fit against the resume. Returns (score, matched skill names)."""
    matched = [s for s in MY_SKILLS if s in text]
    skill_points = min(50, sum(MY_SKILLS[s] for s in matched))
    score = 30 + skill_points
    if junior:
        score += 10
    if years is not None:
        score += 10 if years <= 2 else (0 if years == 3 else -10)
    gaps = sum(1 for g in MY_GAPS if g in text)
    score -= min(15, 3 * gaps)
    return max(0, min(100, score)), matched


def fresh_enough(job):
    if job["posted"] is None:
        return False  # unknown posting time: skip, so you never get an old link
    limit = SOURCE_MAX_AGE_HOURS.get(job["source"], MAX_AGE_HOURS)
    return datetime.now(timezone.utc) - job["posted"] <= timedelta(hours=limit)


# ------------------------------ Storage -------------------------------

STATE = {"seen": {}, "last": {}}


def load_state():
    global STATE
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            data = json.load(f)
        STATE = {"seen": data.get("seen", {}), "last": data.get("last", {}), "welcomed": data.get("welcomed", False),
                 "jsearch_turn": data.get("jsearch_turn", 0)}
    except (FileNotFoundError, json.JSONDecodeError):
        STATE = {"seen": {}, "last": {}}
    cutoff = time.time() - FORGET_AFTER_DAYS * 86400
    STATE["seen"] = {h: t for h, t in STATE["seen"].items() if t >= cutoff}


def save_state():
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(STATE, f, sort_keys=True, indent=0)
    os.replace(tmp, STATE_PATH)


def _h(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def signature(job):
    """Same job posted on several boards -> same signature (title + company)."""
    t = re.sub(r"[^a-z0-9]+", " ", job["title"].lower()).strip()
    c = re.sub(r"[^a-z0-9]+", " ", job["company"].lower()).strip()
    return f"{t}|{c}"


def is_new(job):
    return _h(job["key"]) not in STATE["seen"] and _h(signature(job)) not in STATE["seen"]


def mark_seen(job):
    now = int(time.time())
    STATE["seen"][_h(job["key"])] = now
    STATE["seen"][_h(signature(job))] = now


# ------------------------------ Telegram ------------------------------

def telegram_send(text):
    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID):
        log("Telegram not configured - printing instead:\n" + re.sub(r"<[^>]+>", "", text))
        return True
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    body = urllib.parse.urlencode({
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode()
    res = http_json(url, data=body)
    ok = bool(res and res.get("ok"))
    if not ok:
        log(f"Telegram send failed: {res}")
    return ok


def format_job(job, label):
    e = html.escape
    age = ""
    if job["posted"]:
        mins = int((datetime.now(timezone.utc) - job["posted"]).total_seconds() // 60)
        age = f"{mins} min ago" if mins < 120 else f"{mins // 60} h ago"
    main, _, extra = label.partition("\n")
    lines = [
        f"<b>{e(job['title'])}</b>",
        f"🏢 {e(job['company'])} - 📍 {e(job['location'] or 'Location not stated')}",
        f"{e(main)}" + (f" | {age}" if age else "") + f" | via {job['source']}",
    ]
    if extra:
        lines.append(e(extra))
    lines.append(f'🔗 <a href="{e(job["url"])}">Open job / apply</a>')
    return "\n".join(lines)


def send_jobs(items):
    """Send in chunks under Telegram's 4096-character limit. Returns jobs that were sent."""
    sent, chunk, chunk_jobs = [], "", []
    for job, label in items:
        block = format_job(job, label) + "\n\n"
        if len(chunk) + len(block) > 3800 and chunk:
            if telegram_send(chunk):
                sent += chunk_jobs
            chunk, chunk_jobs = "", []
            time.sleep(1)
        chunk += block
        chunk_jobs.append(job)
    if chunk and telegram_send(chunk):
        sent += chunk_jobs
    return sent


# ------------------------------ Main loop -----------------------------

def run_once(report=False):
    all_jobs = []
    for name, fn in [("Adzuna", fetch_adzuna), ("JSearch", fetch_jsearch),
                     ("Greenhouse", fetch_greenhouse), ("Lever", fetch_lever), ("Ashby", fetch_ashby)]:
        found = fn()
        if found:
            log(f"{name}: {len(found)} jobs fetched")
        all_jobs += found

    picked, seen_now = [], set()
    stats = {"fetched": len(all_jobs), "fresh": 0, "title_ok": 0, "passed_filters": 0, "already_sent": 0}
    for job in all_jobs:
        if not job["url"] or not fresh_enough(job):
            # Report mode: also show matching-title jobs from the last 24 h that are too old to send.
            if report and job["posted"] and any(k in job["title"].lower() for k in TITLE_MUST_MATCH):
                age_h = (datetime.now(timezone.utc) - job["posted"]).total_seconds() / 3600
                if age_h <= 24:
                    keep, _ = classify(job)
                    log(f"  [OLD ] {job['title'][:60]} | {job['company']} | {job['location'][:35]} | "
                        f"{age_h:.1f} h old (only last {MAX_AGE_HOURS} h are sent) | would be: "
                        f"{'KEEP' if keep else 'SKIP - ' + job.get('why', '')}")
            continue
        stats["fresh"] += 1
        if any(k in job["title"].lower() for k in TITLE_MUST_MATCH):
            stats["title_ok"] += 1
        keep, label = classify(job)
        if report and any(k in job["title"].lower() for k in TITLE_MUST_MATCH + ["data", "analyst", "analytics"]):
            when = job["posted"].astimezone(timezone.utc).strftime("%H:%M UTC") if job["posted"] else "?"
            log(f"  [{'KEEP' if keep else 'SKIP'}] {job['title'][:60]} | {job['company']} | "
                f"{job['location'][:35]} | posted {when} | {job['url'] if keep else job.get('why', '')}")
        if not keep:
            continue
        stats["passed_filters"] += 1
        sig = signature(job)
        if sig in seen_now or not is_new(job):
            stats["already_sent"] += 1
            continue
        seen_now.add(sig)
        picked.append((job, label))
    log("Breakdown: " + ", ".join(f"{k}={v}" for k, v in stats.items()))

    if not STATE.get("welcomed"):
        STATE["welcomed"] = True
        telegram_send("✅ <b>Job alert bot is live.</b>\nI check every 15 minutes and send new "
                      "data jobs that fit you (score 50+). Quiet hours mean no new matches.")

    epoch = datetime.min.replace(tzinfo=timezone.utc)
    # Best fit first, then newest first.
    tier_rank = {name: i for i, name in enumerate(reversed(list(TITLE_TIERS)))}
    picked.sort(key=lambda x: (tier_rank.get(title_tier(x[0]["title"]), -1),
                               x[0]["posted"] or epoch), reverse=True)
    if not picked:
        log("No new matching jobs.")
        return 0

    log(f"{len(picked)} new matching jobs - sending to Telegram")
    header = f"🔔 <b>{len(picked)} new data job(s)</b> - {datetime.now().strftime('%b %d, %I:%M %p')}\n\n"
    telegram_send(header.strip())
    for job in send_jobs(picked):
        mark_seen(job)
    return len(picked)


def main():
    ap = argparse.ArgumentParser(description="Fresh data job alerts to Telegram")
    ap.add_argument("--once", action="store_true", help="check once and exit")
    ap.add_argument("--test", action="store_true", help="send a Telegram test message and exit")
    ap.add_argument("--report", action="store_true", help="also log every fresh data job and why it was kept or skipped")
    args = ap.parse_args()

    if args.test:
        ok = telegram_send("✅ Job alert bot is connected. You'll get new data jobs here.")
        sys.exit(0 if ok else 1)

    if not any([ADZUNA_APP_ID and ADZUNA_APP_KEY, JSEARCH_API_KEY,
                GREENHOUSE_BOARDS, LEVER_BOARDS, ASHBY_BOARDS]):
        log("No job sources configured. Add an Adzuna key, a JSearch key, or company boards in CONFIG.")
        sys.exit(1)

    if not (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID) and os.getenv("GITHUB_ACTIONS"):
        log("Telegram secrets are missing. Add TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in "
            "Settings > Secrets and variables > Actions. Nothing was checked or saved.")
        sys.exit(0)

    load_state()
    if args.once:
        run_once(report=args.report)
        save_state()
        return

    log(f"Running. Checking every {CHECK_EVERY_MINUTES} minutes. Press Ctrl+C to stop.")
    while True:
        try:
            run_once()
            save_state()
        except Exception as e:
            log(f"Unexpected error (will retry next round): {e}")
        time.sleep(CHECK_EVERY_MINUTES * 60)


if __name__ == "__main__":
    main()
