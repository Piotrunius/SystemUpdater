# Security Policy

SystemUpdater invokes system package managers with `sudo`, executes external CLI tools, and stores local run logs, so security issues around privilege handling, command execution, and secret hygiene are treated carefully.

## Supported Versions

Security fixes land on `main` and ship in the next tagged release. Older point releases are not backported.

| Version         | Supported |
| --------------- | --------- |
| Latest (`main`) | Yes       |
| Older releases  | No        |

## Reporting a Vulnerability

> [!CAUTION]
> Please do **not** open a public GitHub issue, pull request, or discussion for security vulnerabilities.

Report issues privately through [GitHub Security Advisories](https://github.com/Piotrunius/SystemUpdater/security/advisories/new) or directly by email at [security@piotrunius.dev](mailto:security@piotrunius.dev), including:

- Affected file, module, or workflow.
- Reproduction steps or a minimal proof of concept.
- Expected security impact.

SystemUpdater is maintained solo by [@Piotrunius](https://github.com/Piotrunius). Advisories are reviewed on a best-effort basis with the goal of coordinating a fix before public disclosure.

## Scope

### In scope

- **Privilege handling:** Unintended root execution, bypassing `--no-sudo`, or breaking `--reboot` zero-failure gating in [`sudo.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/sudo.py), [`main.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/main.py), [`reboot.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/reboot.py), or [`modules/`](https://github.com/Piotrunius/SystemUpdater/tree/main/modules).
- **Command execution and injection:** Unsafe shell interpolation or argument handling triggered by package names, repository metadata, config paths, or external CLI output.
- **Secret exposure:** Credentials, API tokens, or private keys bypassing [`redaction.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/redaction.py) or `sensitive_output=True` withholding in [`history_store.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/history_store.py).
- **Terminal escape injection:** Unsanitized ANSI or control sequences surviving captured command output or replayed history logs.
- **Local state safety:** Insecure permissions, symlink traversal, or lock/stamp races across history JSON files, single-instance `flock` locks, or the Snapper cooldown stamp.
- **Release supply chain:** Issues in [the workflows directory](https://github.com/Piotrunius/SystemUpdater/tree/main/.github/workflows) or automated `Piotrunius/homebrew-tap` formula updates.

### Out of scope

> [!NOTE]
> Arbitrary shell commands configured by the user in `config.toml` under `[pre_commands]`, `[commands]`, `[post_commands]`, or `[git].repos` run with the user's configured permissions by design and are out of scope.

- Vulnerabilities inside third-party tools and package managers (`dnf`, `apt`, `brew`, `flatpak`, `docker`, etc.) invoked by SystemUpdater.

## Security Design Controls

| Control                  | Component                                                                                                                                                                          | Protection                                                                                                                                                                                     |
| ------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Runtime minimalism       | Core CLI ([`main.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/main.py))                                                                                              | Python 3.11+ standard library only; zero third-party PyPI runtime dependencies                                                                                                                 |
| Scoped sudo              | [`sudo.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/sudo.py)                                                                                                         | Prompts once upfront (`sudo -v`) only if active modules require it, keeps alive via 50s `sudo -n -v`, tears down on <kbd>Ctrl</kbd>+<kbd>C</kbd>, honors `--no-sudo`, blocks macOS root `brew` |
| Gated reboots            | [`reboot.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/reboot.py)                                                                                                     | Runs non-interactive reboot only after summary/history flush and only when zero modules failed                                                                                                 |
| Process & lock isolation | [`main.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/main.py), [`modules/base.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/modules/base.py)             | Single-instance `flock` lock prevents overlapping package-manager runs; subprocesses run in isolated POSIX sessions (`os.killpg` on timeout or interrupt)                                      |
| Private history          | [`history_store.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/history_store.py), [`redaction.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/redaction.py) | Stored under `${XDG_STATE_HOME:-~/.local/state}/sysupdate/history/` with `0700`/`0600` permissions, 30-run retention, output size caps, and automatic secret redaction                         |

<details>
<summary>Redaction and sanitization rules enforced by <code>redaction.py</code></summary>

- **Sensitive command withholding:** Commands marked `sensitive_output=True` (such as `gh auth token`) never persist stdout/stderr and record `[output withheld]` instead.
- **Private keys:** Strips PEM and OpenSSH private key blocks.
- **HTTP credentials & URIs:** Redacts `Authorization` / `Proxy-Authorization` headers (Basic and Bearer) and credentials embedded in any URI scheme (`https://`, `git://`, `ssh://`, etc.).
- **Ecosystem tokens & secrets:** Redacts GitHub PATs, GitLab tokens, Slack tokens, AWS Access Keys, OpenAI/Anthropic/HuggingFace keys, PyPI/npm tokens, and sensitive CLI flags or variable assignments (`--password`, `token=`, `"apiKey":`, etc.).
- **Control-sequence stripping:** Strips ANSI and terminal escape sequences from captured output before saving or replaying logs.

</details>
