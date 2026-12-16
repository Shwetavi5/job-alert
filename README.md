# Job alerts to Telegram (runs free on GitHub)

Every 15 minutes, GitHub runs `job_alert.py`. It finds new Data Analyst / Data Engineer /
BI / SQL jobs (W2 contract or full-time, Bay Area or US remote), scores each one against
my resume, and sends the ones scoring 50+ to my Telegram: title, company, location,
job type, fit score, matching skills and the apply link.

Nothing runs on my laptop, so it keeps working when the Mac is off.

## Setup

### 1. Telegram bot
1. In Telegram, message **@BotFather** -> `/newbot` -> pick a name and a username ending in `bot`.
2. Copy the **token** it gives you.
3. Open your new bot, tap **Start**, send it "hi".
4. In a browser open `https://api.telegram.org/bot<TOKEN>/getUpdates` and copy the number
   after `"chat":{"id":` - that's your **chat ID**.

### 2. Create the repository
1. On GitHub: **New repository** -> name it `job-alert`.
   - **Public** = unlimited free Actions minutes (keys stay hidden in Secrets;
     `seen_jobs.json` only holds hashes).
   - **Private** = 2,000 free minutes/month -> change the schedule in
     `.github/workflows/job-alert.yml` to `*/30 * * * *`.
2. Upload these files, keeping the folders:
   - `job_alert.py`
   - `.github/workflows/job-alert.yml`
   - `README.md`

### 3. Add your keys as Secrets (never put keys in the code)
Repository -> **Settings** -> **Secrets and variables** -> **Actions** -> **New repository secret**:

| Name | Value | Needed? |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | token from BotFather | Yes |
| `TELEGRAM_CHAT_ID` | your chat ID | Yes |
| `ADZUNA_APP_ID` | Adzuna Application ID | Optional |
| `ADZUNA_APP_KEY` | Adzuna Application Key | Optional |
| `JSEARCH_API_KEY` | RapidAPI key for JSearch | Optional |

With only the two Telegram secrets, it still works using free company career pages
(Greenhouse boards listed in `job_alert.py`).

### 4. Turn it on and test
1. **Actions** tab -> enable workflows if asked.
2. Click **Job alerts to Telegram** -> **Run workflow**.
3. Open the run to see the log ("Greenhouse: N jobs fetched", "N new matching jobs").
4. After that it runs by itself every 15 minutes.

## Change what it looks for
Edit the CONFIG section at the top of `job_alert.py` on GitHub (pencil icon):
- `GREENHOUSE_BOARDS` - add companies (name from `boards.greenhouse.io/<name>`).
- `TITLE_MUST_MATCH`, `TITLE_EXCLUDE` - which titles to keep or skip.
- `MIN_SCORE` - raise to 60 for fewer, better alerts.
- `MAX_MIN_YEARS` - skip jobs asking more than this many years.

## Good to know
- GitHub can start scheduled runs a few minutes late; that's normal.
- GitHub pauses schedules in repos with no activity for 60 days. This workflow commits
  `seen_jobs.json` when new jobs are sent, which counts as activity. If it's ever paused,
  re-enable it in the Actions tab.
- A new Adzuna key only has 25 test calls; full access needs a plan on Adzuna.
