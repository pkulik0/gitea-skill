"""Maintain the skill using released tea source as evidence, never as code."""

import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic, sleep
from urllib.parse import quote
from zipfile import BadZipFile

from skill_lint import FRONTMATTER, SKILL, require_lint, validate_markdown
import tea_evidence as upstream
from tea_evidence import SEMVER, UPSTREAM, parts, tag, valid
from tea_help import read_report

TEA_VERSION = re.compile(rf"^  tea-version: (v{SEMVER})$", re.M)
SKILL_VERSION = re.compile(rf"^  version: ({SEMVER})$", re.M)
GIT_AUTH = ("-c", "credential.helper=", "-c", "credential.helper=!gh auth git-credential")
UPDATE_BRANCH = re.compile(rf"automation/tea-docs-(v{SEMVER})-[0-9]+-[0-9]+")
DIFF_FLAGS = ("--no-ext-diff", "--no-textconv", "--no-renames")
RELEASE_FILES = ("README.md", "CHANGELOG.md")
CI_WAIT_SECONDS = 12 * 60
CI_POLL_SECONDS = 10


def run(*command, input=None, cwd=None):
    data = input.encode("utf-8") if input is not None else None
    result = subprocess.run(command, input=data, cwd=cwd, capture_output=True, timeout=150)
    if result.returncode:
        raise ValueError(f"{command[0]} failed: {result.stderr.decode('utf-8', 'replace').strip()!r}")
    return result.stdout.decode("utf-8")


def sha(value):
    return valid(r"[0-9a-f]{40}", value, "commit SHA")


def target():
    return tag(os.environ["TEA_TARGET"])


def baseline(read):
    version, = TEA_VERSION.findall(frontmatter(read(SKILL)))
    return version


def output(**values):
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as file:
        for name, value in values.items():
            print(f"{name}={value}", file=file)


def working(path):
    return Path(path).read_bytes().decode("utf-8")


def detect():
    require_current_base()
    previous, latest = baseline(working), upstream.latest_tag()
    print(f"Documented baseline: {previous}; latest stable: {latest}")
    if parts(latest) > parts(previous):
        output(target=latest)


def preview():
    evidence = upstream.upstream_evidence(baseline(working), target())
    lines = evidence["source_diff"].splitlines()
    files = sum(line.startswith("diff --git ") for line in lines)
    print(f"{files} upstream CLI source/dependency files changed ({len(lines)} diff lines).")
    print(f"{UPSTREAM}/compare/{evidence['previous_tea']}...{evidence['next_tea']}")


def replace_once(text, old, new):
    first = text.find(old)
    if not old or old == new or first < 0 or text.find(old, first + 1) != -1:
        raise ValueError("Replacement must change exactly one occurrence")
    return text.replace(old, new, 1)


def frontmatter(text):
    match = FRONTMATTER.match(text)
    if not match:
        raise ValueError("Missing skill frontmatter")
    return match[0]


def doc_paths():
    return [SKILL.as_posix(), *(path.as_posix() for path in sorted(SKILL.parent.glob("references/*.md")))]


def edit_docs(documents, edits):
    if not isinstance(edits, list):
        raise ValueError("Model edits must be a list")
    updated = documents.copy()
    for edit in edits:
        if not isinstance(edit, dict) or set(edit) != {"path", "old", "new"}:
            raise ValueError("Each edit must contain exactly a path, old text, and new text")
        path, old, new = (edit[key] for key in ("path", "old", "new"))
        if not all(isinstance(s, str) for s in (path, old, new)) or path not in documents:
            raise ValueError("Edits must be literal replacements in existing skill Markdown")
        updated[path] = replace_once(updated[path], old, new)
        validate_markdown(updated[path])
    skill = updated[SKILL.as_posix()]
    if frontmatter(skill) != frontmatter(documents[SKILL.as_posix()]):
        raise ValueError("Keep skill frontmatter unchanged")
    return updated


def release_text(read, latest, day):
    header = frontmatter(read(SKILL))
    previous, = TEA_VERSION.findall(header)
    version, = SKILL_VERSION.findall(header)
    major, minor, patch = parts(version)
    next_version = f"{major}.{minor}.{patch + 1}"
    readme = replace_once(read("README.md"), f'skill-{version}-green.svg" alt="skill: {version}"',
                          f'skill-{next_version}-green.svg" alt="skill: {next_version}"')
    readme = replace_once(readme, f'reviewed_against-tea_{previous[1:]}-blue.svg" alt="docs reviewed against tea {previous[1:]}"',
                          f'reviewed_against-tea_{latest[1:]}-blue.svg" alt="docs reviewed against tea {latest[1:]}"')
    readme = replace_once(readme, f'docs reviewed against tea **{previous[1:]}**',
                          f'docs reviewed against tea **{latest[1:]}**')
    preamble, sep, history = read("CHANGELOG.md").partition("\n## [")
    if not sep:
        raise ValueError("Missing changelog release history")
    changelog = (f"{preamble}\n## [{next_version}] - {day}\n\n"
                 f"- Reviewed CLI documentation against tea {latest}. "
                 f"See the [upstream changes]({UPSTREAM}/compare/{previous}...{latest}).\n"
                 f"{sep}{history}")
    header = replace_once(header, f"  version: {version}\n", f"  version: {next_version}\n")
    header = replace_once(header, f"  tea-version: {previous}\n", f"  tea-version: {latest}\n")
    return next_version, {
        "README.md": readme,
        "CHANGELOG.md": changelog,
        SKILL.as_posix(): header,
    }


def propose():
    latest = target()
    evidence = upstream.upstream_evidence(baseline(working), latest)
    documents = {path: working(path) for path in doc_paths()}
    if evidence["source_diff"] or evidence["release_notes"].strip():
        edits = upstream.model(upstream.EDITOR, {**evidence, "documents": documents})["edits"]
        updated = edit_docs(documents, edits)
    else:
        print("No upstream CLI diff or release notes; updating release metadata only.")
        updated = documents.copy()
    require_lint(updated)
    _, metadata = release_text(working, latest, datetime.now(timezone.utc).date())
    path = SKILL.as_posix()
    updated[path] = metadata[path] + updated[path][len(frontmatter(updated[path])):]
    updated.update({key: value for key, value in metadata.items() if key != path})
    for path, text in updated.items():
        if documents.get(path) != text:
            Path(path).write_text(text, encoding="utf-8")
    run("git", "diff", "--check")


def github(endpoint, *options, method=None, data=None):
    repo = os.environ["GITHUB_REPOSITORY"]
    if method or data is not None:
        options += ("--method", method or "POST")
    if data is not None:
        options += ("--input", "-")
    return json.loads(run("gh", "api", f"repos/{repo}/{endpoint}", *options,
                          input=json.dumps(data) if data is not None else None))


def require_current_base():
    base = quote(os.environ["TEA_BASE"])
    live = github(f"git/ref/heads/{base}")["object"]["sha"]
    if live != run("git", "rev-parse", "HEAD").strip():
        raise ValueError("The default branch advanced; start a fresh run on the current default branch")


def proposal_target(pr):
    match = UPDATE_BRANCH.fullmatch(pr["head"]["ref"])
    author = (pr["user"] or {}).get("login", "")
    repo = (pr["head"]["repo"] or {}).get("full_name", "")
    if (match and author.casefold() == os.environ["UPDATE_BOT"].casefold()
            and repo.casefold() == os.environ["GITHUB_REPOSITORY"].casefold()
            and pr["base"]["ref"] == os.environ["TEA_BASE"]):
        return match[1]


def existing():
    if not os.getenv("UPDATE_BOT"):
        raise ValueError("Set UPDATE_BOT to the GitHub login that opens update PRs")
    pages = github("pulls", "--paginate", "--slurp", "-f", "state=open",
                   "-f", f"base={os.environ['TEA_BASE']}", "-F", "per_page=100", method="GET")
    previous, latest = parts(baseline(working)), parts(target())
    proposals = [(pr, version) for page in pages for pr in page
                 if (version := proposal_target(pr)) and previous < parts(version) <= latest]
    if len(proposals) > 1:
        numbers = ", ".join(f"#{int(pr['number'])}" for pr, _ in proposals)
        raise ValueError(f"Multiple active update PRs: {numbers}; leave only one open")
    if proposals:
        (pr, version), = proposals
        if pr["draft"]:
            raise ValueError(f"Update PR #{int(pr['number'])} is a draft; mark it ready or close it")
        output(pr=int(pr["number"]), target=version)


def open_pr():
    require_current_base()
    if run("gh", "api", "user", "--jq", ".login").strip().casefold() != os.environ["UPDATE_BOT"].casefold():
        raise ValueError("UPDATE_TOKEN must belong to UPDATE_BOT")
    latest = target()
    branch = f"automation/tea-docs-{latest}-{os.environ['GITHUB_RUN_ID']}-{os.environ['GITHUB_RUN_ATTEMPT']}"
    run("git", "-c", "user.name=tea skill maintenance", "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
        "commit", "-m", f"docs: review Gitea skill against tea {latest}", "--", *RELEASE_FILES, *doc_paths())
    run("git", *GIT_AUTH, "push", f"--force-with-lease=refs/heads/{branch}:", "origin", f"HEAD:refs/heads/{branch}")
    pr = github("pulls", data={
        "head": branch,
        "base": os.environ["TEA_BASE"],
        "title": f"docs: review Gitea skill against tea {latest}",
        "body": f"Scheduled skill update. [Upstream release]({UPSTREAM}/releases/tag/{latest}).",
    })
    output(pr=int(pr["number"]))
    print(pr["html_url"])


def pull_number():
    return int(os.environ["TEA_PR"])


def proposal():
    pr = github(f"pulls/{pull_number()}")
    if proposal_target(pr) != target():
        raise ValueError("Expected an update PR for this tea version from the configured author")
    return pr


def require_open(pr):
    if pr["state"] != "open" or pr["draft"]:
        raise ValueError("Expected an open, ready update PR")


def checked_head():
    require_current_base()
    pr = proposal()
    require_open(pr)
    return sha(pr["head"]["sha"])


def validated_update(head, paths):
    run("git", "merge-base", "--is-ancestor", "HEAD", head)
    changed = set(run("git", "diff", *DIFF_FLAGS, "--name-only", "-z", "HEAD", head).split("\0")) - {""}
    allowed = {*paths, *RELEASE_FILES}
    if changed - allowed or run("git", "diff", *DIFF_FLAGS, "--summary", "HEAD", head):
        raise ValueError("Update PR may only modify existing allowlisted Markdown without mode changes")
    run("git", "diff", *DIFF_FLAGS, "--check", "HEAD", head)
    candidate = {path: run("git", "show", f"{head}:{path}") for path in sorted(allowed)}
    for path in changed:
        validate_markdown(candidate[path])
    heading = re.search(rf"^## \[{SEMVER}\] - (\d{{4}}-\d{{2}}-\d{{2}})$", candidate["CHANGELOG.md"], re.M)
    if not heading:
        raise ValueError("Update PR needs a dated skill release in the changelog")
    version, expected = release_text(working, target(), datetime.fromisoformat(heading[1]).date())
    skill = candidate[SKILL.as_posix()]
    if (frontmatter(skill) != expected[SKILL.as_posix()]
            or any(candidate[path] != expected[path] for path in RELEASE_FILES)):
        raise ValueError("Update PR does not match the expected version, baseline, or skill frontmatter")
    require_lint({path: candidate[path] for path in paths})
    return version, candidate


def review():
    previous, latest = baseline(working), target()
    observed_help = read_report(os.getenv("TEA_CLI_REPORT"), previous, latest)
    head = checked_head()
    run("git", *GIT_AUTH, "fetch", "--quiet", "--no-tags", "origin", f"refs/pull/{pull_number()}/head")
    if run("git", "rev-parse", "FETCH_HEAD").strip() != head:
        raise ValueError("PR head changed before review")
    paths = doc_paths()
    version, candidate = validated_update(head, paths)
    diff = run("git", "diff", *DIFF_FLAGS, "HEAD", head, "--", *paths)
    answer = upstream.model(upstream.REVIEWER, {
        **upstream.upstream_evidence(previous, latest),
        "proposed_documents": {path: candidate[path] for path in paths},
        "doc_diff": diff,
        "observed_cli_help": observed_help,
    })
    verdict, summary = answer["verdict"], answer["summary"]
    if verdict not in ("approve", "request_changes") or not isinstance(summary, str) or not summary.strip():
        raise ValueError("Reviewer must give an explicit verdict and nonempty findings")
    if checked_head() != head:
        raise ValueError("PR head changed during review")
    event = "APPROVE" if verdict == "approve" else "REQUEST_CHANGES"
    posted = github(f"pulls/{pull_number()}/reviews", data={
        "event": event,
        "commit_id": head,
        "body": "Independent AI review of the tea skill update:\n\n" +
                "\n".join(f"    {line}" for line in summary.strip()[:4000].splitlines()),
    })
    if posted["commit_id"] != head or posted["state"] != {"APPROVE": "APPROVED", "REQUEST_CHANGES": "CHANGES_REQUESTED"}[event]:
        raise ValueError("GitHub did not record the requested review on the audited commit")
    print(f"Review: {event}")
    if event == "APPROVE":
        output(approved_head=head, approved_tree=sha(run("git", "rev-parse", f"{head}^{{tree}}").strip()),
               review_id=int(posted["id"]), version=version)


def release_tag():
    return "v" + valid(SEMVER, os.environ["TEA_VERSION"], "skill version")


def tag_object(name):
    matches = github(f"git/matching-refs/tags/{name}")
    return next((entry["object"] for entry in matches if entry["ref"] == f"refs/tags/{name}"), None)


def wait_for_ci(head, branch):
    repo = os.environ["GITHUB_REPOSITORY"].casefold()
    deadline = monotonic() + CI_WAIT_SECONDS
    print(f"Waiting for CI on PR head {head}", flush=True)
    while True:
        runs = github("actions/workflows/ci.yml/runs", "-f", "event=pull_request",
                      "-f", f"branch={branch}", "-f", f"head_sha={head}", "-F", "per_page=20",
                      method="GET")["workflow_runs"]
        # GitHub orders workflow runs newest first. Ignore runs for other revisions or forks.
        current = next((run for run in runs
                        if run["event"] == "pull_request" and run["head_sha"] == head
                        and run["head_branch"] == branch
                        and (run["head_repository"] or {}).get("full_name", "").casefold() == repo), None)
        if current and current["status"] == "completed":
            if current["conclusion"] != "success":
                raise ValueError(f"CI concluded {current['conclusion']} for approved head {head}; refusing to merge")
            print(f"CI passed on reviewed head {head}", flush=True)
            return
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise ValueError(f"Timed out waiting for CI on approved head {head}; refusing to merge")
        sleep(min(CI_POLL_SECONDS, remaining))


def approved_proposal(head):
    pr = proposal()
    if pr["head"]["sha"] != head:
        raise ValueError("PR no longer points to the approved commit")
    approval = github(f"pulls/{pull_number()}/reviews/{int(os.environ['TEA_REVIEW_ID'])}")
    if approval["state"] != "APPROVED" or approval["commit_id"] != head:
        raise ValueError("The exact-head approval is no longer active")
    return pr


def merge():
    head = sha(os.environ["TEA_APPROVED_HEAD"])
    pr = approved_proposal(head)
    if not pr["merged"]:
        require_open(pr)
        require_current_base()
        wait_for_ci(head, pr["head"]["ref"])
        pr = approved_proposal(head)
    if pr["merged"]:
        output(commit=sha(pr["merge_commit_sha"]))
        return
    require_open(pr)
    if tag_object(release_tag()) is not None:
        raise ValueError("The proposed skill version is already tagged; refusing to merge")
    require_current_base()
    result = github(f"pulls/{pull_number()}/merge", method="PUT", data={"sha": head, "merge_method": "squash"})
    if not result["merged"]:
        raise ValueError("GitHub did not merge the PR; check branch requirements")
    output(commit=sha(result["sha"]))


def publish():
    name = release_tag()
    commit = sha(os.environ["TEA_MERGE_COMMIT"])
    reviewed_tree = sha(os.environ["TEA_APPROVED_TREE"])
    if github(f"git/commits/{commit}")["tree"]["sha"] != reviewed_tree:
        raise ValueError("Merged tree differs from the reviewed tree; refusing to publish")
    current = tag_object(name)
    if current is not None and (current["type"] != "commit" or current["sha"] != commit):
        raise ValueError("Release tag already points somewhere else; refusing to publish")
    pages = github("releases", "--paginate", "--slurp", "-F", "per_page=100", method="GET")
    release = next((entry for page in pages for entry in page if entry["tag_name"] == name), None)
    if release is not None:
        if release["draft"] or release["prerelease"] or current is None:
            raise ValueError("Existing release is not a published stable release of the reviewed commit")
        print(f"Already published {name} at {commit}")
        return
    if current is None:
        github("git/refs", data={"ref": f"refs/tags/{name}", "sha": commit})
    changelog = f"{os.environ['GITHUB_SERVER_URL']}/{os.environ['GITHUB_REPOSITORY']}/blob/{commit}/CHANGELOG.md"
    github("releases", data={
        "tag_name": name,
        "target_commitish": commit,
        "name": name,
        "body": f"Gitea skill documentation reviewed against tea {target()}. See the [changelog]({changelog}).",
    })
    print(f"Published {name} at {commit}")


if __name__ == "__main__":
    commands = {"detect": detect, "preview": preview, "existing": existing, "propose": propose,
                "open": open_pr, "review": review, "merge": merge, "publish": publish}
    try:
        commands[sys.argv[1]]()
    except (ValueError, KeyError, TypeError, OSError, BadZipFile, subprocess.SubprocessError) as error:
        sys.exit(f"Tea skill maintenance stopped: {str(error)!r}")
