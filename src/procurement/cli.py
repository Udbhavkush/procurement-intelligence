import argparse
import os
import signal
import sys

from .db import make_engine

SERVICE_PORT = "8001"
API_PORT = "8000"


def main() -> None:
    parser = argparse.ArgumentParser(prog="procurement")
    commands = parser.add_subparsers(dest="command", required=True)

    # The steps load PyTorch only when they run, which keeps it apart from LightGBM.
    from .ingest.records import STEPS as RECORD_STEPS
    from .plans.load import STEPS as PLAN_STEPS
    from .reports.load import STEPS as REPORT_STEPS

    groups = {"records": RECORD_STEPS, "reports": REPORT_STEPS, "plans": PLAN_STEPS}
    for group, steps in groups.items():
        command = commands.add_parser(group, help=f"load {group}")
        command.add_argument("step", choices=[*steps, "all"])
    model = commands.add_parser("model", help="train or serve the tender duration model")
    model.add_argument("step", choices=["train", "serve", "dashboard"])
    commands.add_parser("api", help="serve the main API")
    airflow = commands.add_parser("airflow", help="run the scheduler, or any Airflow command")
    airflow.add_argument("arguments", nargs=argparse.REMAINDER, help="default: standalone")
    ask = commands.add_parser("ask", help="answer a question from the reports")
    ask.add_argument("question")
    ask.add_argument("--country", help="two-letter code of the country to favour")
    commands.add_parser("evaluate", help="score answers on the test questions")
    args = parser.parse_args()

    # Airflow stops a task with this signal. Exiting normally lets the run be recorded as failed.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))

    if args.command == "model":
        run_model(args.step)
        return
    if args.command == "airflow":
        from .scheduler import run_airflow

        run_airflow(args.arguments or ["standalone"])
    if args.command == "api":
        serve("procurement.api:app", API_PORT)
    if args.command == "ask":
        answer(args.question, args.country)
        return
    if args.command == "evaluate":
        from .answers.evaluate import evaluate

        for name, value in evaluate(make_engine()).items():
            print(f"{name}: {value:.2f}")
        return
    steps = groups[args.command]
    engine = make_engine()
    for step in steps if args.step == "all" else [args.step]:
        steps[step](engine)
        print(f"{step}: done")


def run_model(step: str) -> None:
    if step == "train":
        from .predict.train import train

        train(make_engine())
        print("train: done")
    elif step == "dashboard":
        from .predict.registry import open_dashboard

        open_dashboard()
    else:
        serve("procurement.predict.service:app", SERVICE_PORT)


def serve(app: str, port: str) -> None:
    """Replace this process with a web server."""
    os.execv(sys.executable, [sys.executable, "-m", "uvicorn", app, "--port", port])


def answer(question: str, country: str | None) -> None:
    from .answers.graph import build_graph, run_to_end
    from .answers.search import Filters

    state = run_to_end(build_graph(make_engine()), question, Filters(country_code=country))
    if state["status"] != "ok":
        print("Not enough evidence in the reports to answer this.")
    sources = {e.passage_id: e for e in state["evidence"]}
    for claim in state["claims"]:
        print(f"\n[{claim.kind}] {claim.text}")
        for source in (sources[i] for i in claim.passage_ids):
            print(f"    {source.title}, page {source.page_start or 'unknown'}: {source.pdf_url}")
