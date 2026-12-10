"""Controlled execution of the PDF conversion subprocess."""

import math
import os
import signal
import subprocess
import sys

from pathlib import Path
from time import monotonic

from .pdf_import_repository import (
    MAX_PROCESSING_SECONDS,
    WORKER_ERROR_CODES,
)


class PDFProcessError(Exception):

    def __init__(self, code):
        self.code = code
        super().__init__(code)


def conversion_environment():

    allowed = (
        "PATH",
        "LANG",
        "LC_ALL",
        "TZ",
    )

    environment = {
        key: os.environ[key]
        for key in allowed
        if key in os.environ
    }

    environment.update({
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONUNBUFFERED": "1",
        "OMP_THREAD_LIMIT": "1",
    })

    return environment


def terminate_process_group(process):

    try:
        os.killpg(
            process.pid,
            signal.SIGKILL,
        )
    except ProcessLookupError:
        pass

    process.wait(timeout=10)


def run_controlled_process(
    command,
    *,
    timeout=MAX_PROCESSING_SECONDS,
    lease_check=None,
    cwd=None,
):

    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not math.isfinite(timeout)
        or not 0 < timeout <= MAX_PROCESSING_SECONDS
    ):
        raise ValueError("Invalid processing timeout")

    deadline = monotonic() + timeout

    if lease_check is not None and not lease_check():
        raise PDFProcessError("lease_lost")

    process = subprocess.Popen(
        command,
        cwd=cwd,
        env=conversion_environment(),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        close_fds=True,
    )

    try:

        while True:

            remaining = deadline - monotonic()

            if remaining <= 0:
                raise PDFProcessError(
                    "processing_timeout"
                )

            if (
                lease_check is not None
                and not lease_check()
            ):
                raise PDFProcessError("lease_lost")

            try:
                return_code = process.wait(
                    timeout=min(1.0, remaining)
                )
                break

            except subprocess.TimeoutExpired:
                continue

        if monotonic() >= deadline:
            raise PDFProcessError(
                "processing_timeout"
            )

        if (
            lease_check is not None
            and not lease_check()
        ):
            raise PDFProcessError("lease_lost")

        return return_code

    finally:
        terminate_process_group(process)


def run_import_conversion(
    source,
    output_dir,
    pdf_id,
    filename,
    *,
    timeout=MAX_PROCESSING_SECONDS,
    lease_check=None,
):

    source = Path(source).resolve()
    output_dir = Path(output_dir).resolve()

    if output_dir.exists():
        raise FileExistsError(output_dir)

    return_code = run_controlled_process(
        [
            sys.executable,
            "-m",
            "app.pdf_import_conversion",
            str(source),
            str(output_dir),
            str(pdf_id),
            filename,
        ],
        timeout=timeout,
        lease_check=lease_check,
        cwd=Path(__file__).resolve().parent.parent,
    )

    if return_code != 0:
        raise PDFProcessError("conversion_failed")

    result = output_dir / "result.json"

    if (
        result.is_symlink()
        or not result.is_file()
        or not 0 < result.stat().st_size
        <= 16 * 1024 * 1024
    ):
        raise PDFProcessError("conversion_failed")

    return result
