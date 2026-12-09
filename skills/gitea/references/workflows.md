# Gitea workflow recipes

## Contribute from a fork

### Prepare the checkout

```bash
tea repos fork --repo upstream-org/project
tea clone myuser/project && cd project

upstream_url=$(
  tea api /repos/upstream-org/project |
    python3 -c 'import json, sys; print(json.load(sys.stdin)["clone_url"])'
) && git remote add upstream "$upstream_url"

git checkout -b feature/my-change
```

### Open the upstream pull request

After making your changes, check `git status --short` before staging. Use `git add -A` only if all listed changes belong in the pull request. On `tea` v0.16.0, `tea pulls create` and `tea issues create` also support `--description-file` (or piped stdin) and `--output json`.

```bash
git add -A && git commit -m "feat: add new feature"
git push origin feature/my-change

tea pulls create \
  --repo upstream-org/project \
  --base main \
  --head myuser:feature/my-change \
  --title "feat: add new feature" \
  --description $'## Changes\nAdds X feature\n\n## Testing\n- Tested locally'
```

## Publish a release with assets

### Collect changelog commits

Use the latest tag reachable from `main`. For the first release, use `git log main --oneline` instead.

```bash
last_tag=$(git describe --tags --abbrev=0 main) &&
  git log "$last_tag..main" --oneline
```

### Create the release and verify uploads

Check `CHANGELOG.md` and the asset paths before publishing. If `v2.0.0` is already tagged, verify that it points to the intended commit.

```bash
tea releases create \
  --tag v2.0.0 \
  --title "v2.0.0 - Major Release" \
  --note-file CHANGELOG.md \
  --target main \
  --asset ./dist/app-linux-amd64 \
  --asset ./dist/app-darwin-amd64 \
  --asset ./dist/app-windows-amd64.exe
```

If creation fails during upload, check which assets arrived before retrying.

```bash
tea releases ls --output json
tea releases assets ls v2.0.0
```

## Plan a sprint

### Add the milestone and missing labels

```bash
tea milestones create --title "Sprint 23" \
  --description "March 15-29" --deadline 2025-03-29
tea labels ls --output table
```

Run only the commands for missing labels. The issue examples also require an existing `bug` label.

```bash
tea labels create --name "priority:critical" --color "#dc3545"
tea labels create --name "priority:high" --color "#fd7e14"
tea labels create --name "priority:medium" --color "#ffc107"
tea labels create --name "priority:low" --color "#28a745"
```

### Assign issues to the milestone

```bash
tea issues create --title "Implement auth flow" \
  --labels "priority:high" --milestone "Sprint 23" --assignees alice
tea issues create --title "Fix pagination bug" \
  --labels "priority:critical,bug" --milestone "Sprint 23" --assignees bob
tea issues create --title "Update API docs" \
  --labels "priority:medium" --milestone "Sprint 23" --assignees carol

tea milestones issues "Sprint 23"
```

## Review and merge a pull request

### Check out and test the changes

Start from a clean working tree. Run the project's test command after checkout, such as `make test`, `npm test`, or `go test ./...`.

```bash
tea issues ls --kind pulls --labels "needs-review" --output table
tea pulls checkout 42
```

### Record the review

If the changes pass review, approve them:

```bash
tea pulls approve 42
```

Otherwise, request changes with a reason:

```bash
tea pulls reject 42 "Needs tests"
```

### Merge and clean up the feature branch

Verify that required checks and approvals have passed. Use squash only if the repository allows it.

```bash
tea pulls merge --style squash --title "feat: implement feature X (#42)" 42
```

Confirm the merge succeeded before cleanup. `clean` can delete both the local and remote feature branches, so skip it if either branch is still needed.

```bash
tea pulls clean 42
```

## Run a workflow on demand

```bash
tea actions workflows ls
```

Verify that `ci.yml` declares `workflow_dispatch` on `main`. Confirm that you intend to run it with `env=prod` before dispatching.

```bash
tea actions workflows dispatch --ref main --input env=prod --follow ci.yml
```

## Publish a wiki runbook

```bash
tea wiki ls
```

If `Runbook` already exists, edit it instead of creating it.

```bash
tea wiki create --title "Runbook" --content "On-call steps" --message "Add runbook"
tea wiki view Runbook
```

## Batch issue changes

Confirm the repository and review the issue titles and current milestones before editing. The list is paginated; use `--page` to inspect additional pages.

```bash
tea issues ls --state open --fields index,title,milestone --output table
```

### Close selected issues

```bash
tea issues close 10 11 12 13 14
```

### Move issues between labels

Use separate calls: `--add-labels` takes precedence over `--remove-labels` in a single call.

```bash
tea issues edit --add-labels "sprint-23" 10 11 12 &&
  tea issues edit --remove-labels "sprint-22" 10 11 12
```

### Assign the sprint milestone

Use only reviewed indices. This replaces any existing milestone on the selected issues.

```bash
tea issues edit --milestone "Sprint 23" 10 11 12
tea milestones issues "Sprint 23"
```

## Direct requests with `tea api`

Pass a path such as `/version`; `tea api` adds the `/api/v1` prefix. In a local checkout, `tea` fills in `{owner}` and `{repo}` from repository context. A request without a body defaults to `GET`; use `-X` to specify another method.

### Repository reads

| Operation | Command |
| --- | --- |
| Repository details | `tea api '/repos/{owner}/{repo}'` |
| Topics | `tea api '/repos/{owner}/{repo}/topics'` |
| Ten commits on `main` | `tea api '/repos/{owner}/{repo}/commits?sha=main&limit=10'` |
| File content | `tea api '/repos/{owner}/{repo}/contents/README.md'` |
| Collaborators | `tea api '/repos/{owner}/{repo}/collaborators'` |
| Branches with protection status | `tea api '/repos/{owner}/{repo}/branches'` |
| Branch protection rules | `tea api '/repos/{owner}/{repo}/branch_protections'` |
| Deploy keys | `tea api '/repos/{owner}/{repo}/keys'` |
| Commit CI statuses | `tea api '/repos/{owner}/{repo}/commits/COMMIT_SHA/statuses'` |

### Issue and pull request reads

| Operation | Command |
| --- | --- |
| Pull request diff | `tea api '/repos/{owner}/{repo}/pulls/42.diff'` |
| Pull request details, including merge status | `tea api '/repos/{owner}/{repo}/pulls/42'` |
| Pull request reviews | `tea api '/repos/{owner}/{repo}/pulls/42/reviews'` |
| Changed files | `tea api '/repos/{owner}/{repo}/pulls/42/files'` |
| Issue comments | `tea api '/repos/{owner}/{repo}/issues/42/comments'` |

### Instance, account, and team operations

| Operation | Command |
| --- | --- |
| Instance version | `tea api /version` |
| User search | `tea api '/users/search?q=keyword'` |
| Organization teams | `tea api /orgs/myorg/teams` |
| Star a repository | `tea api -X PUT '/user/starred/{owner}/{repo}'` |
| List your starred repositories | `tea api /user/starred` |

### Topic and collaborator updates

To add just one topic, use a `PUT` to that topic's path. To replace the entire list, send a JSON array in `topics`; `-f topic=...` sends the wrong field and type.

```bash
tea api -X PUT '/repos/{owner}/{repo}/topics/devops'
tea api -X PUT -F topics='["devops","ci"]' '/repos/{owner}/{repo}/topics'
tea api -X PUT -f permission=write '/repos/{owner}/{repo}/collaborators/username'
```

### Create or update a file

Send base64-encoded `content`. Use `POST` to create a file.

```bash
tea api -X POST \
  -f content="$(printf '%s' 'file content' | base64)" \
  -f message="Add file via API" \
  '/repos/{owner}/{repo}/contents/path/to/file.txt'
```

Before [updating an existing file](https://docs.gitea.com/api/1.24/operations/repo-update-file/), read its current `sha` and set `FILE_SHA` to that value. Use the file SHA, not the branch commit SHA.

```bash
tea api '/repos/{owner}/{repo}/contents/path/to/file.txt'
```

```bash
tea api -X PUT \
  -f content="$(printf '%s' 'new file content' | base64)" \
  -f message="Update file via API" \
  -f sha="$FILE_SHA" \
  '/repos/{owner}/{repo}/contents/path/to/file.txt'
```

These examples use the default branch. For another branch, read with `?ref=BRANCH` and write with `-f branch=BRANCH`.

### Post an issue comment or reaction

```bash
tea api -X POST -f body="This looks good, merging." \
  '/repos/{owner}/{repo}/issues/42/comments'
tea api -X POST -f content="+1" \
  '/repos/{owner}/{repo}/issues/42/reactions'
```

### Pagination and output

Quote query strings so the shell does not interpret `?` or `&`. Use `--include` to send HTTP status and pagination headers to stderr.

```bash
tea api --include '/repos/{owner}/{repo}/issues?page=2&limit=50&state=open'
tea api --output repo-info.json '/repos/{owner}/{repo}'
```

### String fields, typed fields, and raw bodies

`-f` always sends strings. `-F` parses numbers, booleans, `null`, arrays, and objects. Prefix a value with `@` to read a file or use `@-` for stdin.

```bash
tea api -X POST -f name=value /endpoint
tea api -X POST -F count=42 -F active=true /endpoint
tea api -X POST -F data=@file.json /endpoint
tea api -X POST -F data=@- /endpoint
```

Use `-d @body.json` or `-d @-` for a raw JSON body. Do not combine `-d` with `-f` or `-F`. Providing a body defaults the method to `POST` unless `-X` overrides it.

## Route events to CI or Slack

List existing hooks with `tea webhooks ls` before creating one to avoid duplicate deliveries.

### Push events on main

Set `WEBHOOK_SECRET` to the secret configured on the CI receiver. The branch filter applies to push events.

```bash
tea webhooks create \
  --events push \
  --secret "$WEBHOOK_SECRET" \
  --active \
  --branch-filter "main" \
  https://ci.example.com/webhook
```

### Pull request notifications

Use the incoming Slack webhook URL as `SLACK_WEBHOOK_URL`; keep it out of source control.

```bash
tea webhooks create \
  --type slack \
  --events pull_request,pull_request_review \
  --active \
  "$SLACK_WEBHOOK_URL"
```

## Mirror or import a repository

### Mirror GitHub history

Choose a destination name that does not exist. A [pull mirror](https://docs.gitea.com/usage/repository/repo-mirror/#pulling-from-a-remote-repository) syncs branches, tags, and commits; an existing Gitea repository cannot be converted into one.

```bash
tea repos migrate \
  --name github-mirror \
  --clone-url https://github.com/org/repo.git \
  --service git \
  --mirror \
  --mirror-interval 1h
```

For a private source, add `--auth-user "$GITHUB_USER" --auth-password "$GITHUB_TOKEN"` and `--private`.

To copy GitHub issues, labels, pull requests, releases, milestones, or the wiki, select GitHub in Gitea's New Migration form and import without mirroring.

### Import GitLab project data

Set `GITLAB_TOKEN` to a source token with access to the project. Add `--private` if the destination must not be public.

```bash
tea repos migrate \
  --name from-gitlab \
  --clone-url https://gitlab.com/org/repo.git \
  --service gitlab \
  --auth-token "$GITLAB_TOKEN" \
  --issues --labels --milestones --releases
```

## Initialize a Go project

### Create and clone the repository

Run the later setup commands from the new checkout so they affect `my-org/my-project`.

```bash
tea repos create \
  --name my-project \
  --owner my-org \
  --description "Project description" \
  --init \
  --gitignores Go \
  --license MIT \
  --readme Default \
  --branch main

tea clone my-org/my-project && cd my-project
```

### Add issue labels and the first milestone

Check `tea labels ls` for inherited organization labels before creating duplicates.

```bash
tea labels create --name "type:bug" --color "#d73a4a" \
  --description "Something isn't working"
tea labels create --name "type:feature" --color "#0075ca" \
  --description "New feature request"
tea labels create --name "type:docs" --color "#0075ca" \
  --description "Documentation"
tea labels create --name "status:in-progress" --color "#fbca04"
tea labels create --name "status:review" --color "#c5def5"
tea milestones create --title "v1.0" --description "Initial release"
```

### Protect main and attach CI

```bash
tea branches protect main
tea branches ls --output table
```

Confirm `main` is protected. Set `WEBHOOK_SECRET` to match the CI receiver before creating the webhook.

```bash
tea webhooks create \
  --events push,pull_request \
  --secret "$WEBHOOK_SECRET" \
  --active \
  https://ci.example.com/hook
tea webhooks ls --output table
```

## Inspect repository activity

| Signal | Command |
| --- | --- |
| Open bugs | `tea issues ls --state open --labels bug --output table` |
| Open pull requests | `tea pulls ls --state open --output table` |
| Your unread or pinned notifications across repositories | `tea notifications ls --mine --output table` |
| CI run status | `tea actions runs ls --output table` |
| Time tracked for a selected week | `tea times ls --from 2025-03-24 --until 2025-03-31 --output table` |
