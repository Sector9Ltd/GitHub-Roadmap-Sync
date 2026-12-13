"""Exercise installation in disposable repositories, with no GitHub writes."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "scripts/roadmap"))
import installer
import manage


class InstallTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.target = Path(tmp.name).resolve() / "Test project"
        self.target.mkdir()
        self.config = self.target / "roadmap.json"
        self.cli = self.target / "scripts/roadmap/manage.py"

    def command(self, *args, fail=False):
        result = subprocess.run([sys.executable, "-I", *map(str, args)], cwd=self.target,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, not fail, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def test_fresh_install_and_upgrade(self):
        subprocess.run(["git", "init", "-q", "-b", "trunk"], cwd=self.target, check=True)
        subprocess.run(["git", "remote", "add", "origin", "git@github.com:example-org/sample.git"],
                       cwd=self.target, check=True)
        self.command(ROOT / "install.py", ".", "--preview")
        self.assertFalse(self.config.exists())
        self.command(ROOT / "install.py", ".")
        data = json.loads(self.config.read_text())
        self.assertEqual(data["repository"], "example-org/sample")
        self.assertEqual(data["project_number"], 0)
        self.assertTrue((self.target / installer.WORKFLOW).exists())
        self.assertIn("0 features", self.command(self.cli, "check"))
        data["areas"] = ["mobile"]
        data["milestones"] = {"v2": "Second release"}
        self.config.write_text(json.dumps(data))
        self.command(self.cli, "new", "login", "Remember a user")
        self.command(self.cli, "new", "logout", "End a session", "--depends-on", "login")
        self.command(self.cli, "new", "login", "Duplicate", fail=True)
        self.command(self.cli, "new", "../bad", "Invalid", fail=True)
        self.command(self.cli, "check")
        self.assertIn("Offline preview", self.command(self.cli, "sync"))
        self.command(self.cli, "sync", "--apply", fail=True)
        card = self.target / "docs/roadmap/mobile/login.md"
        card.write_text(card.read_text() + "\n## Notes\nKeep this note.\n")
        original = card.read_bytes()
        self.assertIn("0 files changed", self.command(ROOT / "install.py", "."))
        self.assertEqual(card.read_bytes(), original)
        self.assertEqual(json.loads(self.config.read_text()), data)
        self.command(self.cli, "test")
        self.cli.write_text("# my changes\n")
        self.assertIn("conflict", self.command(ROOT / "install.py", ".", fail=True))
        self.assertEqual(self.cli.read_text(), "# my changes\n")

    def test_conflict_and_no_ci(self):
        workflow = self.target / installer.WORKFLOW
        workflow.parent.mkdir(parents=True)
        workflow.write_text("local workflow")
        self.command(ROOT / "install.py", ".", fail=True)
        self.assertFalse(self.config.exists())
        self.command(ROOT / "install.py", ".", "--no-ci")
        self.assertEqual(workflow.read_text(), "local workflow")
        self.command(self.cli, "check")

    def test_connect(self):
        settings = dict(full_name="team/tool", has_issues=True, private=False, default_branch="trunk",
                        owner={"login": "team", "node_id": "owner"}, node_id="repo", name="tool")
        project = dict(number=17, title="Tool", url="https://example.org", public=False)
        args = type("Args", (), dict(repo="team/tool", create_project=True, project=None))
        with patch.object(manage.roadmap, "ROOT", self.target), patch.object(manage.api, "NUMBER", 0), \
             patch.object(manage.api, "rest", return_value=settings), \
             patch.object(manage.api, "graphql", return_value={"createProjectV2": {"projectV2": project}}) as call:
            manage.connect(args)
            self.assertEqual(call.call_args.kwargs["i"]["repositoryId"], "repo")
            self.assertEqual(json.loads(self.config.read_text())["branch"], "trunk")
            args.create_project = False
            args.project = 17
            call.return_value = {"repositoryOwner": {"projectV2": project}}
            manage.connect(args)
            self.assertEqual(json.loads(self.config.read_text())["project_number"], 17)


if __name__ == "__main__":
    unittest.main()
