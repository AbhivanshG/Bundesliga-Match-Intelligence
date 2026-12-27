"""Small shared helpers: a retry wrapper and the data-quality exception."""
import time


class DataQualityError(Exception):
    """Raised when a data-quality rule with severity ERROR fails."""


def retry(func, attempts=3, delay=2.0, no_retry=(), label="step"):
    """Call func(); on failure wait and try again, up to `attempts` times.

    Exceptions listed in `no_retry` are raised immediately (for example a
    failed data-quality rule must not be retried).
    """
    for attempt in range(1, attempts + 1):
        try:
            return func()
        except no_retry:
            raise
        except Exception as exc:  # noqa: BLE001 - we log and retry any failure
            if attempt == attempts:
                raise
            wait = delay * attempt
            print(f"[retry] {label} failed (attempt {attempt}/{attempts}): {exc}")
            print(f"[retry] waiting {wait:.0f}s before trying again ...")
            time.sleep(wait)
