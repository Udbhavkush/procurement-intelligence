import argparse

from .db import make_engine
from .ingest.records import STEPS


def main() -> None:
    parser = argparse.ArgumentParser(prog="procurement")
    commands = parser.add_subparsers(dest="command", required=True)
    ingest = commands.add_parser("ingest", help="load structured records")
    ingest.add_argument("step", choices=[*STEPS, "all"])
    args = parser.parse_args()

    engine = make_engine()
    for step in STEPS if args.step == "all" else [args.step]:
        STEPS[step](engine)
        print(f"{step}: done")
