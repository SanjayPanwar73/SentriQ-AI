"""Poll workflow schedules and pending email alerts."""
import logging
import time

from . import main  # noqa: F401 -- register all mapped tables
from .automation import tick
from .config import validate_settings
from .run_alerts import deliver_run_alerts

if __name__ == "__main__":
    validate_settings()
    while True:
        try:
            tick()
        except Exception:
            logging.exception("Schedule polling failed")
        try:
            deliver_run_alerts()
        except Exception:
            logging.exception("Run alert polling failed")
        time.sleep(30)
