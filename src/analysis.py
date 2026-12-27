"""Run SQL tasks 13-17 and the Task 18 EXPLAIN ANALYZE comparison.

    python -m src.analysis tasks      # run tasks 13-17, print results, save CSV files
    python -m src.analysis explain    # Task 18: timings before / after the indexes

The queries live in sql/03b_tasks_13_to_18.sql (one source of truth); each task starts
with a marker line "-- @task <id>: <title>".
"""
import csv
import re
import statistics
import sys

from src.config import ROOT, SQL_DIR, get_engine

RESULTS_DIR = ROOT / "docs" / "results"
TASK_FILE = SQL_DIR / "03b_tasks_13_to_18.sql"
INDEX_FILE = SQL_DIR / "02_indexes.sql"
MARKER = re.compile(r"^-- @task (\S+):\s*(.*)$")
RUNNABLE_TASKS = ["13", "14", "14b", "15", "15b", "16", "17"]
EXPLAIN_RUNS = 5


def load_tasks(path=TASK_FILE):
    """Read the SQL file and return {task_id: (title, sql)}."""
    tasks, current = {}, None
    for line in path.read_text(encoding="utf-8").splitlines():
        marker = MARKER.match(line)
        if marker:
            current = marker.group(1)
            tasks[current] = [marker.group(2), []]
        elif current is not None:
            tasks[current][1].append(line)
    return {task_id: (title, "\n".join(lines).strip()) for task_id, (title, lines) in tasks.items()}


def run_query(conn, sql):
    """Run one query; return (column names, rows)."""
    result = conn.exec_driver_sql(sql)
    return list(result.keys()), result.fetchall()


def format_table(columns, rows, limit=20):
    """Plain-text table for the terminal."""
    shown = [[str(v) for v in row] for row in rows[:limit]]
    widths = [max(len(str(c)), *(len(r[i]) for r in shown)) if shown else len(str(c))
              for i, c in enumerate(columns)]
    lines = ["  ".join(str(c).ljust(w) for c, w in zip(columns, widths)),
             "  ".join("-" * w for w in widths)]
    lines += ["  ".join(v.ljust(w) for v, w in zip(row, widths)) for row in shown]
    if len(rows) > limit:
        lines.append(f"... {len(rows) - limit} more rows")
    return "\n".join(lines)


def run_tasks(engine):
    """Run tasks 13-17, print each result and save it as docs/results/task_<id>.csv."""
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    tasks = load_tasks()
    with engine.connect() as conn:
        for task_id in RUNNABLE_TASKS:
            title, sql = tasks[task_id]
            columns, rows = run_query(conn, sql)
            print(f"\n=== Task {task_id}: {title} ({len(rows)} rows) ===")
            print(format_table(columns, rows))
            with open(RESULTS_DIR / f"task_{task_id}.csv", "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(columns)
                writer.writerows(rows)
    print(f"\nCSV files saved in {RESULTS_DIR}")


def index_names():
    """Names of the indexes created by sql/02_indexes.sql."""
    return re.findall(r"CREATE INDEX IF NOT EXISTS (\w+)", INDEX_FILE.read_text(encoding="utf-8"))


def time_query(conn, sql, runs=EXPLAIN_RUNS):
    """EXPLAIN (ANALYZE, BUFFERS) the query several times. Returns (times in ms, last plan)."""
    statement = "EXPLAIN (ANALYZE, BUFFERS) " + sql.rstrip().rstrip(";")
    times, plan = [], ""
    for _ in range(runs):
        plan = "\n".join(row[0] for row in conn.exec_driver_sql(statement).fetchall())
        times.append(float(re.search(r"Execution Time: ([\d.]+) ms", plan).group(1)))
    return times, plan


def scan_summary(plan):
    """The scan node types used in a plan, for a one-line comparison."""
    scans = re.findall(r"(Seq Scan|Index Only Scan|Index Scan|Bitmap Index Scan|Bitmap Heap Scan)"
                       r" (?:using \w+ )?on (\w+)", plan)
    return sorted({f"{kind} on {table}" for kind, table in scans})


def run_explain(engine):
    """Task 18: time Task 14 without and with the indexes and save both plans."""
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    sql = load_tasks()["14"][1]
    with engine.begin() as conn:
        for name in index_names():
            conn.exec_driver_sql(f"DROP INDEX IF EXISTS {name}")
        conn.exec_driver_sql("ANALYZE fact_match")
    with engine.connect() as conn:
        before_times, before_plan = time_query(conn, sql)
    with engine.begin() as conn:
        conn.exec_driver_sql(INDEX_FILE.read_text(encoding="utf-8"))
    with engine.connect() as conn:
        after_times, after_plan = time_query(conn, sql)

    (RESULTS_DIR / "task18_explain_before.txt").write_text(before_plan, encoding="utf-8")
    (RESULTS_DIR / "task18_explain_after.txt").write_text(after_plan, encoding="utf-8")
    before, after = statistics.median(before_times), statistics.median(after_times)
    print("\n=== Task 18: EXPLAIN ANALYZE of Task 14 (rolling form of one team) ===")
    print(f"WITHOUT indexes: runs {before_times} ms -> median {before:.2f} ms")
    print("  scans:", "; ".join(scan_summary(before_plan)))
    print(f"WITH indexes:    runs {after_times} ms -> median {after:.2f} ms")
    print("  scans:", "; ".join(scan_summary(after_plan)))
    print(f"Speed-up: {before / after:.1f}x   (plans saved in {RESULTS_DIR})")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    command = argv[0] if argv else ""
    engine = get_engine()
    if command == "tasks":
        run_tasks(engine)
    elif command == "explain":
        run_explain(engine)
    else:
        print("usage: python -m src.analysis tasks | explain")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
