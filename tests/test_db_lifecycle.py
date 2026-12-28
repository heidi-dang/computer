"""Database lifetime regression with an isolated SQLite file."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from cptr.utils import db

class DatabaseLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_shutdown_disposes_pool_and_reinitializes_without_losing_data(self):
        with tempfile.TemporaryDirectory() as root, patch.multiple(
            db, DATA_DIR=Path(root), DB_FILE=Path(root) / "fixture.db",
            _engine=None, _async_session=None
        ):
            old = db.get_engine()
            factory = db.get_session_factory()
            try:
                async with old.begin() as conn:
                    await conn.exec_driver_sql("CREATE TABLE sample (value TEXT NOT NULL)")
                    await conn.exec_driver_sql("INSERT INTO sample VALUES ('preserved')")
                await db.close_db()
                self.assertIsNone(db._engine)
                self.assertIsNone(db._async_session)
                self.assertEqual(old.pool.checkedout(), 0)
                await db.close_db()
                new = db.get_engine()
                self.assertIsNot(old, new)
                self.assertIsNot(factory, db.get_session_factory())
                async with new.connect() as conn:
                    self.assertEqual((await conn.exec_driver_sql("SELECT value FROM sample")).scalar(), "preserved")
            finally:
                await db.close_db()
