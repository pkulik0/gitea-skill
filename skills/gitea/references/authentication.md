# Authenticate tea

## Login methods

### Application token

Generate a token in Gitea web UI: **Settings > Applications > Generate New Token**.

Grant only the scopes the task needs:

- `read:issue` / `write:issue` for issues and comments
- `read:repository` / `write:repository` for repositories, branches, and releases
- `read:user` / `write:user` for profile and notification operations
- `read:organization` / `write:organization` for organization operations
- `read:admin` / `write:admin` for admin operations

Read the token from your secret store into `GITEA_SERVER_TOKEN` before adding the login.

```bash
tea logins add \
  --name work-gitea \
  --url https://gitea.company.com \
  --token "$GITEA_SERVER_TOKEN" \
  --scopes "read:issue,write:issue,read:repository,write:repository"
```

### OAuth2

OAuth2 opens a browser. Use an application token on headless systems.

```bash
tea logins add --name myinstance --url https://gitea.example.com --oauth
```

Custom OAuth client:

```bash
tea logins add \
  --name myinstance \
  --url https://gitea.example.com \
  --oauth \
  --client-id your-client-id \
  --redirect-url http://localhost:8080/callback
```

Refresh an expired OAuth token:

```bash
tea logins oauth-refresh myinstance
```

### Username and password

`tea` uses the credentials to create a token.

```bash
tea logins add \
  --name myinstance \
  --url https://gitea.example.com \
  --user myuser \
  --password mypassword
```

With 2FA/OTP:

```bash
tea logins add \
  --name myinstance \
  --url https://gitea.example.com \
  --user myuser \
  --password mypassword \
  --otp 123456
```

### SSH keys for Git

Supply a token for the API and an SSH key for Git operations.

```bash
# Specify key file
tea logins add \
  --name myinstance \
  --url https://gitea.example.com \
  --token YOUR_TOKEN \
  --ssh-key ~/.ssh/id_ed25519

# Use ssh-agent
tea logins add \
  --name myinstance \
  --url https://gitea.example.com \
  --token YOUR_TOKEN \
  --ssh-agent-key "SHA256:xxxxx"

# SSH certificate
tea logins add \
  --name myinstance \
  --url https://gitea.example.com \
  --token YOUR_TOKEN \
  --ssh-agent-principal myuser
```

## All `tea logins add` Flags

| Flag | Alias | Env Var | Description |
|------|-------|---------|-------------|
| `--name` | `-n` | | Login name (for reference) |
| `--url` | `-u` | `$GITEA_SERVER_URL` | Server URL (default: `https://gitea.com`) |
| `--token` | `-t` | `$GITEA_SERVER_TOKEN` | Access token |
| `--user` | | `$GITEA_SERVER_USER` | Username for basic auth |
| `--password` | `--pwd` | `$GITEA_SERVER_PASSWORD` | Password for basic auth |
| `--otp` | | `$GITEA_SERVER_OTP` | OTP/2FA token |
| `--scopes` | | `$GITEA_SCOPES` | Token scopes (comma-separated) |
| `--ssh-key` | `-s` | | SSH private key path |
| `--ssh-agent-key` | `-a` | | SSH pubkey fingerprint (needs ssh-agent) |
| `--ssh-agent-principal` | `-c` | | SSH certificate principal |
| `--insecure` | `-i` | | Skip TLS certificate verification |
| `--no-version-check` | `--nv` | | Skip Gitea version check |
| `--oauth` | `-o` | | Use OAuth2 browser flow |
| `--client-id` | | | Custom OAuth2 client ID |
| `--redirect-url` | | | Custom OAuth2 redirect URL |
| `--git-credentials` | `--helper`, `-j` | | Register tea as a git credential helper for this login's URL |

## Environment Variables

Set these to avoid passing flags repeatedly:

```bash
export GITEA_SERVER_URL="https://gitea.example.com"
export GITEA_SERVER_TOKEN="your-token-here"
```

| Variable | Description |
|----------|-------------|
| `GITEA_SERVER_URL` | Default server URL |
| `GITEA_SERVER_TOKEN` | Default access token |
| `GITEA_SERVER_USER` | Default username |
| `GITEA_SERVER_PASSWORD` | Default password |
| `GITEA_SERVER_OTP` | Default OTP token |
| `GITEA_SCOPES` | Default token scopes |
| `XDG_CONFIG_HOME` | Config directory (default: `~/.config`) |

## Configuration File

Location: `$XDG_CONFIG_HOME/tea/config.yml` (typically `~/.config/tea/config.yml`).
Legacy fallback: `~/.tea/tea.yml`.

### Structure

```yaml
logins:
  - name: "work"
    url: "https://gitea.company.com"
    token: "your_token"
    default: true
    ssh_host: "git.company.com"
    ssh_key: "/path/to/key"
    insecure: false
    user: "username"
    created: 1234567890

  - name: "personal"
    url: "https://gitea.example.com"
    token: "other_token"
    default: false
    user: "myuser"

preferences:
  editor: false
  flag_defaults:
    remote: "upstream"
```

## Multiple instances

### Register instances

```bash
# Add work instance
tea logins add --name work --url https://gitea.company.com --token TOKEN1

# Add personal instance
tea logins add --name personal --url https://gitea.example.com --token TOKEN2

# Add open-source instance (gitea.com)
tea logins add --name oss --url https://gitea.com --token TOKEN3
```

### Select a login

```bash
# Set default login
tea logins default work

# Use specific login for a command
tea repos ls --login personal

# List all configured logins
tea logins ls
```

### Match a Git remote

`tea` matches repository remotes to registered login URLs. Use `--remote` to select a remote or `--login` and `--repo` to pin the target.

```bash
# Use a specific remote for detection
tea issues ls --remote upstream

# Override with explicit repo
tea issues ls --login work --repo myorg/myrepo
```

### Set preferences

```yaml
preferences:
  editor: false          # true = open external editor for multiline input
  flag_defaults:
    remote: "upstream"   # prefer 'upstream' remote for auto-detection
```

## Verifying Authentication

```bash
# Check token, OAuth expiry, and git credential helper status (verified on v0.16.0)
tea logins status

# Check current user
tea whoami

# List logins with details
tea logins ls --output yaml

# Test API access
tea api /user
```

## Self-Signed Certificates

Trust the instance CA first. `--insecure` disables certificate verification; use it only if the user approves that exception.

```bash
tea logins add --name internal --url https://gitea.internal --token TOKEN --insecure
```

## Git Credential Helper

`--git-credentials` registers `tea` as a Git HTTPS credential helper. For an existing login, register the helper separately:

```bash
tea logins helper setup
```

## Logout

```bash
tea logout myinstance    # login name is required
```

## Troubleshooting Authentication

### `401 Unauthorized`

Check whether the token expired or was revoked. Generate a replacement in **Settings > Applications**, then run `tea logins edit`.

### `403 Forbidden`

Check the login and grant only the scope required by the failed operation.

### Expired OAuth token

```bash
tea logins oauth-refresh myinstance
```

### Wrong instance

Compare `git remote -v` with `tea logins ls`. Pass `--login name` for one command or set `preferences.flag_defaults.remote` in `config.yml`.
