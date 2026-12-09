import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from tea_help import build_report, download_tea, inspect_cli, read_report


class TeaHelpTests(unittest.TestCase):
    def test_cli_tree_reports_nested_commands_aliases_and_flags(self):
        responses = {
            ("--version",): "Version: \x1b[1m0.16.0\x1b[0m\tgolang: 1.26.6\n",
            ("--help",): """\x1b[1mtea - command line tool\x1b[0m
 USAGE
   tea command [subcommand] [command options]
 COMMANDS
   SETUP:
     logins, login\tManage Gitea logins
     help, h\tShow help
 OPTIONS
   --debug, --vvv\tEnable debug mode
 EXAMPLES
   tea logout  This is an example, not a command entry
""",
            ("logins", "--help"): """NAME:
   tea logins - Manage Gitea logins
USAGE:
   tea logins [command [command options]]
COMMANDS:
   status, st  Show login status
""",
            ("logins", "status", "--help"): """NAME:
   tea logins status - Show login status
USAGE:
   tea logins status [command options]
OPTIONS:
   --output string, -o string  Output format
GLOBAL OPTIONS:
   --debug, --vvv  Enable debug mode
""",
        }

        def run(argv, **kwargs):
            return SimpleNamespace(stdout=responses[tuple(argv[1:])].encode())

        with patch("tea_help.subprocess.run", side_effect=run):
            report = inspect_cli("tea", "v0.16.0")
        self.assertEqual(set(report), {"tea", "tea logins", "tea logins status"})
        self.assertEqual(report["tea logins"]["aliases"], ["login"])
        self.assertEqual(report["tea logins status"], {
            "aliases": ["st"], "usage": ["tea logins status [command options]"],
            "options": ["--output string, -o string", "--debug, --vvv"],
        })

    def test_help_comparison_distinguishes_new_removed_and_unchanged_paths(self):
        root = {"usage": ["tea [command]"], "options": [], "aliases": []}
        old = {"tea": root, "tea old": {"usage": ["tea old"]}}
        new = {"tea": root, "tea new": {"usage": ["tea new"]}}
        raw = build_report("v0.15.1", "v0.16.0", old, new)
        report = read_report(raw, "v0.15.1", "v0.16.0")
        self.assertEqual(report["previous_help_where_different"], {"tea old": old["tea old"], "tea new": None})
        with self.assertRaisesRegex(ValueError, "does not match"):
            read_report(raw, "v0.15.0", "v0.16.0")

    def test_mismatched_asset_is_not_written(self):
        asset = "tea-0.16.0-linux-amd64.xz"
        checksum = f"{'0' * 64}  {asset}\n".encode()
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "tea"
            with patch("tea_help.urlopen", side_effect=[io.BytesIO(checksum), io.BytesIO(b"wrong asset")]):
                with self.assertRaisesRegex(ValueError, "Official checksum does not match"):
                    download_tea("v0.16.0", binary)
            self.assertFalse(binary.exists())


if __name__ == "__main__":
    unittest.main()
