from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from direct_agent import workspace_tools
from run_standard import grade_reasoning
from swe_environment import terminal_artifact, transfer_artifact


class StandardEvaluationTests(unittest.TestCase):
    def test_workspace_tools_expose_only_structured_operations(self):
        with TemporaryDirectory() as test:
            run = Mock(return_value={"code": 0})
            env = SimpleNamespace(workspace=Path(test), cwd="/app", run_argv=run)
            tools, execute = workspace_tools(env)
            self.assertEqual({tool["function"]["name"] for tool in tools},
                             {"read", "list_files", "search", "diff", "test", "write", "edits"})
            with self.assertRaises(ValueError):
                execute("run_command", {"command": "true"})
            with self.assertRaises(ValueError):
                execute("shell", {"command": "true"})
            with self.assertRaises(ValueError):
                execute("test", {"paths": ["-p", "some_plugin"]})
            run.assert_not_called()
            pattern = "-O; printf text"
            execute("search", {"pattern": pattern})
            run.assert_called_once_with(["grep", "-r", "-n", "-E", "--exclude-dir=.git", "--", pattern, "."])
            execute("test", {"paths": ["tests/test_app.py::test_example"]})
            run.assert_called_with(["python3", "-m", "pytest", "--", "tests/test_app.py::test_example"])

    def test_choice_before_explanation_is_scored(self):
        for text in ("(A) 6am to 12pm\n\nThat is the free period.", "**Answer: (A)**",
                     "Answer: **(A) 6am to 12pm**", "So the correct option is **(A) 6am to 12pm**."):
            self.assertTrue(grade_reasoning(text, "(A)", "temporal_sequences")["success"])

    def test_arithmetic_latex_answers_are_scored(self):
        for text in (r"**Answer:** \(-9\)", "\\[\n\\boxed{-9}\n\\]",
                     '<speak section="answer">\\[\n= \\boxed{-9}\n\\]</speak>'):
            self.assertTrue(grade_reasoning(text, "-9", "multistep_arithmetic_two")["success"])

    def test_conflicting_answers_are_not_scored(self):
        self.assertFalse(grade_reasoning("(A) one\n(B) two", "(A)", "temporal_sequences")["success"])

    def test_artifacts_cannot_follow_links_outside_workspace(self):
        with TemporaryDirectory() as test:
            workspace = Path(test) / "workspace"
            workspace.mkdir()
            (workspace / "escape").symlink_to(Path(test))
            env = SimpleNamespace(writable={"/app": workspace})
            self.assertEqual(terminal_artifact(env, Path("/app/result")), workspace / "result")
            with self.assertRaises(ValueError):
                terminal_artifact(env, Path("/app/escape/private"))

    def test_directory_artifacts_cannot_overwrite_a_verifier_symlink(self):
        with TemporaryDirectory() as test:
            root = Path(test)
            source, destination = root / "src", root / "dest"
            source.mkdir()
            destination.mkdir()
            outside = root / "outside"
            outside.write_text("original")
            (source / "candidate").write_text("submitted")
            (destination / "candidate").symlink_to(outside)
            with self.assertRaises(ValueError):
                transfer_artifact(source, destination)
            self.assertEqual(outside.read_text(), "original")
