# Procurement Intelligence

Decision support for public procurement, built on World Bank open data. The focus is health
procurement in Ethiopia, Kenya, Rwanda, Tanzania and Uganda.

Describe a planned tender and the web app shows how long it is likely to take, risks and lessons
from past projects with the source passage behind each one, and similar contracts.

## Run it

You need [uv](https://docs.astral.sh/uv/), Docker, Docker Compose and
[Ollama](https://ollama.com/) with the `qwen3:8b` model. The web app needs Node 26 (see `.nvmrc`).

```sh
cp .env.example .env              # then set your own password
docker-compose up -d --wait       # PostgreSQL with pgvector, on port 5433
uv run alembic upgrade head       # create the tables
uv run procurement records all    # load the records, about a minute
uv run procurement reports all    # load the reports, over an hour the first time
uv run procurement model train    # train the duration model, under a minute
uv run pytest                     # tests use their own database
```

Then start the app, each command in its own terminal, and open <http://localhost:3000>:

```sh
uv run procurement model serve    # predictions, port 8001
uv run procurement api            # main API, port 8000 (docs at /docs)
cd web && npm install && npm run build && npm start
```

On macOS with Colima, start it first and select it:

```sh
colima start --profile procurement --activate=false --cpu 2 --memory 3 --disk 20
export DOCKER_CONTEXT=colima-procurement
```

## Schedule

Airflow keeps everything up to date. It has its own uv environment in `airflow/`, and its own
database on the same PostgreSQL server.

```sh
uv run procurement airflow                              # scheduler and web interface, port 8080
uv run procurement airflow dags unpause records_daily   # any Airflow command works this way
```

| Pipeline | Runs (UTC) | Does |
|---|---|---|
| `records_daily` | 01:00 | Projects, contracts, notices, tenders, ratings, governance |
| `reports_weekly` | Sunday 03:00 | New reports, passages, embeddings, evidence links |
| `model_monthly` | 1st, 05:00 | Retrains the model and publishes it if it passes its test |

- **First start:** pipelines begin paused. Enable `records_daily` first, because the others use its
  data. Enabling a pipeline runs it once straight away if a scheduled time has passed.
- **Sign-in:** the user is `admin`. Airflow writes the password to
  `airflow/simple_auth_manager_passwords.json.generated`, which git ignores.
- **Missed runs:** after the machine has been off, only the latest missed run happens.
- **Failures:** ingestion steps are retried. The web app's Model and data page shows each step's latest result.
- **New models:** the prediction service picks up a newly published model within a minute.

## Data

| Table | Source |
|---|---|
| `project` | World Bank Projects API |
| `contract`, `supplier` | Contract awards since FY2017 (DS04691, DS00005) |
| `notice` | Procurement Notices API |
| `tender` | Built from notices, then linked to contracts |
| `rating` | Independent Evaluation Group ratings (DS00053) |
| `governance` | Worldwide Governance Indicators and CPIA |
| `document`, `passage` | World Bank Documents API |
| `evidence_link` | Inferred links between contracts and report passages |

Contracts cover the five focus countries in every sector, plus health projects worldwide.

- **Tender links:** a tender and a contract match when they share a project ID and a reference
  number, ignoring case and punctuation.
- **Durations:** `tender.duration_status` says whether the time from notice to signing is
  believable. Only `usable` rows should train a model.
- **Personal data:** officials' contact fields are never requested from the notices API.
- **Failed downloads:** a snapshot that shrinks by more than 5% is refused, so existing data
  stays in place. `ingest_run` records every run and any error.

## Reports

The reports are appraisal, progress and completion reports for health projects in the focus
countries, plus completion reports and independent reviews for health projects across
Sub-Saharan Africa. Only English reports published since 2010 are used.

- **Files:** the World Bank's text version is used when it exists. Otherwise Docling reads the
  PDF. Some files are missing from the World Bank's server; those are marked `unavailable` and
  retried on each run.
- **Passages:** reports are split by section, and each passage keeps its page numbers so a
  citation can open the right page. A few text files have no page breaks; their pages are stored
  as unknown. Lists of staff names are left out.
- **Ratings:** progress ratings and each project's rating of itself are read from the reports.
  They can then be compared with the independent ratings.
- **Evidence links:** reports rarely name a contract, so these links are inferred. Embeddings
  suggest candidates and a reranker keeps only the relevant ones, so some contracts have none.
  Each link stores its method, relevance, time gap and confidence. The weights were chosen by hand and have not
  been checked against human judgement; see `src/procurement/reports/links.py`.

## Duration predictions

The model estimates the days from a tender's first notice to contract signing, as a typical
value and a range that should hold for 80% of tenders.

```sh
uv run procurement model serve       # prediction service on port 8001
uv run procurement model dashboard   # MLflow on port 5001
```

- **Inputs:** only facts known on the notice date. The contract amount is left out because it is
  not known until award.
- **Training data:** notices from the last year are left out. Only the quick ones have finished,
  so they would make tenders look faster than they are.
- **Choosing and testing:** boosted trees, a survival model and a baseline are compared on two
  past years. The winner is tested once on a later year, and is published only if it clearly
  beats the baseline and its range holds.
- **Limits:** the service declines methods with fewer than 20 finished tenders, such as direct
  selection. Few test tenders are health tenders in the focus countries, so accuracy there is
  uncertain.
- **Separate process:** LightGBM and PyTorch crash when loaded together on macOS, so predictions
  run apart from search.

## Answers from reports

```sh
uv run procurement ask "What delays medical equipment procurement?" --country KE
uv run procurement evaluate          # score answers on the test questions
```

A LangGraph workflow searches by meaning and by keyword, then reranks the results. If the evidence
is weak, it rewrites the question and searches once more, then declines if that fails. Otherwise
Qwen3 8B, running locally in Ollama, writes short claims with citations.

**Every claim is checked, and claims that fail are removed:**

1. It cites passages that were actually found.
2. Its numbers, names and acronyms appear in those passages.
3. A separate model judges that the passages state it.

These checks reduce errors but cannot rule them out, so each claim links to its source page.

**When evaluators disagree** about a project, all ratings are kept and the most independent one is
listed first: full evaluation, independent review, the project's own completion report, then the
last progress report.

The test questions are in `evaluation/questions.json`: 16 with a known source and 8 that should be
declined. Results are recorded in MLflow. The questions were written from passages already in the
collection, so real questions may be harder.

## Web app

`web/` is a Next.js app. The browser talks only to it, and it passes `/api` calls on to FastAPI.
Set `API_URL` when building and running if the API is not on port 8000.

| Page | Shows |
|---|---|
| Plan a tender | Duration estimate, risks and lessons, similar contracts |
| Ask the reports | A cited answer to any question, or "not enough evidence" |
| Projects | Ratings over time, disagreements between evaluators, contracts, linked passages |
| Model and data | Model accuracy against the baseline, data coverage, last refresh |

Answers are written one at a time, because the language model runs on this machine.
