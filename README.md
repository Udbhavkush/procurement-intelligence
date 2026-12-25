# Procurement Intelligence

Decision support for public procurement, built on World Bank open data. The focus is health
procurement in Ethiopia, Kenya, Rwanda, Tanzania and Uganda.

**Status:** the records and report pipelines work. Question answering, predictions, the API and
the web interface are not built yet.

## Run it

You need [uv](https://docs.astral.sh/uv/), Docker and Docker Compose.

```sh
cp .env.example .env              # then set your own password
docker-compose up -d --wait       # PostgreSQL with pgvector, on port 5433
uv run alembic upgrade head       # create the tables
uv run procurement records all    # load the records, about a minute
uv run procurement reports all    # load the reports, over an hour the first time
uv run pytest                     # tests use their own database
```

On macOS with Colima, start it first and select it:

```sh
colima start --profile procurement --activate=false --cpu 2 --memory 3 --disk 20
export DOCKER_CONTEXT=colima-procurement
```

Airflow refreshes records daily and reports weekly, from its own environment:

```sh
cd airflow
export AIRFLOW_HOME=$PWD AIRFLOW__CORE__LOAD_EXAMPLES=False
uv run airflow standalone         # then enable both pipelines at localhost:8080
```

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
  citation can open the right page. Lists of staff names are left out.
- **Ratings:** progress ratings and each project's rating of itself are read from the reports.
  They can then be compared with the independent ratings.
- **Evidence links:** reports rarely name a contract, so these links are inferred. Embeddings
  suggest candidates and a reranker keeps only the relevant ones, so some contracts have none.
  Each link stores its method, relevance, time gap and confidence. The weights were chosen by hand and have not
  been checked against human judgement; see `src/procurement/reports/links.py`.
