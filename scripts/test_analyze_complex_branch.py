import unittest
from unittest.mock import patch, MagicMock
import io
import contextlib
import scripts.analyze_complex_branch as analyzer

class TestAnalyzeComplexBranch(unittest.TestCase):

    @patch('subprocess.run')
    def test_simple_branch(self, mock_run):
        def side_effect(command, *args, **kwargs):
            mock = MagicMock()
            if "--is-ancestor" in command:
                mock.returncode = 0 # Not divergent
            elif "--merges" in command:
                mock.stdout = "0\n"
                mock.returncode = 0
            elif "--count" in command:
                mock.stdout = "5\n"
                mock.returncode = 0
            elif "--name-only" in command:
                mock.stdout = "file1.txt\nfile2.txt\n"
                mock.returncode = 0
            return mock
            
        mock_run.side_effect = side_effect
        
        captured_output = io.StringIO()
        with contextlib.redirect_stdout(captured_output):
            analyzer.analyze_branch("feature-branch", "main")
        
        output = captured_output.getvalue()
        self.assertIn("UP-TO-DATE", output)
        self.assertIn("Fast-forward merge is possible", output)
        self.assertNotIn("COMPLEX", output)

    @patch('subprocess.run')
    def test_divergent_simple_branch(self, mock_run):
        def side_effect(command, *args, **kwargs):
            mock = MagicMock()
            if "--is-ancestor" in command:
                mock.returncode = 1 # Divergent
            elif "--merges" in command:
                mock.stdout = "0\n"
                mock.returncode = 0
            elif "--count" in command:
                mock.stdout = "5\n"
                mock.returncode = 0
            elif "--name-only" in command:
                mock.stdout = "file1.txt\nfile2.txt\n"
                mock.returncode = 0
            return mock
            
        mock_run.side_effect = side_effect
        
        captured_output = io.StringIO()
        with contextlib.redirect_stdout(captured_output):
            analyzer.analyze_branch("feature-branch", "main")
        
        output = captured_output.getvalue()
        self.assertIn("SIMPLE", output)
        self.assertIn("Standard rebase recommended", output)
        self.assertNotIn("COMPLEX", output)

    @patch('subprocess.run')
    def test_complex_branch_with_merges(self, mock_run):
        def side_effect(command, *args, **kwargs):
            mock = MagicMock()
            if "--is-ancestor" in command:
                mock.returncode = 1 # Divergent
            elif "--merges" in command:
                mock.stdout = "2\n" # Has merge commits
                mock.returncode = 0
            elif "--count" in command:
                mock.stdout = "20\n"
                mock.returncode = 0
            elif "--name-only" in command:
                mock.stdout = "file1.txt\nfile2.txt\n"
                mock.returncode = 0
            return mock
            
        mock_run.side_effect = side_effect
        
        captured_output = io.StringIO()
        with contextlib.redirect_stdout(captured_output):
            analyzer.analyze_branch("feature-branch", "main")
        
        output = captured_output.getvalue()
        self.assertIn("COMPLEX", output)
        self.assertIn("REBASE with conflict resolution", output)

    @patch('subprocess.run')
    def test_complex_branch_many_commits(self, mock_run):
        def side_effect(command, *args, **kwargs):
            mock = MagicMock()
            if "--is-ancestor" in command:
                mock.returncode = 1 # Divergent
            elif "--merges" in command:
                mock.stdout = "0\n"
                mock.returncode = 0
            elif "--count" in command:
                mock.stdout = "60\n" # Over threshold (50)
                mock.returncode = 0
            elif "--name-only" in command:
                mock.stdout = "file1.txt\nfile2.txt\n"
                mock.returncode = 0
            return mock
            
        mock_run.side_effect = side_effect
        
        captured_output = io.StringIO()
        with contextlib.redirect_stdout(captured_output):
            analyzer.analyze_branch("feature-branch", "main")
        
        output = captured_output.getvalue()
        self.assertIn("COMPLEX", output)
        self.assertIn("REBASE with conflict resolution", output)
        
    def test_rejects_unsafe_refs(self):
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), self.assertRaises(SystemExit):
            analyzer.analyze_branch("-evil", "main")
        self.assertIn("Invalid git reference", stderr.getvalue())


if __name__ == '__main__':
    unittest.main()
