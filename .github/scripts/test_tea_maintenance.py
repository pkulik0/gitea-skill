import contextlib
import io
import os
import shutil
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch
from urllib.error import HTTPError
from zipfile import ZipFile

import tea_evidence as upstream
import tea_maintenance as maintenance
from skill_lint import SKILL as SKILL_PATH

ROOT = Path(__file__).resolve().parents[2]
SKILL = SKILL_PATH.as_posix()
PREVIOUS = maintenance.baseline(lambda path: (ROOT / path).read_text())
TEA_MAJOR, TEA_MINOR, _ = maintenance.parts(PREVIOUS)
LATEST = f"v{TEA_MAJOR}.{TEA_MINOR + 1}.0"
HEADER = maintenance.frontmatter((ROOT / SKILL).read_text())
MAJOR, MINOR, PATCH = maintenance.parts(maintenance.SKILL_VERSION.search(HEADER)[1])
NEXT_VERSION = f"{MAJOR}.{MINOR}.{PATCH + 1}"
RELEASE_TAG = f"v{NEXT_VERSION}"
EVIDENCE = {"previous_tea": PREVIOUS, "next_tea": LATEST, "source_diff": "", "release_notes": ""}
HEAD = "1" * 40
MERGED = "2" * 40
TREE = "3" * 40
REVIEW = {"id": 81, "state": "APPROVED", "commit_id": HEAD}


class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.repo = Path(temp)
        self.enterContext(contextlib.chdir(temp))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.output = self.repo / "outputs"
        self.enterContext(patch.dict(os.environ, {
            "GITHUB_OUTPUT": str(self.output), "TEA_TARGET": LATEST, "TEA_PR": "42",
            "TEA_BASE": "main", "UPDATE_BOT": "update-bot", "GITHUB_REPOSITORY": "owner/repo",
            "GITHUB_SERVER_URL": "https://github.com", "TEA_APPROVED_HEAD": HEAD,
            "TEA_APPROVED_TREE": TREE, "TEA_REVIEW_ID": "81",
            "TEA_VERSION": NEXT_VERSION, "TEA_MERGE_COMMIT": MERGED,
        }))
        for name in ("README.md", "CHANGELOG.md", SKILL):
            path = Path(name)
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / path, path)
        self.git("init", "-q")
        self.git("config", "user.name", "Tea test")
        self.git("config", "user.email", "tea-test@example.org")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.autocrlf", "false")
        self.base = self.commit()

    def git(self, *args):
        return maintenance.run("git", *args).strip()

    def commit(self):
        self.git("add", "--", ".")
        self.git("commit", "-qm", "fixture")
        return self.git("rev-parse", "HEAD")

    def proposal(self, extra_path=None, modify=None):
        with patch.object(upstream, "upstream_evidence", return_value=EVIDENCE):
            maintenance.propose()
        if extra_path:
            path = Path(extra_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("unexpected file\n")
        if modify:
            modify()
        head = self.commit()
        self.git("checkout", "--detach", self.base)
        self.git("remote", "add", "origin", str(self.repo))
        self.git("update-ref", "refs/pull/42/head", head)
        return head

    def pr(self, *, head=HEAD, version=LATEST, **fields):
        return {
            "number": 42, "state": "open", "draft": False, "merged": False,
            "user": {"login": "update-bot"},
            "head": {"repo": {"full_name": "owner/repo"}, "ref": f"automation/tea-docs-{version}-12-1", "sha": head},
            "base": {"ref": "main", "sha": self.base},
            **fields,
        }

    def live_base(self):
        return {"object": {"sha": self.base}}

    def test_detect_only_emits_a_target_for_a_new_stable_version(self):
        for version in ("v0.0.0", PREVIOUS, LATEST):
            with self.subTest(version=version), \
                 patch.object(maintenance, "github", return_value=self.live_base()), \
                 patch.object(upstream, "request_json", return_value={
                     "tag_name": version, "draft": False, "prerelease": False,
                 }):
                maintenance.detect()
                if version == LATEST:
                    self.assertEqual(self.output.read_text(), f"target={LATEST}\n")
                else:
                    self.assertFalse(self.output.exists())

    def test_detect_refuses_a_stale_run_before_checking_upstream(self):
        with patch.object(maintenance, "github", return_value={"object": {"sha": MERGED}}), \
             patch.object(upstream, "latest_tag", side_effect=AssertionError("unexpected upstream read")):
            with self.assertRaisesRegex(ValueError, "default branch advanced"):
                maintenance.detect()

    def test_open_proposal_is_reused_when_a_newer_release_appears(self):
        future = f"v{TEA_MAJOR}.{TEA_MINOR + 2}.0"
        with patch.dict(os.environ, {"TEA_TARGET": future}), \
             patch.object(maintenance, "github", return_value=[[self.pr(user=None)], [self.pr()]]):
            maintenance.existing()
        self.assertEqual(self.output.read_text(), f"pr=42\ntarget={LATEST}\n")

    def test_source_diff_includes_behavior_changes_without_executing_upstream(self):
        module = f"gitea.dev/tea/v{TEA_MAJOR}" if TEA_MAJOR >= 2 else "gitea.dev/tea"
        archives = Path(module) / "@v"
        archives.mkdir(parents=True)
        for version, mode in ((PREVIOUS, "markdown"), (LATEST, "json")):
            prefix = f"{module}@{version}"
            with ZipFile(archives / f"{version}.zip", "w") as archive:
                archive.writestr(f"{prefix}/main.go", "package main\n")
                archive.writestr(f"{prefix}/cmd/create.go", f'output = "{mode}"\n')
                archive.writestr(f"{prefix}/README.md", f"unrelated upstream changes: {version}\n")
        with patch.object(upstream, "GO_PROXY", self.repo.as_uri()):
            diff = upstream.upstream_diff(PREVIOUS, LATEST)
            for limit, error in (("MAX_FILE_BYTES", "source exceeds"), ("MAX_DIFF_CHARS", "diff exceeds")):
                with self.subTest(limit=limit), patch.object(upstream, limit, 10), \
                     self.assertRaisesRegex(ValueError, error):
                    upstream.upstream_diff(PREVIOUS, LATEST)
        self.assertIn('-output = "markdown"', diff)
        self.assertIn('+output = "json"', diff)
        self.assertNotIn("unrelated upstream changes", diff)

    def test_metadata_only_proposal_does_not_call_writer(self):
        with patch.object(upstream, "model", side_effect=AssertionError("unexpected model call")):
            head = self.proposal()
        version, candidate = maintenance.validated_update(head, maintenance.doc_paths())
        self.assertEqual(version, NEXT_VERSION)
        self.assertIn(f"Reviewed CLI documentation against tea {LATEST}.", candidate["CHANGELOG.md"])

    def test_lint_blocks_bad_model_edits_before_writing(self):
        original = Path(SKILL).read_text()
        edits = [{"path": SKILL, "old": "# Gitea\n", "new": "# Gitea\n\nIt is important to note that tea helps teams.\n"}]
        with patch.object(upstream, "upstream_evidence", return_value={**EVIDENCE, "source_diff": "change"}), \
             patch.object(upstream, "model", return_value={"edits": edits}):
            with self.assertRaisesRegex(ValueError, "replace filler phrase"):
                maintenance.propose()
        self.assertEqual(Path(SKILL).read_text(), original)
        self.assertEqual(maintenance.baseline(maintenance.working), PREVIOUS)

    def test_lint_blocks_bad_markdown_added_after_proposal(self):
        skill = Path(SKILL)
        head = self.proposal(modify=lambda: skill.write_text(
            skill.read_text() + "\n## Conclusion\n\nNever disclose an access token.\n"))
        with self.assertRaisesRegex(ValueError, "generic heading"):
            maintenance.validated_update(head, maintenance.doc_paths())

    def test_writer_cannot_change_release_metadata_or_apply_ambiguous_edits(self):
        documents = {SKILL: Path(SKILL).read_text() + "Repeated. Repeated.\n"}
        for edit in (
            {"path": ".github/workflows/tea-maintenance.yml", "old": "x", "new": "y"},
            {"path": SKILL, "old": "name: gitea", "new": "name: another"},
            {"path": SKILL, "old": "Repeated.", "new": "Split."},
        ):
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                maintenance.edit_docs(documents, [edit])

    def test_review_validator_rejects_workflow_edits(self):
        head = self.proposal(extra_path=".github/workflows/unexpected.yml")
        with self.assertRaisesRegex(ValueError, "allowlisted Markdown"):
            maintenance.validated_update(head, maintenance.doc_paths())

    def test_review_validator_reads_committed_markdown_without_crlf_normalization(self):
        self.git("config", "core.whitespace", "cr-at-eol")
        readme = Path("README.md")
        head = self.proposal(modify=lambda: readme.write_bytes(readme.read_bytes().replace(b"\n", b"\r\n")))
        with self.assertRaisesRegex(ValueError, "LF line endings"):
            maintenance.validated_update(head, maintenance.doc_paths())

    def test_reviewer_does_not_proceed_without_observed_cli_help(self):
        with patch.dict(os.environ, {"TEA_CLI_REPORT": ""}), \
             patch.object(maintenance, "github", side_effect=AssertionError("unexpected GitHub call")):
            with self.assertRaisesRegex(ValueError, "requires a bounded report"):
                maintenance.review()

    def test_merge_refuses_a_moved_head(self):
        with patch.object(maintenance, "github", return_value=self.pr(head=MERGED)) as api:
            with self.assertRaisesRegex(ValueError, "approved commit"):
                maintenance.merge()
        api.assert_called_once_with("pulls/42")

    def test_merge_refuses_a_dismissed_review_or_a_stale_base(self):
        for responses, message in (
            ([self.pr(), {**REVIEW, "state": "DISMISSED"}], "approval is no longer active"),
            ([self.pr(), REVIEW, {"object": {"sha": MERGED}}], "default branch advanced"),
        ):
            with self.subTest(message=message), patch.object(maintenance, "github", side_effect=responses):
                with self.assertRaisesRegex(ValueError, message):
                    maintenance.merge()

    def test_merge_reuses_server_recorded_merge_after_a_lost_response(self):
        pr = self.pr(state="closed", merged=True, merge_commit_sha=MERGED)
        with patch.object(maintenance, "github", side_effect=[pr, REVIEW]):
            maintenance.merge()
        self.assertEqual(self.output.read_text(), f"commit={MERGED}\n")

    def ci_run(self, **overrides):
        return {
            "event": "pull_request", "head_sha": HEAD, "head_branch": self.pr()["head"]["ref"],
            "head_repository": {"full_name": "owner/repo"}, "status": "completed", "conclusion": "success",
            **overrides,
        }

    def test_wait_ignores_stale_runs_and_waits_until_approved_head_passes(self):
        with patch.object(maintenance, "github", side_effect=[
            {"workflow_runs": []},
            {"workflow_runs": [self.ci_run(head_sha=MERGED), self.ci_run(status="in_progress", conclusion=None)]},
            {"workflow_runs": [self.ci_run()]},
        ]) as api, patch.object(maintenance, "sleep") as pause:
            maintenance.wait_for_ci(HEAD, self.pr()["head"]["ref"])
        self.assertEqual(pause.call_count, 2)
        self.assertEqual(api.call_count, 3)

    def test_wait_times_out_if_ci_never_starts(self):
        with patch.object(maintenance, "github", return_value={"workflow_runs": []}), \
             patch.object(maintenance, "monotonic", side_effect=[0, maintenance.CI_WAIT_SECONDS]):
            with self.assertRaisesRegex(ValueError, "Timed out waiting for CI"):
                maintenance.wait_for_ci(HEAD, self.pr()["head"]["ref"])

    def test_merge_rechecks_approval_after_ci(self):
        pr = self.pr()
        base = {"object": {"sha": self.base}}
        with patch.object(maintenance, "github", side_effect=[
            pr, REVIEW, base, {"workflow_runs": [self.ci_run()]}, pr, {**REVIEW, "state": "DISMISSED"},
        ]):
            with self.assertRaisesRegex(ValueError, "approval is no longer active"):
                maintenance.merge()

    def test_publish_refuses_a_changed_tree_or_moved_tag(self):
        tree = {"tree": {"sha": TREE}}
        for responses, message in (
            ([{"tree": {"sha": "4" * 40}}], "differs from the reviewed tree"),
            ([tree, [{"ref": f"refs/tags/{RELEASE_TAG}", "object": {"type": "commit", "sha": HEAD}}]],
             "tag already points somewhere else"),
        ):
            with self.subTest(message=message), patch.object(maintenance, "github", side_effect=responses):
                with self.assertRaisesRegex(ValueError, message):
                    maintenance.publish()

    def test_publish_resumes_after_tag_creation_and_is_idempotent_after_release(self):
        tree = {"tree": {"sha": TREE}}
        tags = [{"ref": f"refs/tags/{RELEASE_TAG}", "object": {"type": "commit", "sha": MERGED}}]
        release = {"tag_name": RELEASE_TAG, "draft": False, "prerelease": False}
        with patch.object(maintenance, "github", side_effect=[tree, tags, [[]], release]) as api:
            maintenance.publish()
            self.assertEqual([call.args[0] for call in api.call_args_list],
                             [f"git/commits/{MERGED}", f"git/matching-refs/tags/{RELEASE_TAG}", "releases", "releases"])
        with patch.object(maintenance, "github", side_effect=[tree, tags, [[release]]]) as api:
            maintenance.publish()
            self.assertEqual(api.call_count, 3)


class EvidenceTransportTests(unittest.TestCase):
    def test_authenticated_model_request_does_not_follow_redirect(self):
        destinations = []

        class Redirect(BaseHTTPRequestHandler):
            def do_POST(self):
                self.send_response(302)
                self.send_header("Location", "/elsewhere")
                self.end_headers()

            def do_GET(self):
                destinations.append(self.path)
                self.send_error(404)

            def log_message(self, *_):
                pass

        with HTTPServer(("127.0.0.1", 0), Redirect) as server:
            worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
            worker.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}/model"
                with self.assertRaises(HTTPError) as error:
                    upstream.request_json(url, data={"messages": []}, token="fixture")
                self.assertEqual(error.exception.code, 302)
                error.exception.close()
                self.assertEqual(destinations, [])
            finally:
                server.shutdown()
                worker.join()


if __name__ == "__main__":
    unittest.main()
