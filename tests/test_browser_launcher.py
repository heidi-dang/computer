import os
import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from cptr.utils.browser.launcher import (
    _managed_browser_startup_timeout_seconds,
    _managed_profile_temp_dir,
    ensure_managed_browser,
    find_browser,
    shutdown_browser,
)


class ManagedBrowserStartupPolicyTests(unittest.TestCase):
    def test_default_startup_deadline_tolerates_slow_ci_browser_boot(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("CPTR_MANAGED_BROWSER_STARTUP_TIMEOUT_SECONDS", None)
            self.assertEqual(_managed_browser_startup_timeout_seconds(), 20.0)

    def test_startup_deadline_is_configurable_but_bounded(self):
        for raw, expected in (("12.5", 12.5), ("1", 5.0), ("999", 60.0), ("invalid", 20.0)):
            with (
                self.subTest(raw=raw),
                patch.dict(
                    os.environ,
                    {"CPTR_MANAGED_BROWSER_STARTUP_TIMEOUT_SECONDS": raw},
                ),
            ):
                self.assertEqual(_managed_browser_startup_timeout_seconds(), expected)


class ManagedBrowserProfileTempDirTests(unittest.TestCase):
    def test_snap_browser_avoids_dev_shm_when_tmpdir_points_there(self):
        with patch(
            "cptr.utils.browser.launcher.tempfile.gettempdir",
            return_value="/dev/shm",
        ):
            self.assertEqual(_managed_profile_temp_dir("/snap/bin/chromium"), "/tmp")

    def test_snap_browser_avoids_nested_dev_shm_fixture_directory(self):
        with patch(
            "cptr.utils.browser.launcher.tempfile.gettempdir",
            return_value="/dev/shm/cptr-isolated-test",
        ):
            self.assertEqual(_managed_profile_temp_dir("/snap/bin/chromium"), "/tmp")

    def test_snap_browser_does_not_match_unrelated_shm_prefix(self):
        with patch(
            "cptr.utils.browser.launcher.tempfile.gettempdir",
            return_value="/dev/shm-other",
        ):
            self.assertIsNone(_managed_profile_temp_dir("/snap/bin/chromium"))

    def test_non_snap_browser_keeps_configured_temp_dir(self):
        with patch(
            "cptr.utils.browser.launcher.tempfile.gettempdir",
            return_value="/dev/shm",
        ):
            self.assertIsNone(_managed_profile_temp_dir("/usr/bin/google-chrome"))

    def test_snap_browser_keeps_tmp_when_already_safe(self):
        with patch(
            "cptr.utils.browser.launcher.tempfile.gettempdir",
            return_value="/tmp",
        ):
            self.assertIsNone(_managed_profile_temp_dir("/snap/bin/chromium"))


class ManagedBrowserLaunchArgsTests(unittest.IsolatedAsyncioTestCase):
    async def test_snap_managed_launch_uses_tmp_profile_and_never_no_sandbox(self):
        process = SimpleNamespace(
            pid=12345,
            returncode=None,
            terminate=Mock(),
            kill=Mock(),
            wait=AsyncMock(return_value=0),
        )
        with (
            patch(
                "cptr.utils.browser.launcher.tempfile.gettempdir",
                return_value="/dev/shm",
            ),
            patch(
                "cptr.utils.browser.launcher.find_browser",
                return_value="/snap/bin/chromium",
            ),
            patch(
                "cptr.utils.browser.launcher.asyncio.create_subprocess_exec",
                new=AsyncMock(return_value=process),
            ) as create_process,
            patch(
                "cptr.utils.browser.launcher._probe_cdp",
                new=AsyncMock(return_value=True),
            ),
            patch(
                "cptr.utils.browser.launcher.asyncio.sleep",
                new=AsyncMock(),
            ),
        ):
            try:
                cdp_url = await ensure_managed_browser()
            finally:
                await shutdown_browser()

        self.assertTrue(cdp_url.startswith("http://127.0.0.1:"))
        args = create_process.await_args.args
        self.assertEqual(args[0], "/snap/bin/chromium")
        self.assertNotIn("--no-sandbox", args)
        user_data_arg = next(arg for arg in args if arg.startswith("--user-data-dir="))
        self.assertTrue(user_data_arg.startswith("--user-data-dir=/tmp/cptr-managed-browser-"))


class BrowserExecutableOverrideTests(unittest.TestCase):
    def _executable(self, root: str) -> Path:
        path = Path(root) / "chrome"
        path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return path

    def test_absolute_configured_executable_is_preferred(self):
        with tempfile.TemporaryDirectory() as tmp:
            executable = self._executable(tmp)
            with patch.dict(os.environ, {"CPTR_BROWSER_EXECUTABLE": str(executable)}, clear=False):
                self.assertEqual(find_browser(), str(executable.resolve()))

    def test_relative_configured_executable_fails_closed(self):
        with patch.dict(os.environ, {"CPTR_BROWSER_EXECUTABLE": "relative/chrome"}, clear=False):
            with self.assertRaisesRegex(RuntimeError, "must be an absolute path"):
                find_browser()

    def test_missing_configured_executable_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "missing-chrome"
            with patch.dict(os.environ, {"CPTR_BROWSER_EXECUTABLE": str(missing)}, clear=False):
                with self.assertRaisesRegex(RuntimeError, "does not exist"):
                    find_browser()

    def test_symlink_configured_executable_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            executable = self._executable(tmp)
            link = Path(tmp) / "chrome-link"
            link.symlink_to(executable)
            with patch.dict(os.environ, {"CPTR_BROWSER_EXECUTABLE": str(link)}, clear=False):
                with self.assertRaisesRegex(RuntimeError, "must not be a symlink"):
                    find_browser()


if __name__ == "__main__":
    unittest.main()
