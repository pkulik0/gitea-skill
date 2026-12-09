# Contributing to gitea-skill

Thanks for your interest in improving this skill! Here's how to contribute effectively.

## Quick Start

1. Fork and clone the repository
2. Make your changes in `skills/gitea/`
3. Test with your preferred agent (Claude Code, Cursor, etc.)
4. Submit a PR

## Skill File Guidelines

### SKILL.md

- Keep the `SKILL.md` body at or below 1,200 words, including code. Put flag matrices and long examples in `references/`.
- Use one H1, consecutive heading levels through H3, and task-specific titles. Do not use standalone bold labels as headings.
- Limit each section's prose to 180 words, each paragraph or list item to 55, and each sentence to 32. Lists allow two nesting levels and eight sibling items.
- Name code fences and keep each sample to 32 nonblank lines. Use realistic commands and flags; give the reason only when it affects the next action.
- Cut filler such as “it is important to note” and repeated prose. Do not hide instructions in HTML comments.

Run `python3 -B .github/scripts/skill_lint.py`. CI lints all shipped skill Markdown; the tea update workflow also lints proposed edits before writing them and again before review.

### Frontmatter

- `name`: kebab-case, must match folder name
- `description`: must include WHAT it does AND WHEN to trigger
- No XML angle brackets (`<` or `>`) anywhere in frontmatter
- Description under 1,024 characters

### References

- `tea-commands.md` -- Complete flag/option reference
- `authentication.md` -- Login and auth setup
- `workflows.md` -- Multi-step workflows and `tea api` patterns

### Scripts

- Must be POSIX-compatible or use `#!/usr/bin/env bash`
- Must be executable (`chmod +x`)
- Should have clear exit codes

## Testing

Before submitting, verify:

1. **Triggering** -- Your changes don't break skill activation
2. **Accuracy** -- All `tea` commands and flags are correct for tea v0.15+
3. **Cross-agent** -- Nothing is agent-specific (no Claude-only features)

### Manual Test Prompts

Try these with your agent after making changes:

```
"List my open Gitea issues"
"Create a PR from this branch"
"Show CI run logs"
"Set up a new Gitea repo with labels"
```

### CI and local checks

The **CI** workflow runs on every pull request and push to `main`. It checks skill Markdown, Python, Bash, and workflow YAML; runs the full unit suite; and uses `act` to exercise approval, requested changes, failed CI, and check-only mode.

Run the same suite locally:

```bash
bash .github/scripts/check-ci.sh
```

Install Python 3.11+, Ruff, ShellCheck, `actionlint`, [`nektos/act`](https://nektosact.com/), Git, OpenSSL, and a local Docker daemon. See [CI](.github/workflows/ci.yml) for tool pins. The `act` tests run the actual maintenance workflow with fixture CLI binaries and mock model responses. A stub `gh` and disposable Git repository handle writes. No GitHub or model credentials are needed; Docker may download the pinned probe image on the first run.

Run a single integration scenario with `python3 -B .github/tests/workflow_act.py --scenario approve` (or `request_changes`, `ci_failure`, or `check_only`).

## Automated tea updates

The **Maintain tea skill** workflow runs Mondays at 06:37 UTC. It checks the latest stable [`tea` release](https://gitea.com/gitea/tea/releases), diffs the tagged CLI source and dependencies from the [Go module proxy](https://proxy.golang.org/gitea.dev/tea/@v/list), and calls the update model only when there is a source diff or release notes. No new release means no model calls.

Configure these GitHub Actions settings:

| Setting | Type | Value |
|---|---|---|
| `UPDATE_BOT` | Variable | GitHub login of the PR author; use the repo owner for a personal repo |
| `UPDATE_TOKEN` | Secret | Fine-grained PAT for that account, scoped to this repo with **Contents** and **Pull requests** read/write |
| `AI_API_KEY` | Secret | API key for the model endpoint |
| `UPDATE_MODEL` | Variable | Chat model for proposed edits |
| `REVIEW_MODEL` | Variable | Chat model for the separate review; it can match `UPDATE_MODEL` |
| `AI_BASE_URL` | Variable | Optional HTTPS OpenAI-compatible API base URL, defaults to `https://openrouter.ai/api/v1`. Both roles need model support for JSON mode. |
| `AUTO_PUBLISH` | Variable | Set to `true` to squash-merge approved updates and publish GitHub Releases. Leave unset to stop after the PR review. |

For [direct Gemini](https://ai.google.dev/gemini-api/docs/openai), set `AI_BASE_URL` to `https://generativelanguage.googleapis.com/v1beta/openai`, use a Gemini API key in `AI_API_KEY`, and set the model IDs to `gemini-4-hydrogen` for both roles if desired.

Enable **Allow GitHub Actions to create and approve pull requests** so the Actions bot can review separately from the PR author. Before enabling auto-publish, enable squash merges and allow workflow-created release tags. In the default branch rules, require **CI / checks** and require branches to be up to date before merging. GitHub's merge API pins the PR head but not the base branch; the branch rule closes that race. Do not grant the workflow a bypass.

The update PR bumps the skill patch version and records the reviewed CLI version in `SKILL.md`, the README, and the changelog. Only one update PR is processed at a time. If review requests changes, amend the PR, bring it up to date with the default branch, and rerun with **check_only** unchecked. To skip a pending CLI version, close its PR and start a fresh run.

Before AI review, a separate job verifies the released Linux binaries against upstream SHA-256 checksums and runs `tea --version` and `tea … --help` on the previously documented and proposed versions. The reviewer gets the observed commands, aliases, usage, and visible flags alongside the PR and source diffs. The probes run offline in containers without model keys, a Gitea login, or a repository checkout. They never run commands copied from the skill or test authenticated behavior.

The merge job uses the `tea-release` environment. Configure required reviewers there if you want a human gate before changes reach the default branch. The AI review does not prove that the skill's instructions are safe to run.

Before squash-merging, the workflow waits up to 12 minutes for a successful PR run of **CI** on the approved head. Failed CI, a changed PR or base, and a dismissed approval all stop the merge. If the wait times out or publishing fails, rerun the failed jobs. Publishing requires the merged tree to match the reviewed tree.

Use **Run workflow → check_only** (the default) to try the upstream comparison and CLI help checks without model credentials, a PR, or a release.

## What Makes a Good Contribution

- Fixing incorrect flags or command syntax
- Adding workflows for operations not yet covered
- Improving error handling / troubleshooting entries
- Adding `tea api` patterns for uncovered API endpoints
- Keeping up with new tea CLI releases

## What to Avoid

- Adding agent-specific logic (keep it universal)
- Putting large content blocks directly in SKILL.md (use references/)
- Adding a README.md inside the `skills/gitea/` folder
- Using XML tags in any skill file
