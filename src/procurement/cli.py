import argparse
import os
import sys

from .db import make_engine

SERVICE_PORT = "8001"


def main() -> None:
    parser = argparse.ArgumentParser(prog="procurement")
    commands = parser.add_subparsers(dest="command", required=True)

    # The steps load PyTorch only when they run, which keeps it apart from LightGBM.
    from .ingest.records import STEPS as RECORD_STEPS
    from .reports.load import STEPS as REPORT_STEPS

    groups = {"records": RECORD_STEPS, "reports": REPORT_STEPS}
    for group, steps in groups.items():
        command = commands.add_parser(group, help=f"load {group}")
        command.add_argument("step", choices=[*steps, "all"])
    model = commands.add_parser("model", help="train or serve the tender duration model")
    model.add_argument("step", choices=["train", "serve", "dashboard"])
    args = parser.parse_args()

    if args.command == "model":
        run_model(args.step)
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
        app = "procurement.predict.service:app"
        arguments = [sys.executable, "-m", "uvicorn", app, "--port", SERVICE_PORT]
        os.execv(sys.executable, arguments)
