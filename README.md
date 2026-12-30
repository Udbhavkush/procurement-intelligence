# Procurement Intelligence

Plan a public tender using what happened to similar ones before.

Describe what you want to buy, and the app shows:

- **How long it is likely to take**, as an estimate with a realistic range
- **What went wrong before**, and the lessons, with a link to the source of every point
- **Similar past contracts**, with their suppliers, methods and values
- **How your draft compares**: the time for bidders, the size, and how often such purchases are canceled

It also shows **early warnings** for each project, such as contracts that are late or cost more than planned.

It uses World Bank open data on health projects in Ethiopia, Kenya, Rwanda, Tanzania and Uganda,
plus lessons from health projects across Sub-Saharan Africa. Everything runs on your own computer,
including the language model.

![Planning a tender: a duration estimate with its range, then cited risks and lessons](docs/images/plan.png)

Click any citation to read the exact passage behind it:

![The source passage behind a claim, with the text around it](docs/images/source.png)

Each project page starts with early warnings, and every one names the purchases behind it:

![Early warnings for a project, with the purchases behind them](docs/images/warnings.png)

## How it works

```mermaid
flowchart TD
    A[World Bank records<br/>projects, contracts, notices, ratings, plans] --> C[Airflow pipelines<br/>clean, match, split, embed]
    B[World Bank reports<br/>progress, completion, reviews] --> C
    C --> D[(PostgreSQL + pgvector)]
    D --> E[Prediction service<br/>LightGBM + MLflow]
    D --> F[Answer workflow<br/>LangGraph + Qwen3]
    D --> H[Tender check and early warnings]
    E --> G[FastAPI and Next.js web app]
    F --> G
    H --> G
```

1. **Collect.** Airflow downloads new records and reports on a schedule.
2. **Connect.** Tenders are matched to signed contracts, and contracts to relevant report passages.
3. **Predict.** A model trained on past tenders estimates the time from notice to signed contract.
4. **Explain.** A language model writes short claims from the reports. Code then checks each claim
   against its source and removes any that fail.
5. **Compare and warn.** Procurement plans show what was planned, delayed, over its estimate or canceled.
6. **Learn.** Users rate answers. Once a person approves a note, it appears beside similar answers.

If there isn't enough evidence, the app says so instead of guessing.

## How well it works

| Test | Result |
|---|---|
| Typical error in tender duration | 44 days, against 59 for a simple baseline |
| Tenders that fell inside the predicted range | 80%, as intended |
| Known source cited in the answer | 13 of 16 questions |
| Unanswerable questions declined | 8 of 8 |
| Signing date in a plan is within 30 days of the contract record | 98% of 13,239 purchases |

The duration test used 1,101 tenders that the model had not seen. Only 18 of them were health
tenders in the five countries, so accuracy there is less certain.

## Set it up

**You need:** [uv](https://docs.astral.sh/uv/), Docker with Docker Compose, Node 26, and
[Ollama](https://ollama.com/). It was built on a MacBook Pro M2 with 16 GB of memory. Allow about
20 GB of free disk space and two hours, mostly waiting for downloads.

**1. Install the packages and the language model**

```sh
uv sync
ollama pull qwen3:8b
(cd web && npm install)
```

**2. Start the database**

```sh
cp .env.example .env              # then open .env and choose a password
docker-compose up -d --wait
uv run alembic upgrade head       # create the tables
```

<details>
<summary>Using Colima instead of Docker Desktop on a Mac?</summary>

Run this before `docker-compose`:

```sh
colima start --profile procurement --activate=false --cpu 2 --memory 3 --disk 20
export DOCKER_CONTEXT=colima-procurement
```

</details>

**3. Load the data and train the model**

```sh
uv run procurement records all    # about a minute
uv run procurement reports all    # over an hour the first time
uv run procurement plans all      # about 15 minutes the first time
uv run procurement model train    # under a minute
```

## Run it

Make sure Ollama and the database are running. Then start each of these in its own terminal:

```sh
uv run procurement model serve            # predictions
uv run procurement api                    # main API
cd web && npm run build && npm start      # web app
```

Open <http://localhost:3000>.

| Address | What it is | Started by |
|---|---|---|
| [localhost:3000](http://localhost:3000) | Web app | `npm start` |
| [localhost:8000/docs](http://localhost:8000/docs) | Main API | `uv run procurement api` |
| [localhost:8001/docs](http://localhost:8001/docs) | Prediction service | `uv run procurement model serve` |
| [localhost:5001](http://localhost:5001) | MLflow: model versions and test results | `uv run procurement model dashboard` |
| [localhost:8080](http://localhost:8080) | Airflow: scheduled updates | `uv run procurement airflow` |

The last two are optional.

## Keep it up to date

Start Airflow, then enable the four pipelines once, in this order:

```sh
uv run procurement airflow                               # keep this running
uv run procurement airflow dags unpause records_daily    # in another terminal
uv run procurement airflow dags unpause plans_weekly
uv run procurement airflow dags unpause reports_weekly
uv run procurement airflow dags unpause model_monthly
```

Sign in as `admin`. The password is in `airflow/simple_auth_manager_passwords.json.generated`.

## Find your way around

| Folder | Contents |
|---|---|
| [src/procurement/ingest](src/procurement/ingest) | Downloads and cleans World Bank records |
| [src/procurement/reports](src/procurement/reports) | Reads reports, splits them and links them to contracts |
| [src/procurement/plans](src/procurement/plans) | Reads procurement plans, finds early warnings and checks drafts |
| [src/procurement/predict](src/procurement/predict) | Trains, tests and serves the duration model |
| [src/procurement/answers](src/procurement/answers) | Searches reports, writes answers, checks claims and stores feedback |
| [web](web) | Next.js web app |
| [airflow/dags](airflow/dags) | Scheduled pipelines |
| [migrations](migrations) | Database tables |
| [evaluation](evaluation) | Test questions for scoring answers |

Run the tests with `uv run pytest`. They use their own database, so your data is safe.

## Known limits

- It shows how often similar purchases were canceled, but does not predict it for yours. A model was
  tested and did no better than the usual rate.
- It does not predict contract changes, because public data does not record them.
- Plans show how things stood when they were published. Many are never updated, so check a warning first.
- About 5% of plans could not be read, because of old layouts, merged files or failed downloads.
- 113 reports could not be downloaded from the World Bank's server, so answers can't use them.
- Only English reports published since 2010 are included.
- There are no user accounts, so run it only on your own computer.

Estimates and answers support a decision. They don't replace a procurement specialist's review.

For the data sources, model design and checks in detail, see [How it works](docs/how-it-works.md).
