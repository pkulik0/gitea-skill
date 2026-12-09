"""Run the production tea workflow in act against disposable local fixtures."""

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from threading import Thread

from workflow_fixture import (
    ACTIONS_TOKEN, AI_KEY, BASELINE_TEXT, MODEL, MODEL_HOST, MODEL_PATH, REPOSITORY, UPDATED_TEXT,
    UPDATE_TOKEN, UpstreamFixture, git, proxy, require,
)

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = Path(".github/workflows/tea-maintenance.yml")
SKILL = Path("skills/gitea/SKILL.md")
SCENARIOS = ("approve", "request_changes", "ci_failure", "check_only")
CHECKOUT = """name: Checkout fixture snapshot
description: Check out the exact workflow snapshot in the disposable host worktree
inputs:
  persist-credentials:
    description: Ignored for local file-only transport
  fetch-depth:
    description: Ignored for the initialized local worktree
runs:
  using: composite
  steps:
    - shell: bash
      run: |
        case "$GITHUB_WORKSPACE" in
          "$FIXTURE_CACHE"/*/hostexecutor) ;;
          *) echo "Unexpected fixture checkout path: $GITHUB_WORKSPACE" >&2; exit 1 ;;
        esac
        git clone --quiet --no-checkout "$FIXTURE_BARE_REPO" "$GITHUB_WORKSPACE"
        git -C "$GITHUB_WORKSPACE" -c advice.detachedHead=false checkout --detach "$FIXTURE_BASE"
"""


def fixture_env(root):
    docker_host = os.getenv("DOCKER_HOST") or subprocess.check_output(
        ("docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"), text=True).strip()
    require(docker_host.startswith("unix://"), "The test needs a local Docker daemon (Unix socket)")
    for directory in ("home", "tmp", "bin"):
        (root / directory).mkdir()
    path = os.environ.get("PATH", os.defpath)
    identity = {"NAME": "Actions fixture", "EMAIL": "actions-fixture@example.invalid"}
    return {
        "PATH": f"{root / 'bin'}{os.pathsep}{path}", "HOME": str(root / "home"),
        "XDG_CONFIG_HOME": str(root / "home"), "TMPDIR": str(root / "tmp"),
        "DOCKER_HOST": docker_host, "PYTHONDONTWRITEBYTECODE": "1",
        "GIT_ALLOW_PROTOCOL": "file", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
        **{f"GIT_{role}_{key}": value for role in ("AUTHOR", "COMMITTER") for key, value in identity.items()},
    }


def prepare(root, env):
    work, bare = root / "worktree", root / "origin.git"
    work.mkdir()
    for path in (WORKFLOW, Path("README.md"), Path("CHANGELOG.md")):
        (work / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / path, work / path)
    shutil.copytree(ROOT / SKILL.parent, work / SKILL.parent)
    scripts = Path(".github/scripts")
    shutil.copytree(ROOT / scripts, work / scripts, ignore=shutil.ignore_patterns("test_*", "__pycache__"))
    with (work / SKILL).open("a", encoding="utf-8") as file:
        file.write(f"\n{BASELINE_TEXT}\n")
    git(work, "init", "-qb", "main", env=env)
    git(work, "add", "--all", env=env)
    git(work, "commit", "-qm", "Baseline fixture", env=env)
    base = git(work, "rev-parse", "HEAD", env=env)
    git(root, "clone", "--quiet", "--bare", str(work), str(bare), env=env)
    url = f"https://github.com/{REPOSITORY}.git"
    git(work, "remote", "add", "origin", url, env=env)
    git(work, "config", f"url.{bare.as_uri()}.insteadOf", url, env=env)
    require(git(work, "remote", "get-url", "origin", env=env) == bare.as_uri(), "Git remote is not local")

    checkout = root / "checkout"
    checkout.mkdir()
    (checkout / "action.yml").write_text(CHECKOUT, encoding="utf-8")
    refs = set(re.findall(r"uses: actions/checkout@([a-f0-9]{40})\b", (work / WORKFLOW).read_text()))
    require(len(refs) == 1, "Expected one pinned actions/checkout ref for the local override")
    ref, = refs
    wrapper = root / "bin" / "gh"
    command = shlex.join((sys.executable, str(Path(__file__).with_name("workflow_fixture.py"))))
    wrapper.write_text(f'#!/bin/sh\nexec {command} "$@"\n', encoding="utf-8")
    wrapper.chmod(0o755)
    (root / "github.json").write_text("{}\n", encoding="utf-8")
    env.update(FIXTURE_CACHE=str(root / "cache"), FIXTURE_BASE=base, FIXTURE_BARE_REPO=str(bare),
               FIXTURE_STATE=str(root / "github.json"))
    return work, bare, base, f"actions/checkout@{ref}={checkout}"


def verify(scenario, bare, base, env, fixture, previous, target, version):
    state = json.loads(Path(env["FIXTURE_STATE"]).read_text())
    observed_assets = [f"tea-{tag[1:]}-linux-amd64.xz" for tag in (previous, target)]
    require(fixture.downloads == observed_assets, f"Expected both release help probes; saw {fixture.downloads}")
    current = git(bare, "rev-parse", "refs/heads/main", env=env)
    tags = git(bare, "for-each-ref", "--format=%(refname)", "refs/tags", env=env)
    if scenario == "check_only":
        heads = git(bare, "for-each-ref", "--format=%(refname)", "refs/heads", env=env)
        require(not fixture.calls and not state and current == base and not tags and heads == "refs/heads/main",
                "Check-only made a write or used AI")
        return
    require(fixture.calls == ["update", "review"], f"Unexpected model calls: {fixture.calls}")
    pr, review = state["pr"], state["review"]
    head = pr["head"]["sha"]
    skill = git(bare, "show", f"{head}:{SKILL}", env=env)
    require(review["commit_id"] == head and UPDATED_TEXT in skill and BASELINE_TEXT not in skill
            and f"  version: {version}\n" in skill and f"  tea-version: {target}\n" in skill,
            "Expected review of the proposed documentation and version bump")
    if scenario == "request_changes":
        require(review["state"] == "CHANGES_REQUESTED" and not pr["merged"] and "release" not in state
                and current == base and not tags, "Rejected docs reached the default branch or a release")
        return
    if scenario == "ci_failure":
        require(review["state"] == "APPROVED" and not pr["merged"] and "release" not in state
                and current == base and not tags, "Approved docs merged despite failed CI")
        return
    tag = f"refs/tags/v{version}"
    require(review["state"] == "APPROVED" and pr["merged"] and current == pr["merge_commit_sha"] != head,
            "Approved head was not squash-merged")
    require(tags == tag and git(bare, "rev-parse", tag, env=env) == current
            and state["release"]["tag_name"] == f"v{version}" and state["release"]["target_commitish"] == current,
            "Release does not point to the approved squash commit")


def exercise(act, scenario):
    text = (ROOT / SKILL).read_text(encoding="utf-8")
    previous = re.search(r"(?m)^  tea-version: (v[0-9.]+)$", text)[1]
    major, minor, _ = map(int, previous[1:].split("."))
    target = f"v{major}.{minor + 1}.0"
    major, minor, patch = map(int, re.search(r"(?m)^  version: ([0-9.]+)$", text)[1].split("."))
    version = f"{major}.{minor}.{patch + 1}"
    with tempfile.TemporaryDirectory(prefix="tea-act-") as temporary:
        root = Path(temporary).resolve()
        env = fixture_env(root)
        work, bare, base, checkout = prepare(root, env)
        event = root / "event.json"
        owner, name = REPOSITORY.split("/")
        event.write_text(json.dumps({"ref": "refs/heads/main", "after": base,
                                     "repository": {"name": name, "full_name": REPOSITORY, "default_branch": "main",
                                                    "owner": {"login": owner}}}), encoding="utf-8")
        fixture = UpstreamFixture(previous, target, "approve" if scenario == "ci_failure" else scenario)
        env["FIXTURE_CI_RESULT"] = "failure" if scenario == "ci_failure" else "success"
        server, cert = proxy(root, fixture)
        env.update(SSL_CERT_FILE=str(cert), HTTPS_PROXY=f"http://127.0.0.1:{server.server_port}",
                   HTTP_PROXY=f"http://127.0.0.1:{server.server_port}")
        command = [act, "workflow_dispatch" if scenario == "check_only" else "schedule",
                   "--workflows", str(WORKFLOW), "--eventpath", str(event), "--platform", "ubuntu-latest=-self-hosted",
                   "--no-skip-checkout", "--local-repository", checkout, "--action-offline-mode", "--no-cache-server",
                   "--action-cache-path", str(root / "cache"), "--env", f"GITHUB_REPOSITORY={REPOSITORY}",
                   "--var", "UPDATE_BOT=update-bot", "--var", f"AI_BASE_URL=https://{MODEL_HOST}{MODEL_PATH}",
                   "--var", f"UPDATE_MODEL={MODEL}", "--var", f"REVIEW_MODEL={MODEL}",
                   "--var", "AUTO_PUBLISH=true", "--secret", f"AI_API_KEY={AI_KEY}",
                   "--secret", f"GITHUB_TOKEN={ACTIONS_TOKEN}", "--secret", f"UPDATE_TOKEN={UPDATE_TOKEN}"]
        if scenario == "check_only":
            command.extend(("--input", "check_only=true"))
        with server:
            worker = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
            worker.start()
            try:
                result = subprocess.run(command, cwd=work, env=env, text=True, stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, timeout=180)
                try:
                    if scenario == "ci_failure":
                        require(result.returncode != 0 and "CI concluded failure" in result.stdout,
                                "Failed CI should stop the merge job")
                    else:
                        require(result.returncode == 0, f"act exited with status {result.returncode}")
                    verify(scenario, bare, base, env, fixture, previous, target, version)
                except (ValueError, KeyError):
                    print(result.stdout, file=sys.stderr, end="")
                    raise
            finally:
                server.shutdown()
                worker.join()
    print(f"PASS: {scenario}", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--act", default="act", help="path to the nektos/act executable")
    parser.add_argument("--scenario", action="append", choices=SCENARIOS, help="run a particular scenario (repeatable)")
    args = parser.parse_args()
    act = shutil.which(args.act)
    if not act:
        parser.error("nektos/act is required (or pass --act /path/to/act)")
    for scenario in args.scenario or SCENARIOS:
        exercise(act, scenario)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        sys.exit(f"Local Actions test failed: {error}")
