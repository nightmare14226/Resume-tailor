# Resume Tailor

Paste a job description and get a tailored resume PDF.

1. **Jev** reads the job description and picks the best base resume. With one base resume this step is skipped, and you can always choose the resume yourself.
2. **Claude** gets that resume, the job description and [the tailoring prompt](prompts/tailoring.md), and returns the new wording as JSON. To save tokens, it only writes the bullets it changes. In the two most recent jobs, bullets about leading, architecture and mentoring always stay.
3. **The match check** keeps at least 90% of the skills, puts the ones the job asks for first, adds the job's own word next to a skill that proves it ("Java (JVM)"), and brings back any work that proves a technology the job asks for. It then shows how many of them the resume covers.
4. **The truth check** puts the original text back wherever the new wording adds a number or technology that the resume doesn't support. Employers, titles, dates and contact details always come from the base resume.
5. **The PDF generator** turns the JSON into an A4 PDF. The file is named after the person and the company, such as `Ada-Example-Fabrikam.pdf`. If the job ad does not name the company, it is just the person's name.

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

## ATS score

Applicant tracking systems (ATS) search for literal words. The score is an estimate: 70% for the job's keywords found word for word (technologies count double), 15% for the job title in the headline and 15% for having every standard section. It is shown for the base resume and the tailored one. Keywords that the resume does not show are listed as missing.

The score comes from code, so it uses no tokens.

## Role match

Claude Haiku 5.5 rates from 0 to 100 how well the candidate's past work fits the job: the kind of work, the seniority and the main requirements, in equal parts. It reads the summary and the jobs, not the skills list, because the skills list copies the job's words. It costs about $0.0005 per resume, and the same resume can score a few points higher or lower each time. If it fails, the resume is still made.

## Skills you have but did not list

Keep **Include the skills each job asks for** on for a base resume when you have the skills that your jobs ask for, even if the resume does not list them all. The app then adds them to the skills list in the job's own words, never to a bullet, because it does not know in which job you used them. The page lists what it added. **Not mine** removes a skill, without using Claude, and saves it in `not_my_skills` so that it is never added again.

It is on for every base resume until you turn it off under **Base resumes**. In the JSON file it is `adds_job_skills`. Turn it off for someone who has not said that they have those skills.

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
| `app/ats.py` | Keyword matching, the headline and the ATS score. The word tables at the top are safe to extend. |
| `app/checks.py` | The match check and the truth check |
| `app/resume.html`, `app/pdf.py` | The resume layout and PDF |
| `Dockerfile`, `render.yaml` | Hosting on Render |
| `data/` | Base resumes and results. Personal data, never committed. |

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
