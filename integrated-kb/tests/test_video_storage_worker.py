import unittest

from contextlib import nullcontext
from unittest.mock import patch, MagicMock

from app import video_storage_worker as worker
from app.video_storage import StorageError


class VideoStorageWorkerTests(unittest.TestCase):

    def setUp(self):
        worker.STOP.clear()
        self.addCleanup(worker.STOP.clear)

    def test_storage_error_code(self):
        self.assertEqual(
            worker.error_code(StorageError("invalid_path")),
            "invalid_path",
        )

    def test_unsafe_error_code(self):
        self.assertEqual(
            worker.error_code(StorageError("/private/path")),
            "storage_error",
        )

    def test_os_error_code(self):
        self.assertEqual(
            worker.error_code(OSError("disk failure")),
            "filesystem_error",
        )

    def test_internal_error_code(self):
        self.assertEqual(
            worker.error_code(RuntimeError("failure")),
            "migration_internal_error",
        )

    @patch.object(worker.db, "query")
    def test_lock_acquired(self, query):
        query.return_value = {"acquired": True}
        self.assertTrue(worker.acquire_worker_lock(object()))

    @patch.object(worker.db, "query")
    def test_lock_denied(self, query):
        query.return_value = {"acquired": False}
        self.assertFalse(worker.acquire_worker_lock(object()))

    @patch.object(worker.migration, "finalize_job")
    @patch.object(worker.migration, "copy_next")
    @patch.object(worker.migration, "prepare_job")
    def test_complete_job(self, prepare, copy, finalize):
        copy.side_effect = [True, True, False]
        finalize.return_value = True

        self.assertEqual(
            worker.process_job("job"), "completed",
        )

        prepare.assert_called_once_with("job", conn=None)
        self.assertEqual(copy.call_count, 3)
        finalize.assert_called_once_with("job", conn=None)

    @patch.object(worker.migration, "finalize_job")
    @patch.object(worker.migration, "copy_next")
    @patch.object(worker.migration, "prepare_job")
    def test_new_files_before_switch(
        self, prepare, copy, finalize,
    ):
        copy.side_effect = [False, True, False]
        finalize.side_effect = [False, True]

        self.assertEqual(
            worker.process_job("job"), "completed",
        )

        self.assertEqual(finalize.call_count, 2)

    @patch.object(worker.migration, "prepare_job")
    def test_stopped_before_job(self, prepare):
        worker.STOP.set()

        self.assertEqual(
            worker.process_job("job"), "paused",
        )

        prepare.assert_not_called()

    @patch.object(worker.migration, "finalize_job")
    @patch.object(worker.migration, "copy_next")
    @patch.object(worker.migration, "prepare_job")
    def test_graceful_shutdown(
        self, prepare, copy, finalize,
    ):
        def stop(job_id, conn=None):
            worker.STOP.set()
            return True

        copy.side_effect = stop

        self.assertEqual(
            worker.process_job("job"), "paused",
        )

        finalize.assert_not_called()

    @patch.object(worker, "next_job")
    @patch.object(worker, "acquire_session_lock")
    @patch.object(worker.db, "get_conn")
    def test_busy_worker(self, transaction, lock, next_job):
        transaction.return_value = MagicMock()
        lock.return_value = False

        self.assertEqual(worker.run_once(), "busy")
        next_job.assert_not_called()

    @patch.object(worker, "next_job")
    @patch.object(worker, "acquire_session_lock")
    @patch.object(worker.db, "get_conn")
    def test_idle_worker(self, transaction, lock, next_job):
        transaction.return_value = MagicMock()
        lock.return_value = True
        next_job.return_value = None

        self.assertEqual(worker.run_once(), "idle")

    @patch.object(worker, "mark_failed")
    @patch.object(worker, "process_job")
    @patch.object(worker, "next_job")
    @patch.object(worker, "acquire_session_lock")
    @patch.object(worker.db, "get_conn")
    def test_failed_job(
        self, transaction, lock, next_job, process, failed,
    ):
        transaction.return_value = MagicMock()
        lock.return_value = True
        next_job.return_value = {"id": "job"}
        process.side_effect = StorageError("invalid_path")
        failed.return_value = True

        self.assertEqual(worker.run_once(), "failed")

        failed.assert_called_once_with(
            "job", "invalid_path",
            conn=transaction.return_value,
        )

    @patch.object(worker, "mark_failed")
    @patch.object(worker, "process_job")
    @patch.object(worker, "next_job")
    @patch.object(worker, "acquire_session_lock")
    @patch.object(worker.db, "get_conn")
    def test_unexpected_error_preserves_task(
        self, transaction, lock, next_job, process, failed,
    ):
        transaction.return_value = MagicMock()
        lock.return_value = True
        next_job.return_value = {"id": "job"}
        process.side_effect = RuntimeError("temporary failure")

        with self.assertRaises(RuntimeError):
            worker.run_once()

        failed.assert_not_called()

    @patch.object(worker.audit, "log")
    @patch.object(worker.db, "execute")
    @patch.object(worker.migration, "get_job")
    @patch.object(worker.migration, "lock_storage_settings")
    @patch.object(worker.db, "transaction")
    def test_mark_failed(
        self, transaction, lock, get_job, execute, audit,
    ):
        conn = object()
        transaction.return_value = nullcontext(conn)

        get_job.return_value = {
            "status": "copying",
            "requested_by": "admin",
        }

        self.assertTrue(
            worker.mark_failed("job", "filesystem_error")
        )

        execute.assert_called_once()
        audit.assert_called_once()

    @patch.object(worker.db, "execute")
    @patch.object(worker.migration, "get_job")
    @patch.object(worker.migration, "lock_storage_settings")
    @patch.object(worker.db, "transaction")
    def test_completed_job_not_failed(
        self, transaction, lock, get_job, execute,
    ):
        transaction.return_value = nullcontext(object())
        get_job.return_value = {"status": "completed"}

        self.assertFalse(
            worker.mark_failed("job", "filesystem_error")
        )

        execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
