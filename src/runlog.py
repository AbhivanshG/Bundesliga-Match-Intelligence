"""Run log: every pipeline step writes one row to etl_run_log."""
from contextlib import contextmanager

from sqlalchemy import text


@contextmanager
def logged_step(engine, step_name):
    """Log the start and the end (SUCCESS or FAILED) of one pipeline step.

    Yields an `info` dict. The step fills in rows_extracted, rows_loaded and
    watermark, and they are saved when the step ends.
    """
    with engine.begin() as conn:
        run_id = conn.execute(
            text(
                "INSERT INTO etl_run_log (pipeline_step, status) "
                "VALUES (:step, 'RUNNING') RETURNING run_id"
            ),
            {"step": step_name},
        ).scalar_one()
    info = {"run_id": run_id, "rows_extracted": None, "rows_loaded": None, "watermark": None}
    try:
        yield info
    except Exception as exc:
        _finish(engine, info, "FAILED", str(exc))
        raise
    else:
        _finish(engine, info, "SUCCESS", None)


def _finish(engine, info, status, error):
    """Close the log row of a step."""
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                UPDATE etl_run_log
                SET finished_at = now(), status = :status,
                    rows_extracted = :rows_extracted, rows_loaded = :rows_loaded,
                    watermark = :watermark, error_message = :error
                WHERE run_id = :run_id
                """
            ),
            {
                "status": status,
                "rows_extracted": info["rows_extracted"],
                "rows_loaded": info["rows_loaded"],
                "watermark": info["watermark"],
                "error": error[:2000] if error else None,
                "run_id": info["run_id"],
            },
        )
