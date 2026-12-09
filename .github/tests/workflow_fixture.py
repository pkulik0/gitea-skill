"""Local-only upstream, model and GitHub fixtures for the real Actions YAML."""

import argparse
import hashlib
import io
import json
import lzma
import os
import re
import ssl
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from zipfile import ZipFile

REPOSITORY = "fixture/tea-skill"
MODEL = "gemini-4-hydrogen"
MODEL_HOST = "generativelanguage.googleapis.com"
MODEL_PATH = "/v1beta/openai"
UPDATE_TOKEN, ACTIONS_TOKEN, AI_KEY = "fixture-pr-token", "fixture-actions-token", "fixture-model-key"
HOST = "actions-fixture.test"
BASELINE_TEXT = "Local workflow fixture: status documentation pending."
UPDATED_TEXT = "`tea logins status` shows login status."
CLI_PATH = "tea logins status"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def git(repo, *args, input=None, env=None):
    return subprocess.run(("git", "-C", repo, *args), input=input, text=True, env=env,
                          stdout=subprocess.PIPE, check=True).stdout.strip()


def cli_archive(version, has_status):
    # The fixture recognizes only --version and help requests, like the real probe's contract.
    status = "printf 'COMMANDS:\\n   status  Show status\\n'" if has_status else ":"
    script = f"""#!/bin/sh
case "$*" in
  --version) echo 'Version: {version[1:]}' ;;
  --help) printf 'USAGE:\\n   tea [command]\\nCOMMANDS:\\n   logins, login  Manage logins\\n' ;;
  'logins --help') printf 'USAGE:\\n   tea logins [command]\\n'; {status} ;;
  'logins status --help') printf 'USAGE:\\n   tea logins status [options]\\nOPTIONS:\\n   --output string  Output format\\n' ;;
  *) exit 1 ;;
esac
"""
    return lzma.compress(script.encode())


def source_archive(version, has_status):
    major = int(version[1:].split(".", 1)[0])
    module = f"gitea.dev/tea/v{major}" if major >= 2 else "gitea.dev/tea"
    prefix = f"{module}@{version}"
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr(f"{prefix}/main.go", "package main\n")
        archive.writestr(f"{prefix}/cmd/login.go", "package cmd\n" + ("var Status = true\n" if has_status else ""))
    return f"/{module}/@v/{version}.zip", data.getvalue()


class UpstreamFixture:
    def __init__(self, previous, target, verdict):
        self.verdict = verdict
        self.calls = []
        self.downloads = []
        self.responses = {}
        for version in (previous, target):
            release = json.dumps({"tag_name": version, "draft": False, "prerelease": False,
                                  "body": "Adds login status." if version == target else ""}).encode()
            self.responses[("gitea.com", f"/api/v1/repos/gitea/tea/releases/tags/{version}")] = release
            if version == target:
                self.responses[("gitea.com", "/api/v1/repos/gitea/tea/releases/latest")] = release
            prefix = f"/gitea/tea/releases/download/{version}"
            asset = f"tea-{version[1:]}-linux-amd64.xz"
            compressed = cli_archive(version, version == target)
            self.responses[("gitea.com", f"{prefix}/{asset}")] = compressed
            self.responses[("gitea.com", f"{prefix}/checksums.txt")] = (
                f"{hashlib.sha256(compressed).hexdigest()}  {asset}\n".encode())
            path, data = source_archive(version, version == target)
            self.responses[("proxy.golang.org", path)] = data

    def reply(self, request):
        require(request["model"] == MODEL, f"Unexpected model {request['model']}")
        content = json.loads(request["messages"][-1]["content"])
        require("var Status = true" in content["source_diff"], "Model did not receive the source diff")
        if "documents" in content:
            self.calls.append("update")
            require(BASELINE_TEXT in content["documents"]["skills/gitea/SKILL.md"], "Writer did not get baseline text")
            answer = {"edits": [{"path": "skills/gitea/SKILL.md", "old": BASELINE_TEXT, "new": UPDATED_TEXT}]}
        else:
            self.calls.append("review")
            require(UPDATED_TEXT in content["doc_diff"], "Reviewer did not get the proposed edit")
            observed = content["observed_cli_help"]
            require(CLI_PATH in observed["target_help"] and observed["previous_help_where_different"][CLI_PATH] is None,
                    "Reviewer did not get the observed command addition")
            answer = {"verdict": self.verdict, "summary": "Fixture checked observed help for login status."}
        return json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(answer)}}]}).encode()


class FixtureProxy(BaseHTTPRequestHandler):
    """Terminate CONNECT locally. This server cannot forward external traffic."""

    def log_message(self, *_):
        pass

    def do_CONNECT(self):
        if self.path not in {f"{name}:443" for name in (MODEL_HOST, "gitea.com", "proxy.golang.org")}:
            self.send_error(403, "Unexpected fixture origin")
            return
        self.send_response_only(200, "Connection established")
        self.end_headers()
        with self.server.tls.wrap_socket(self.connection, server_side=True) as connection:
            type(self)(connection, self.client_address, self.server)

    def respond(self, data):
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        fixture = self.server.fixture
        key = self.headers["Host"], self.path
        data = fixture.responses.get(key)
        if data is None:
            self.send_error(404, "Unexpected upstream fixture path")
            return
        if self.path.endswith(".xz"):
            fixture.downloads.append(self.path.rsplit("/", 1)[-1])
        self.respond(data)

    def do_POST(self):
        if (self.headers["Host"], self.path, self.headers["Authorization"]) != (
                MODEL_HOST, f"{MODEL_PATH}/chat/completions", f"Bearer {AI_KEY}"):
            self.send_error(403, "Unexpected model request")
            return
        try:
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.respond(self.server.fixture.reply(body))
        except (ValueError, KeyError) as error:
            self.send_error(422, str(error))


def proxy(root, fixture):
    cert, key = root / "fixture.crt", root / "fixture.key"
    subprocess.run(("openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-subj", f"/CN={HOST}", "-addext", f"subjectAltName=DNS:{MODEL_HOST},DNS:gitea.com,DNS:proxy.golang.org",
                    "-keyout", key, "-out", cert), check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)
    server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureProxy)
    server.tls, server.fixture = tls, fixture
    return server, cert


class GithubFixture:
    def __init__(self, repo, state):
        self.repo, self.state = repo, state

    def pr(self):
        return self.state["pr"]

    def call(self, endpoint, method, data, token, fields):
        require(token in {ACTIONS_TOKEN, UPDATE_TOKEN}, "Unexpected GitHub credential")
        if endpoint == "user" and method == "GET" and token == UPDATE_TOKEN:
            return {"login": "update-bot"}
        prefix = f"repos/{REPOSITORY}/"
        require(endpoint.startswith(prefix), f"Unexpected GitHub repository: {endpoint}")
        path = endpoint.removeprefix(prefix)
        if method != "GET":
            require(token == (UPDATE_TOKEN if path == "pulls" else ACTIONS_TOKEN), "Wrong GitHub identity for write")
        if (method, path) == ("GET", "git/ref/heads/main"):
            return {"object": {"sha": git(self.repo, "rev-parse", "refs/heads/main")}}
        if (method, path) == ("GET", "pulls"):
            return [self.pr()] if "pr" in self.state and not self.pr()["merged"] else []
        if (method, path) == ("POST", "pulls"):
            branch = data["head"]
            require(re.fullmatch(r"automation/tea-docs-v[0-9.]+-[0-9]+-[0-9]+", branch), "Unexpected proposal branch")
            require(data["base"] == "main" and "pr" not in self.state, "Unexpected proposal")
            head = git(self.repo, "rev-parse", "refs/heads/" + branch)
            git(self.repo, "update-ref", "refs/pull/42/head", head)
            self.state["pr"] = {"number": 42, "state": "open", "draft": False, "merged": False,
                                "user": {"login": "update-bot"}, "base": {"ref": "main"},
                                "head": {"ref": branch, "repo": {"full_name": REPOSITORY}, "sha": head},
                                "html_url": f"https://{HOST}/{REPOSITORY}/pull/42"}
            return self.pr()
        if (method, path) == ("GET", "pulls/42"):
            return self.pr()
        if (method, path) == ("POST", "pulls/42/reviews"):
            head = self.pr()["head"]["sha"]
            require(data["commit_id"] == head and "review" not in self.state, "Review must pin the current head")
            state = {"APPROVE": "APPROVED", "REQUEST_CHANGES": "CHANGES_REQUESTED"}[data["event"]]
            self.state["review"] = {"id": 81, "state": state, "commit_id": head}
            return self.state["review"]
        if (method, path) == ("GET", "pulls/42/reviews/81"):
            return self.state["review"]
        if (method, path) == ("GET", "actions/workflows/ci.yml/runs"):
            head = self.pr()["head"]
            require(fields.get("event") == "pull_request" and fields.get("head_sha") == head["sha"]
                    and fields.get("branch") == head["ref"], "Check CI only on the approved PR branch and commit")
            return {"workflow_runs": [{
                "event": "pull_request", "head_sha": head["sha"], "head_branch": head["ref"],
                "head_repository": head["repo"], "status": "completed", "conclusion": os.environ["FIXTURE_CI_RESULT"],
            }]}
        if (method, path) == ("PUT", "pulls/42/merge"):
            head = self.pr()["head"]["sha"]
            require(data == {"sha": head, "merge_method": "squash"} and self.state["review"]["state"] == "APPROVED",
                    "Merge must pin an approved head")
            base = git(self.repo, "rev-parse", "refs/heads/main")
            tree = git(self.repo, "rev-parse", f"{head}^{{tree}}")
            merge = git(self.repo, "commit-tree", tree, "-p", base, "-m", "Squash fixture PR")
            git(self.repo, "update-ref", "refs/heads/main", merge, base)
            self.pr().update(state="closed", merged=True, merge_commit_sha=merge)
            return {"merged": True, "sha": merge}
        if method == "GET" and path.startswith("git/commits/"):
            return {"tree": {"sha": git(self.repo, "rev-parse", f"{path.split('/')[-1]}^{{tree}}")}}
        if method == "GET" and path.startswith("git/matching-refs/tags/"):
            return [{"ref": ref, "object": {"type": "commit", "sha": sha}}
                    for sha, ref in map(str.split, git(self.repo, "for-each-ref", "refs/tags").splitlines())]
        if (method, path) == ("POST", "git/refs"):
            require(re.fullmatch(r"refs/tags/v[0-9.]+", data["ref"]), "Unexpected release ref")
            require(data["sha"] == self.pr()["merge_commit_sha"], "Tag must point to the squash commit")
            git(self.repo, "update-ref", data["ref"], data["sha"], "0" * 40)
            return {"ref": data["ref"]}
        if (method, path) == ("GET", "releases"):
            return [self.state["release"]] if "release" in self.state else []
        if (method, path) == ("POST", "releases"):
            require("release" not in self.state, "Unexpected duplicate release")
            sha = git(self.repo, "rev-parse", "refs/tags/" + data["tag_name"])
            require(data["target_commitish"] == sha == self.pr()["merge_commit_sha"], "Release must use the merged tag")
            self.state["release"] = data
            return data
        raise ValueError(f"Unexpected GitHub API call: {method} {endpoint}")


def gh(argv):
    require(argv[0] == "api", "The fixture supports only gh api")
    parser = argparse.ArgumentParser()
    parser.add_argument("endpoint")
    parser.add_argument("--method", default="GET")
    parser.add_argument("--paginate", action="store_true")
    parser.add_argument("--slurp", action="store_true")
    parser.add_argument("-f", "-F", action="append")
    parser.add_argument("--input", choices=["-"])
    parser.add_argument("--jq", choices=[".login"])
    args = parser.parse_args(argv[1:])
    state_file = Path(os.environ["FIXTURE_STATE"])
    state = json.loads(state_file.read_text())
    fixture = GithubFixture(os.environ["FIXTURE_BARE_REPO"], state)
    fields = dict(field.split("=", 1) for field in (args.f or []))
    result = fixture.call(args.endpoint, args.method, json.load(sys.stdin) if args.input else None,
                          os.environ["GH_TOKEN"], fields)
    if args.method != "GET":
        state_file.write_text(json.dumps(state), encoding="utf-8")
    print(result["login"] if args.jq else json.dumps([result] if args.slurp else result))


if __name__ == "__main__":
    try:
        gh(sys.argv[1:])
    except (ValueError, KeyError) as error:
        sys.exit(f"Local gh fixture: {error}")
