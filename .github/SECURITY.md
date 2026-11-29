# Security Policy

SystemUpdater drives system package managers with `sudo`, invokes external CLI tools, and stores local run logs, so security issues around privilege handling, command execution, and secret hygiene are taken seriously.

## Supported Versions

Security fixes land on `main` and ship in the next tagged release. Older point releases are not backported.

| Version         | Supported |
| --------------- | --------- |
| Latest (`main`) | Yes       |
| Older releases  | No        |

## Reporting a Vulnerability

Please do **not** open a public GitHub issue for security bugs.

Report vulnerabilities privately through [GitHub Security Advisories](https://github.com/Piotrunius/SystemUpdater/security/advisories/new) and include:

- The affected file, module, or workflow.
- Clear reproduction steps or a minimal proof of concept.
- Expected security impact.

SystemUpdater is maintained by a single developer (`@Piotrunius`), so advisories are reviewed on a best-effort basis with the goal of coordinating a fix before any public disclosure.

## Scope

### In scope

- **Privilege handling:** Unintended root execution, bypassing `--no-sudo`, or breaking `--reboot` zero-failure gating in `sudo.py`, `main.py`, `reboot.py`, or `modules/`.
- **Command execution and injection:** Unsafe shell interpolation or argument handling triggered by package names, repository metadata, config paths, or external CLI output.
- **Secret exposure:** Credentials, API tokens, or private keys bypassing `redaction.py` or `sensitive_output=True` withholding in `history_store.py`.
- **Terminal escape injection:** Unsanitized ANSI or control sequences surviving captured command output or replayed history logs.
- **Local state safety:** Insecure permissions, symlink traversal, or lock/stamp races across history JSON files, single-instance `flock` locks, or the Snapper cooldown stamp.
- **Release supply chain:** Issues in `.github/workflows/` or automated `Piotrunius/homebrew-tap` formula updates.

### Out of scope

- Arbitrary commands explicitly defined by the user in `config.toml` under `[pre_commands]`, `[commands]`, `[post_commands]`, or `[git].repos`. Those run with the user's configured permissions by design.
- Vulnerabilities inside third-party tools and package managers (`dnf`, `apt`, `brew`, `flatpak`, `docker`, etc.) invoked by SystemUpdater.

## Security Design Controls

- **Zero Python runtime dependencies:** Core CLI code runs strictly on the Python 3.11+ standard library.
- **Scoped sudo lifecycle (`sudo.py`):** Prompts once upfront via `sudo -v` only when an active selected module sets `requires_sudo = True`, keeps credentials alive with a 50-second `sudo -n -v` background keeper torn down cleanly on `SIGINT`, `SIGTERM`, and exit, honors `--no-sudo`, and refuses to run Homebrew as root on macOS.
- **Non-interactive gated reboots:** `--reboot` runs non-interactive `systemctl reboot` (or macOS restart) only after the summary and history are flushed and only if zero modules failed during the run.
- **Process isolation and locking:** A single-instance `flock` lock prevents overlapping runs from racing package manager locks. Subprocesses execute in isolated POSIX sessions (`start_new_session=True`) so timeouts and interrupts terminate entire child process trees (`os.killpg`).
- **Private, redacted run logs (`history_store.py`, `redaction.py`):** Saved under `${XDG_STATE_HOME:-~/.local/state}/sysupdate/history/` with `0700` directory and `0600` file permissions, 30-run retention, output size caps, ANSI control stripping on display, `[output withheld]` for sensitive probes (e.g. `gh auth token`), and multi-layer redaction covering PEM/OpenSSH private keys, `Authorization` headers, credentials in URIs, developer ecosystem tokens, and sensitive flags or environment variables.
