"""Background runner for PDF article import jobs."""

import logging
import signal

from threading import Event

from . import pdf_import_repository as repository
from .pdf_import_worker import process_import
from .pdf_import_gc import run_cleanup


logger = logging.getLogger(__name__)

POLL_INTERVAL = 2
ERROR_INTERVAL = 10


def run_iteration():

    repository.expire_stale_imports()

    try:
        cleanup = run_cleanup()

        if any(cleanup.values()):
            logger.info("PDF cleanup: %s", cleanup)

    except Exception:
        logger.warning("PDF cleanup deferred")


    job = repository.claim_next_import()

    if job is None:
        return "idle"

    return process_import(job)


def run_worker(
    stop_event,
    *,
    poll_interval=POLL_INTERVAL,
    error_interval=ERROR_INTERVAL,
):

    if poll_interval <= 0 or error_interval <= 0:
        raise ValueError("Invalid worker interval")

    logger.info("PDF import worker started")

    while not stop_event.is_set():

        try:

            outcome = run_iteration()

            if outcome == "idle":

                stop_event.wait(poll_interval)

            elif outcome in (
                "ready",
                "failed",
                "lease_lost",
                "deferred",
            ):

                logger.info(
                    "PDF import outcome: %s",
                    outcome,
                )

                if outcome == "deferred":
                    stop_event.wait(error_interval)

            else:

                raise RuntimeError(
                    "Unknown worker outcome"
                )

        except Exception:

            logger.warning(
                "PDF worker iteration failed; retry deferred"
            )

            stop_event.wait(error_interval)

    logger.info("PDF import worker stopped")


def main():

    logging.basicConfig(
        level=logging.INFO,
        format=(
            "%(asctime)s %(levelname)s "
            "%(name)s: %(message)s"
        ),
    )

    stop_event = Event()

    def request_stop(signum, frame):
        stop_event.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    run_worker(stop_event)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
