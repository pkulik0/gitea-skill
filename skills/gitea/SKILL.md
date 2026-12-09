---
name: gitea
description: Use the tea CLI on Gitea when the user mentions Gitea, tea, or a Gitea-hosted repository. Manage repositories, issues, pull requests, releases, Actions, webhooks, organizations, and related resources. Do not use for GitHub (use gh) or GitLab.
license: MIT
compatibility: Requires tea CLI (gitea.com/gitea/tea) v0.15+ installed. Works in Claude Code, Cursor, Cline, and any agent with Bash tool access.
metadata:
  author: community
  version: 1.1.1
  tea-version: v0.16.0
  tags: [gitea, git, devops, ci-cd, code-hosting, self-hosted]
---

# Gitea

Run `tea` commands through Bash.

## Setup and target selection

From the skill directory, run `bash scripts/check-tea.sh`, or check manually:

```bash
tea --version && tea logins ls
```

Require `tea` v0.15 or newer. If it is missing, point the user to `brew install tea` on macOS or the [tea releases](https://gitea.com/gitea/tea/releases). For missing logins, token scopes, or TLS configuration, use the [authentication guide](references/authentication.md).

Before operating, check which Git remote and Gitea login apply:

```bash
git remote -v
tea logins ls --output simple
```

`tea` can infer the repository and instance from Git remotes. Outside a checkout, or if the target is ambiguous, pass `--repo owner/repo` and `--login name` where supported. Use `--remote name` to select a specific Git remote.

Use `--output json` for parsing and `--output table` for display where supported. Use `--limit` and `--page` to narrow large listings. If a request fails, check the login URL and `tea whoami` before changing credentials. On `tea` v0.16.0, `tea logins status` verifies stored tokens and credential helpers.

## Command routes

Use the [command reference](references/tea-commands.md) for flags and the [workflow recipes](references/workflows.md) for fork contributions, PR reviews, releases with assets, migrations, and bulk operations.

| Task | Command route |
| --- | --- |
| Issues and comments | `tea issues` lists, creates, edits, closes, and reopens issues. Use `tea comments ls 42` to find the comment ID for edits or deletion. |
| Pull requests | `tea pulls 15` inspects one PR; `tea pulls ls` lists PRs. Use `tea pulls create`, `edit`, `review`, `approve`, `reject`, or `merge` as needed. |
| Repositories | `tea repos` lists, searches, creates, edits, forks, and migrates repositories. `tea clone owner/repo` makes a local checkout. |
| Releases | `tea releases` manages releases by tag, not numeric ID. Asset deletion takes the tag and attachment filename. |
| Labels and milestones | `tea labels update` and `delete` take `--id`. `tea milestones close` and `issues` take a milestone title. |
| Actions | `tea actions runs` lists runs and reads logs; `tea actions workflows` dispatches workflows. Use `tea actions secrets` or `tea actions variables` for configuration. |
| Webhooks | `tea webhooks create` takes a positional URL. `tea webhooks update` takes `--url`. |
| Organizations | Use `tea org`, not `tea orgs`. On create, the slug is positional and `--full-name` sets the display name. |
| Wiki and branches | `tea wiki` manages pages and revisions; `tea branches` lists, protects, unprotects, and renames branches. |
| Time and notifications | `tea times ls '#42'` lists time for issue 42; `tea times add 42 2h30m` adds time. `tea notifications` lists, marks, and pins notifications. |
| SSH keys and account administration | `tea ssh-keys` manages public keys. `tea admin users` requires administrator access; use `--password-stdin` for new user passwords. |
| Browser | `tea open` opens the repository; `tea open 42` opens an issue or PR, and `tea open pulls` opens the PR list. |

### Routing pitfalls

- Filter PRs by label with `tea issues ls --kind pulls --labels bug`; `tea pulls ls` has no `--labels`.
- For a PR from a fork, use `--head username:branch` and target the upstream repository. `--draft` adds a `WIP:` prefix; `tea pulls edit 15 --ready` removes it.
- `tea repos fork` requires `--repo owner/repo` to select a source explicitly. A positional slug is ignored, so the current repository may be forked instead.
- Template creation requires `--template` and `--name`; do not pass `--init` or `--gitignores`. For GitHub imports into Gitea, use `tea repos migrate --service git`.
- For workflow dispatch, spell out `--repo` and `--ref`: both claim `-r`. Pass secret values through `--file` or `--stdin`, not command-line arguments.
- Verified on `tea` v0.16.0: `tea issues create` and `tea pulls create` accept `--description-file` (or piped stdin) and `--output json`, except `--output` cannot be combined with `--agit`.

## Destructive operations

Confirm the exact target and effect with the user before deleting resources, resetting tracked time, disabling workflows, or cleaning PR branches. `tea pulls clean` can remove both local and remote branches.

For repository deletion, use `tea repos delete --owner owner --name repo`, not `--repo`. Use `--force` or `--confirm` only after user confirmation and only where the command's reference documents that flag.

## Direct API requests

Use `tea api` when no subcommand covers the task. `{owner}` and `{repo}` resolve from Git context. Quote GET URLs with query strings:

```bash
tea api "/repos/{owner}/{repo}/commits?sha=main"
```

`-f` and `-F` send body fields, not query parameters. Sending a body changes the default method from GET to POST unless `--method` is set. See the [API recipes](references/workflows.md) for request bodies and pagination.
