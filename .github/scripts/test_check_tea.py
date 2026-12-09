import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "skills/gitea/scripts/check-tea.sh"


class CheckTeaTests(unittest.TestCase):
    def test_displays_full_checkout_name_and_indents_every_remote(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            repo = root / "checkout with spaces"
            repo.mkdir()
            tea = root / "tea"
            tea.write_text("""#!/usr/bin/env bash
case "$*" in
  --version) echo 'Version: 0.15.1' ;;
  'logins ls --output csv') printf 'name,url,default\\nlocal,https://gitea.example.com,true\\n' ;;
  'logins ls --output simple') echo 'local' ;;
  whoami) echo 'fixture-user' ;;
  *) exit 1 ;;
esac
""", encoding="utf-8")
            tea.chmod(0o755)
            env = {"PATH": f"{root}{os.pathsep}{os.environ['PATH']}", "HOME": temporary,
                   "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}

            def git(*args):
                subprocess.run(("git", *args), cwd=repo, env=env, check=True, capture_output=True)

            git("init", "-q")
            git("remote", "add", "origin", "https://gitea.example.com/team/project.git")
            git("remote", "add", "upstream", "https://gitea.example.com/other/project.git")
            result = subprocess.run(("bash", SCRIPT), cwd=repo, env=env, check=True,
                                    capture_output=True, text=True, timeout=5)
        self.assertIn("Inside a git repository: checkout with spaces", result.stdout)
        self.assertEqual([line for line in result.stdout.splitlines() if line.endswith("(fetch)")], [
            "    origin\thttps://gitea.example.com/team/project.git (fetch)",
            "    upstream\thttps://gitea.example.com/other/project.git (fetch)",
        ])


if __name__ == "__main__":
    unittest.main()
