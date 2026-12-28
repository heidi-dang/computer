"""Fresh interpreter import order must not depend on test collection order."""
import subprocess
import sys
import unittest

class ServiceImportOrderTests(unittest.TestCase):
    def test_tools_first_and_public_service_exports(self):
        result = subprocess.run([sys.executable, "-c",
            "from cptr.utils.tools import command_sessions; "
            "from cptr.services import WorkspaceTaskService, WorkspaceResolver; "
            "from cptr.services.workspace_tasks import WorkspaceTaskService as Expected; "
            "assert WorkspaceTaskService is Expected; assert WorkspaceResolver"],
            capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
