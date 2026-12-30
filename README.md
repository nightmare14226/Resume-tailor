# Resume Tailor

Paste a job description and get a tailored resume PDF.

1. **Jev** reads the job description and picks the best base resume. With one base resume this step is skipped, and you can always choose the resume yourself.
2. **Claude** gets that resume, the job description and [the tailoring prompt](prompts/tailoring.md), and returns the new wording as JSON. To save tokens, it only writes the bullets it changes. In the two most recent jobs, bullets about leading, architecture and mentoring are the last to be cut.
3. **The match check** keeps at least 90% of the skills, puts the ones the job asks for first, and brings back any work that proves a technology the job asks for. It then shows how many of them the resume covers. It also keeps the resume's [shape](#shape-of-the-resume).
4. **The truth check** puts the original text back wherever the new wording adds a number or technology that the resume doesn't support. Employers, titles, dates and contact details always come from the base resume.
5. **The PDF generator** turns the JSON into an A4 PDF. The file is named after the person and the company, such as `Ada-Example-Fabrikam.pdf`. If the job ad does not name the company, it is just the person's name. Links to GitHub are left out.

## Run it

You need [uv](https://docs.astral.sh/uv/) and Google Chrome.

```sh
cp .env.example .env    # then add your keys
uv run python -m app.main
```

Open <http://localhost:8100>. Restart after changing `.env`.

| Key | Used for | Where to get it |
|---|---|---|
| `ANTHROPIC_API_KEY` | Tailoring, and reading uploaded resume PDFs | <https://platform.claude.com> |
| `TYPESAFE_API_KEY` | Jev, once there are two or more base resumes | <https://console.typesafe.ai/keys> |
| `DATABASE_URL` | Optional: the history in Supabase, see [History](#history) | Your Supabase project |

## ATS score

Applicant tracking systems (ATS) search for literal words. The score is an estimate: 70% for the job's keywords found word for word (technologies count double), 15% for the job title in the headline and 15% for having every standard section. It is shown for the base resume and the tailored one. Keywords that the resume does not show are listed as missing.

The score comes from code, so it uses no tokens.

## Role match

Claude Haiku 5.5 rates from 0 to 100 how well the candidate's past work fits the job: the kind of work, the seniority and the main requirements, in equal parts. It reads the summary and the jobs, not the skills list, because the skills list copies the job's words. It costs about $0.0005 per resume, and the same resume can score a few points higher or lower each time. If it fails, the resume is still made.

## Skills and experience you have but did not list

Keep **Include the skills and experience each job asks for** on for a base resume when you have the skills that your jobs ask for, even if the resume does not list them all. The app then adds, in the job's own words:

- the technologies and a few standard terms, to the skills list;
- 3 to 5 drafted bullets for the job's main requirements, to the two most recent jobs. The app does not know where you did this work, so the bullets hold no numbers, results or team roles. **Read each one and remove what is not true for that company**;
- each added technology, to the technologies line of the job it fits best.

The page lists each added skill and bullet with a way to remove it, without using Claude. A removed skill also takes away the bullets that name it. It is saved in `not_my_skills` so that it is never added again.

It is on for every base resume until you turn it off under **Base resumes**. In the JSON file it is `adds_job_skills`. Turn it off for someone who has not said that they have those skills.

## Suggested results

Each drafted bullet, and 3 to 5 of your own bullets that state no number, come with a suggested result, such as "cutting release time from 50 minutes to 15 minutes". **The numbers are Claude's estimates, not facts about you.** They stay off the resume until you act:

- **Approve** puts the result on the resume. Do this only when it is what happened.
- **Edit** lets you correct the numbers or the text first.
- **Remove**, **Not true** or **Undo** takes it away, also after you approved it.

An approved result is saved in the base resume, so later resumes use it and you approve it once. If a rewrite for a later job would lose one of its numbers, the app keeps the original bullet.

## Shape of the resume

The numbers are at the top of `app/checks.py`.

| Part | Rule |
|---|---|
| Most recent job | 6 or 7 bullets |
| The job before it | 9 or 10 bullets |
| Older jobs | 5 bullets each |
| Skills | At most 7 categories, joined from the groups of the base resume. Every technology of the job ad is in one of them. |
| Technologies of a job | At most 15, those the job ad asks for and the bullets name first. Fewer when the base resume names fewer. |
| Summary | A general professional profile of 3 to 4 sentences without metrics. Years of experience may stay. |

A job has fewer bullets when there are not enough, or after you remove drafted ones. When an older job has fewer than 5 in the chosen base resume, the app also uses the bullets that your other base resumes have for the same company, unless they name something the chosen resume does not.

## Job ads in another language

The resume stays in its own language. The job's words are translated before they are compared, and the page says so next to the score: an employer who searches in the language of the ad finds fewer of them.

## Headline

The headline names your own title, then the role, then the main technologies of the job: "Senior Software Engineer | Senior AI Engineer | Python, FastAPI, AWS". When the job's title is only "Software Engineer", the role is the kind of engineer that the ad describes, such as "Backend Engineer". A level that you never held, such as "Staff", is left out. With the switch above off, the job's title is used only when your resume supports it.

## History

**History** lists every tailored resume with its role, company, date, base resume, scores, tokens, cost and what token reuse saved. You can search it by role or company and open each resume.

It is kept in one database table, `tailorings`, with one row per resume. The app creates the table and adds the resumes made before it existed. Without `DATABASE_URL` the database is a SQLite file, `data/history.db`. To use [Supabase](https://supabase.com):

1. In your Supabase project, choose **Connect** at the top, then **Session pooler**, and copy the address. The direct address does not work from Render, because it needs IPv6.
2. Replace `[YOUR-PASSWORD]`, with its brackets, by the database password. Write special characters in it as codes: `%23` for `#`, `%40` for `@`, `%26` for `&`. If you do not have the password, reset it in the same window.
3. Set the result as `DATABASE_URL` in `.env`, and in the **Environment** page on Render. Restart, then open **History**.

Copies of the app that use the same address share one history. The resumes themselves, base resumes and the dashboard's call log stay in `data/`, so a resume opens only on the copy that made it. Row level security is on, without a policy, so Supabase's public API cannot read the table. If the database cannot be reached, resumes are still made and the history adds them later. Supabase pauses free projects after a week without use.

## Tokens

Each result shows the tokens and the cost of each Claude call. The **Dashboard** shows resumes, tokens, money and average scores by day and by month, in your browser's time zone. It counts every Claude call that answered, also for reading a PDF or when no resume came out of it. The calls are saved in `data/usage.jsonl`.

The costs come from the price table in `app/prices.py`. Update it when Anthropic's prices change. Jev costs far less than a cent per job and is not counted.

The prompt and the base resume are reused at a lower price for 5 minutes, so tailoring to several jobs in a row costs less. Adding a base resume uses Claude once.

## Base resumes

Each base resume is one JSON file in `data/base_resumes/`, and that file is what the app uses. Edit it to change a skill or a bullet: the next resume uses the change, with no restart and no Claude call. To add a resume from a PDF, upload it on the page, which creates the JSON. A PDF copied into the folder is not read.

## Where things are

| Path | What it holds |
|---|---|
| `prompts/tailoring.md` | The tailoring prompt. Edits apply to the next resume. |
| `app/selector.py` | The Jev call |
| `app/writer.py` | The Claude calls |
| `app/prices.py` | What each Claude model costs |
| `app/login.py` | Sign-in with the app's password. It is off until `APP_PASSWORD` is set. |
| `app/static/` | The pages |
| `app/ats.py` | Keyword matching, the headline and the ATS score |
| `app/checks.py` | The match check and the truth check |
| `app/resume.html`, `app/pdf.py` | The resume layout and PDF |
| `Dockerfile`, `render.yaml` | Hosting on Render |
| `app/store.py` | Saved files |
| `app/history.py` | The history database |
| `data/` | Base resumes, results and the history. Personal data, never committed. |

## Put it on Render

`render.yaml` describes a paid web service with a 1 GB disk for the resumes and results.

1. In the Render dashboard, choose **New > Blueprint** and pick this repository. Enter the two API keys when it asks.
2. When the service is live, copy `APP_PASSWORD` from its **Environment** page. Open the address and sign in with it.
3. On **Base resumes**, add each JSON file from your own `data/base_resumes/`. They are not in the repository.

The copy on Render and the one on your computer do not share resumes or results.

## One user only

There is one password and no accounts: anyone who has the password sees every resume. Without a password the app only answers on this computer, and it refuses to start online. Before other people use it, add accounts, separate storage for each user, a way to delete results, and usage limits.

The truth check catches new numbers and technology names. It can't catch every exaggeration, so read each resume before you send it.

## Test

```sh
uv run pytest
uv run ruff check .
```

One test needs a Postgres that may be emptied, on `localhost`. Give its address in `TEST_DATABASE_URL`, or the test is skipped.
