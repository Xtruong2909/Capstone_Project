"""Run the same April experiment as the web application, without a database."""
import argparse
import sys
from pathlib import Path

from summarize import summarize

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "BE"))
from app.services.mayfly.pipeline import run  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path, default=ROOT.parent / "MnDOT_Mayfly/processed/mayfly_201604_with_coordinates/sessions")
    args = parser.parse_args()
    source = {
        path.stem.removesuffix("_with_coordinates").removeprefix("mndot_mayfly_i94_wb_"): path
        for path in args.source.glob("mndot_mayfly_i94_wb_2016-04-*_with_coordinates.csv")
    }
    run(source, ROOT, lambda step, message, _: print(f"{step}/10: {message}", flush=True))
    summarize()


if __name__ == "__main__":
    main()
