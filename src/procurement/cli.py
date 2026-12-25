import argparse

from .db import make_engine
from .ingest.records import STEPS as RECORD_STEPS
from .reports.load import STEPS as REPORT_STEPS

GROUPS = {"records": RECORD_STEPS, "reports": REPORT_STEPS}


def main() -> None:
    parser = argparse.ArgumentParser(prog="procurement")
    commands = parser.add_subparsers(dest="command", required=True)
    for group, steps in GROUPS.items():
        command = commands.add_parser(group, help=f"load {group}")
        command.add_argument("step", choices=[*steps, "all"])
    args = parser.parse_args()

    engine = make_engine()
    steps = GROUPS[args.command]
    for step in steps if args.step == "all" else [args.step]:
        steps[step](engine)
        print(f"{step}: done")
