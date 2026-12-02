import unittest
from unittest.mock import patch, MagicMock
import sys
import os

# Add scripts directory to path to import merge_validator
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
from merge_validator import check_concurrent_changes, get_changed_files, is_safe_ref

class TestMergeValidator(unittest.TestCase):
    def test_is_safe_ref(self):
        self.assertEqual(is_safe_ref("main"), "main")
        self.assertEqual(is_safe_ref("feature/branch-123"), "feature/branch-123")
        self.assertEqual(is_safe_ref("refs/heads/main"), "refs/heads/main")
        self.assertEqual(is_safe_ref("abcdef123456"), "abcdef123456")
        
        with self.assertRaises(SystemExit):
            is_safe_ref("-main")
        with self.assertRaises(SystemExit):
            is_safe_ref("main; echo 'evil'")
        with self.assertRaises(SystemExit):
            is_safe_ref("feature branch")

    @patch('subprocess.run')
    def test_no_concurrent_changes(self, mock_subprocess_run):
        # Mock behavior for subprocess.run
        def side_effect(*args, **kwargs):
            cmd = args[0]
            mock_result = MagicMock()
            if cmd[1] == "merge-base":
                mock_result.stdout = "abcdef123456"
            elif cmd[1] == "diff" and "target" in cmd[3]:
                mock_result.stdout = "file1.txt\nfile2.txt"
            elif cmd[1] == "diff" and "source" in cmd[3]:
                mock_result.stdout = "file3.txt\nfile4.txt"
            else:
                mock_result.stdout = ""
            return mock_result

        mock_subprocess_run.side_effect = side_effect

        # Should return False (no conflicts)
        result = check_concurrent_changes("source", "target")
        self.assertFalse(result)

    @patch('subprocess.run')
    def test_with_concurrent_changes(self, mock_subprocess_run):
        def side_effect(*args, **kwargs):
            cmd = args[0]
            mock_result = MagicMock()
            if cmd[1] == "merge-base":
                mock_result.stdout = "abcdef123456"
            elif cmd[1] == "diff" and "target" in cmd[3]:
                mock_result.stdout = "file1.txt\nfile2.txt\ncommon.txt"
            elif cmd[1] == "diff" and "source" in cmd[3]:
                mock_result.stdout = "file3.txt\ncommon.txt"
            else:
                mock_result.stdout = ""
            return mock_result

        mock_subprocess_run.side_effect = side_effect

        # Should return True (conflicts exist)
        result = check_concurrent_changes("source", "target")
        self.assertTrue(result)

    @patch('subprocess.run')
    def test_no_changes(self, mock_subprocess_run):
        def side_effect(*args, **kwargs):
            cmd = args[0]
            mock_result = MagicMock()
            if cmd[1] == "merge-base":
                mock_result.stdout = "abcdef123456"
            elif cmd[1] == "diff":
                mock_result.stdout = "" # No files changed
            else:
                mock_result.stdout = ""
            return mock_result

        mock_subprocess_run.side_effect = side_effect

        # Should return False (no conflicts)
        result = check_concurrent_changes("source", "target")
        self.assertFalse(result)
        
    def test_invalid_branch_name(self):
        with self.assertRaises(SystemExit):
            check_concurrent_changes("-invalid", "main")

    def test_changed_files_real_repository(self):
        """A revision range after "--" is read as a pathspec and yields nothing."""
        import pathlib
        import subprocess
        import tempfile

        def git(cwd, *args):
            subprocess.run(
                ["git", *args], cwd=cwd, capture_output=True, text=True, check=True
            )

        with tempfile.TemporaryDirectory() as tmp:
            repo = pathlib.Path(tmp)
            git(repo, "init", "-q", "-b", "main")
            git(repo, "config", "user.email", "test@example.com")
            git(repo, "config", "user.name", "Test")
            (repo / "a.py").write_text("a\n")
            git(repo, "add", "a.py")
            git(repo, "commit", "-qm", "one")
            git(repo, "branch", "base")
            (repo / "b.py").write_text("b\n")
            git(repo, "add", "b.py")
            git(repo, "commit", "-qm", "two")

            previous = os.getcwd()
            os.chdir(repo)
            try:
                self.assertEqual(get_changed_files("base", "main"), {"b.py"})
            finally:
                os.chdir(previous)

if __name__ == '__main__':
    unittest.main()
