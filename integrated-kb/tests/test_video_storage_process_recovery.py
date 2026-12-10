"""Recovery after actual SIGKILL of a copy process."""

import os
import signal
import subprocess
import sys
import tempfile
import unittest

from pathlib import Path
from uuid import uuid4

from app.video_storage_copy import copy_verified
from app.video_storage_recovery import migration_temp_name


CHILD = r"""
import os
import sys
import signal

from app import video_storage_copy as copy

src = os.open(
    sys.argv[1],
    os.O_RDONLY | os.O_DIRECTORY,
)

dst = os.open(
    sys.argv[2],
    os.O_RDONLY | os.O_DIRECTORY,
)

def crash(fd, data):
    os.write(fd, data[:128])
    os.fsync(fd)
    os.kill(os.getpid(), signal.SIGKILL)

copy.write_all = crash

copy.copy_verified(
    src, dst, sys.argv[3],
    item_id=sys.argv[4],
)
"""


class ProcessRecoveryTests(unittest.TestCase):

    def test_recover_after_sigkill(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)

            source = root / "source"
            target = root / "target"

            source.mkdir()
            target.mkdir()

            name = uuid4().hex + ".mp4"
            item_id = str(uuid4())
            content = b"video-data" * 100000

            original = source / name
            final = target / name

            temporary = target / migration_temp_name(
                item_id
            )

            original.write_bytes(content)

            result = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    CHILD,
                    str(source),
                    str(target),
                    name,
                    item_id,
                ],
                capture_output=True,
                timeout=30,
            )

            self.assertEqual(
                result.returncode,
                -signal.SIGKILL,
                result.stderr.decode(
                    errors="replace"
                ),
            )

            self.assertTrue(temporary.is_file())
            self.assertEqual(
                temporary.stat().st_size,
                128,
            )

            self.assertFalse(final.exists())
            self.assertEqual(
                original.read_bytes(),
                content,
            )

            src = os.open(
                source,
                os.O_RDONLY | os.O_DIRECTORY,
            )

            dst = os.open(
                target,
                os.O_RDONLY | os.O_DIRECTORY,
            )

            try:
                recovered = copy_verified(
                    src,
                    dst,
                    name,
                    expected_size=len(content),
                    item_id=item_id,
                )

                self.assertFalse(
                    recovered["reused"]
                )

                self.assertFalse(temporary.exists())

                self.assertEqual(
                    final.read_bytes(),
                    content,
                )

                self.assertEqual(
                    original.read_bytes(),
                    content,
                )

            finally:
                os.close(dst)
                os.close(src)


if __name__ == "__main__":
    unittest.main()
