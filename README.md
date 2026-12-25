# Procurement Intelligence

Decision support for public procurement, built on World Bank open data. The focus is health
procurement in Ethiopia, Kenya, Rwanda, Tanzania and Uganda.

**Status:** the structured records pipeline works. Report search, predictions, the API and the
web interface are not built yet.

## Run it

You need [uv](https://docs.astral.sh/uv/), Docker and Docker Compose.

```sh
cp .env.example .env              # then set your own password
docker-compose up -d --wait       # PostgreSQL with pgvector, on port 5433
uv run alembic upgrade head       # create the tables
uv run procurement ingest all     # load the records, about a minute
uv run pytest                     # tests use their own database
```

On macOS with Colima, start it first and select it:

```sh
colima start --profile procurement --activate=false --cpu 2 --memory 3 --disk 20
export DOCKER_CONTEXT=colima-procurement
```

Airflow runs the same steps daily, from its own environment:

```sh
cd airflow
export AIRFLOW_HOME=$PWD AIRFLOW__CORE__LOAD_EXAMPLES=False
uv run airflow standalone         # then enable records_daily at localhost:8080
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

Contracts cover the five focus countries in every sector, plus health projects worldwide.

- **Tender links:** a tender and a contract match when they share a project ID and a reference
  number, ignoring case and punctuation.
- **Durations:** `tender.duration_status` says whether the time from notice to signing is
  believable. Only `usable` rows should train a model.
- **Personal data:** officials' contact fields are never requested from the notices API.
- **Failed downloads:** a snapshot that shrinks by more than 5% is refused, so existing data
  stays in place. `ingest_run` records every run and any error.
