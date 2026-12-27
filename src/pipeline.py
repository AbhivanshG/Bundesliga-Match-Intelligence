"""One-command pipeline.

    python -m src.pipeline --mode incremental      # only new or changed data
    python -m src.pipeline --mode full              # reload every raw file
    python -m src.pipeline --mode full --offline    # rebuild from raw files, no API calls

Order: schema -> extract -> transform+load -> official-table validation
       -> data-quality checks -> mart refresh (Elo, simulations).
Every step is logged in etl_run_log and retried up to 3 times. If a data-quality
rule with severity ERROR fails, the pipeline stops before the mart refresh.
"""
import argparse
import sys

from sqlalchemy import text

from src.config import get_engine
from src.extract.extract import extract_all
from src.load.loader import create_schema, load_seasons, load_validation, table_counts
from src.quality.rules import run_checks
from src.runlog import logged_step
from src.utils import DataQualityError, retry


def run_step(engine, name, func, attempts=3):
    """Run one pipeline step with logging in etl_run_log and automatic retries."""
    print(f"\n== {name} ==")

    def attempt():
        with logged_step(engine, name) as info:
            return func(info)

    return retry(attempt, attempts=attempts, delay=2.0,
                 no_retry=(DataQualityError,), label=name)


def quality_step(engine, info):
    """Run the data-quality rules; raise if an ERROR rule fails."""
    results = run_checks(engine, info["run_id"])
    for r in results:
        status = "PASS" if r.passed else "FAIL"
        print(f"  [{status}] {r.severity:5} {r.rule_name:45} failing rows: {r.failed_rows}")
    info["rows_loaded"] = len(results)
    errors = [r.rule_name for r in results if r.severity == "ERROR" and not r.passed]
    if errors:
        raise DataQualityError("ERROR rules failed: " + ", ".join(errors))


def refresh_marts(engine, info):
    """Update Elo ratings and the simulations for the latest matchday.

    Each model module is optional, so the pipeline also runs before they exist.
    """
    rows = 0
    try:
        from src.models.elo import update_elo
    except ImportError:
        print("  (Elo module not built yet - skipped)")
    else:
        elo_rows = update_elo(engine)
        rows += elo_rows
        print(f"  elo rows: {elo_rows}")
    try:
        from src.models.simulate import simulate_latest
    except ImportError:
        print("  (simulation module not built yet - skipped)")
    else:
        sim_rows = simulate_latest(engine)
        rows += sim_rows
        print(f"  simulation rows: {sim_rows}")
    info["rows_loaded"] = rows


def print_summary(engine):
    """Print table row counts and the latest log entries (screenshot material)."""
    print("\n== row counts ==")
    for table, n in table_counts(engine).items():
        print(f"  {table:18} {n:>8}")
    with engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT run_id, pipeline_step, status, rows_extracted, rows_loaded "
            "FROM etl_run_log ORDER BY run_id DESC LIMIT 6"
        )).fetchall()
    print("\n== latest etl_run_log rows ==")
    for r in reversed(rows):
        print(f"  {r.run_id:>5} {r.pipeline_step:16} {r.status:8} "
              f"extracted={r.rows_extracted} loaded={r.rows_loaded}")


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description="Bundesliga Match Intelligence pipeline")
    parser.add_argument("--mode", choices=["full", "incremental"], default="incremental")
    parser.add_argument("--offline", action="store_true",
                        help="never call the API; rebuild the database from data/raw files")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    engine = get_engine()
    print(f"Pipeline start: mode={args.mode} offline={args.offline}")
    try:
        create_schema(engine)
        targets = run_step(engine, "extract",
                           lambda info: extract_all(args.mode, info, args.offline))
        run_step(engine, "transform_load", lambda info: load_seasons(engine, targets, info))
        run_step(engine, "load_validation", lambda info: load_validation(engine, info))
        run_step(engine, "quality_checks", lambda info: quality_step(engine, info),
                 attempts=1)
        run_step(engine, "refresh_marts", lambda info: refresh_marts(engine, info))
    except DataQualityError as exc:
        print(f"\nSTOPPED by data-quality check: {exc}")
        print("Mart tables were NOT refreshed. Details are in the dq_results table.")
        print_summary(engine)
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"\nPipeline FAILED: {exc}")
        return 1
    print_summary(engine)
    print("\nPipeline finished OK.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
