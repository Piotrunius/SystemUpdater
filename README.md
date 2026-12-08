# SystemUpdater

SystemUpdater (`sysupdate`) runs updates for supported Linux and macOS package managers, desktop apps, containers, and development tools from one command. It detects installed tools, runs only applicable modules, and reports results in a consistent terminal summary.

Before system package updates, it can create a system snapshot through Snapper or Timeshift. It also supports selective runs, custom commands, run history, and optional reboot handling.

<p align="center">
  <img src="assets/gifs/demo_full_update.gif" alt="SystemUpdater execution demo" width="800" style="border-radius: 10px; border: 1px solid #30363d;" />
</p>

## Features

- Detects the distribution from `/etc/os-release` on Linux or system version on macOS and selects applicable package managers.
- Checks installed tools and update targets before running their modules.
- Supports module, category, quiet, and verbose selection.
- Generates native shell completions for Bash, Zsh, and Fish (`--generate-completion`).
- Sends native desktop notifications on Linux (`notify-send`) and macOS (`osascript`) upon completion (`--notify`).
- Creates cooldown-limited Snapper or Timeshift snapshots before updates when available.
- Detects reboot requirements from updated packages, firmware, macOS system updates, and system reboot markers.
- Stores up to 30 private run records, with redacted and size-limited command output.
- Keeps a clean Git checkout updated automatically; Homebrew installations are updated by Homebrew.
- Uses the Python standard library; no Python packages need to be installed.

```mermaid
flowchart LR
    A["Single-instance lock"] --> B["Pre-flight checks"]
    B --> C["Sudo keeper (if needed)"]
    C --> D["Snapshot (cooldown)"]
    D --> E["Active modules"]
    E --> F["Summary & redacted history"]
    F --> G{"Reboot needed & 0 errors?"}
    G -- "Yes (--reboot)" --> H["Non-interactive reboot"]
    G -- "No / report only" --> I["Exit cleanly"]
```

## Supported update sources

Availability depends on the operating system and tools installed on the machine. Run `sysupdate --list` to see which modules are available on your system.

| Area                         | Sources                                                                                                                               |
| ---------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| System                       | DNF/DNF5, APT, Pacman and AUR helpers (yay/paru), Zypper, APK, XBPS, bootc, rpm-ostree, Nobara repository sync, macOS Software Update |
| Protection and firmware      | Snapper / Timeshift snapshots, Firmware (fwupdmgr)                                                                                    |
| Apps and gaming              | Flatpak, Gear Lever AppImages, ProtonPlus, Distrobox, Mac App Store (mas)                                                             |
| Containers and package tools | Homebrew, Docker images, Podman auto-update, Vagrant boxes, Snap, Nix                                                                 |
| Development tools            | Shell plugins, Tealdeer, Rust, Python tools, Node.js package managers, Composer, Ruby gems, Mise, asdf, SDKMAN, GHCup, Flutter        |
| Editors and extensions       | Neovim, Micro, Helix, VS Code, Cursor, VSCodium, Tmux plugins, GitHub CLI extensions, Agent Skills, Antigravity                       |
| User configuration           | Chezmoi, Yadm, configured Git repositories, custom pre/update/post commands                                                           |

> [!TIP]
> Browse the full searchable module catalog and per-module CLI keys on the [online documentation page](https://updater.piotrunius.dev/docs/), or run `sysupdate --list` locally.

## Requirements

- Linux or macOS
- Python 3.11 or newer
- Git for a Git checkout installation
- The package managers and tools you want SystemUpdater to manage

SystemUpdater does not install the underlying package managers. Some modules need administrator privileges; use `--no-sudo` to skip modules that require them.

## Install

> [!NOTE]
> Choose **one** installation method below. Installing both Homebrew and Git checkout side by side can make the `sysupdate` binary selected by your `PATH` ambiguous.

### Homebrew

Add the tap, trust it, and install SystemUpdater:

```sh
brew tap Piotrunius/tap
brew trust Piotrunius/tap
brew install systemupdater
```

(Alternatively, as a single one-liner):

```sh
brew tap Piotrunius/tap && brew trust Piotrunius/tap && brew install systemupdater
```

Update the Homebrew-managed installation with:

```sh
brew update && brew upgrade systemupdater
```

Homebrew installations do not use the Git self-updater. The regular `sysupdate` command may also update SystemUpdater through the Homebrew module.

### Git checkout

```bash
git clone https://github.com/Piotrunius/SystemUpdater.git ~/.local/share/sysupdate
cd ~/.local/share/sysupdate
./install.sh
```

The installer links `~/.local/bin/sysupdate` to the checkout and creates `${XDG_CONFIG_HOME:-~/.config}/sysupdate/config.toml` from [`config.example.toml`](config.example.toml) if no config exists.

On normal runs, a clean checkout can fast-forward from its configured upstream. Local changes are preserved; self-update is skipped when the working tree is dirty.

<details>
<summary>Optional PATH setup and shell alias</summary>

Add `~/.local/bin` to your `PATH` in `~/.bashrc` or `~/.zshrc` if needed:

```bash
export PATH="${HOME}/.local/bin:${PATH}"
```

Add an alias if you prefer a shorter command:

```bash
alias update="sysupdate"
```

</details>

## Usage

### Common commands

```bash
sysupdate                        # Run all active modules for this system
sysupdate --only dnf,brew        # Run specific modules or aliases only
sysupdate -c dev                 # Update a single category (system, containers, dev, gaming)
sysupdate --no-sudo              # Skip privileged modules without prompting for sudo
sysupdate --retry-failed         # Re-run only modules that failed in the latest recorded run
sysupdate --status               # Inspect an active update session from another terminal
sysupdate --last                 # Inspect logs and statuses from the most recent run
sysupdate --reboot               # Reboot automatically after summary/history if required
```

<details>
<summary>Full CLI option reference</summary>

| Option                                      | Description                                                                        |
| ------------------------------------------- | ---------------------------------------------------------------------------------- |
| `-h`, `--help`                              | Show command help                                                                  |
| `--version`                                 | Show installed and latest available versions                                       |
| `-f`, `--force`                             | Bypass safeguards such as the snapshot cooldown                                    |
| `-q`, `--quiet`, `--no-quiet`               | Hide live progress; show the final summary and errors                              |
| `-v`, `--verbose`, `--no-verbose`           | Stream update command output                                                       |
| `--notify`, `--no-notify`                   | Send desktop notification on completion (Linux `notify-send` / macOS `osascript`)  |
| `--generate-completion SHELL`               | Generate shell completions for `bash`, `zsh`, or `fish`                            |
| `--only KEYS`                               | Run only comma-separated module keys or aliases                                    |
| `--skip KEYS`                               | Skip comma-separated module keys                                                   |
| `--retry-failed`                            | Re-run only modules that failed in the latest recorded run                         |
| `-c`, `--category CATEGORIES`               | Run comma-separated categories, such as `system`, `containers`, `dev`, or `gaming` |
| `--no-sudo`                                 | Skip modules requiring administrator privileges                                    |
| `--no-snapshot`                             | Skip the protective system snapshot                                                |
| `--self-update`, `--no-self-update`         | Enable or skip Git checkout self-update before running updates                     |
| `--skip-on-battery`, `--no-skip-on-battery` | Abort the update run if the system is running on battery power                     |
| `--check-network`, `--no-check-network`     | Abort the update run if no network interface/route is reachable                    |
| `--config PATH`                             | Use a configuration file at a custom path                                          |
| `--edit-config`                             | Open the configuration file in `$EDITOR`                                           |
| `-l`, `--list`                              | List registered modules and check availability                                     |
| `--status`                                  | Inspect the currently running update session                                       |
| `-r`, `--reboot`, `--no-reboot`             | Reboot after the summary and history are saved if updates require it               |
| `--no-history`                              | Do not record this run or its command logs in history                              |
| `--history [COUNT]`                         | List recent runs (default 10, maximum 30)                                          |
| `--show-log RUN_ID`                         | Show the saved details for a run                                                   |
| `--last`                                    | Show the saved details for the most recent run                                     |

Use `sysupdate --help` for the options supported by the installed version.

</details>

### Shell completion

SystemUpdater automatically detects installed shells (Zsh, Oh My Zsh, Bash, Fish) and installs completions to their respective user directories:

```bash
sysupdate --generate-completion
```

You can also target a specific shell or print raw completion scripts to stdout:

```bash
# Install specifically for Zsh
sysupdate --generate-completion zsh

# Print raw script to stdout (e.g. for custom paths or inspection)
sysupdate --generate-completion bash > ~/.local/share/bash-completion/completions/sysupdate
```

### Desktop notifications

Send a notification upon completion with `--notify`:

```bash
sysupdate --notify
```

You can also enable notifications by default in `~/.config/sysupdate/config.toml`:

```toml
[notifications]
enabled = true
only_on_error_or_reboot = false
```

### Verbose streaming

Pass `-v` or `--verbose` to inspect real-time command output, repository syncs, and warnings across all modules:

<p align="center">
  <img src="assets/gifs/demo_verbose.gif" alt="SystemUpdater verbose mode demo" width="800" style="border-radius: 10px; border: 1px solid #30363d;" />
</p>

## Configuration

The default configuration file is `${XDG_CONFIG_HOME:-$HOME/.config}/sysupdate/config.toml`[^1]. The installer creates the file from [`config.example.toml`](config.example.toml) only if it does not already exist.

> [!TIP]
> Prefer not to write TOML by hand? Generate a ready-to-paste config interactively in the [Config Builder](https://updater.piotrunius.dev/config/).

<details>
<summary>Full <code>config.example.toml</code> reference</summary>

```toml
[misc]
# Minimum hours between protective Btrfs snapshots (default: 12)
# cooldown_hours = 12

# Global command timeout override in seconds (overrides per-module defaults)
# command_timeout = 300

[behavior]
# Automatically reboot after updates if required by kernel or firmware (default: false)
# reboot = false

# Hide live step progress and display only final summary and errors (default: false)
# quiet = false

# Stream update command output live (default: false)
# verbose = false

# Skip all modules requiring administrator (sudo) privileges (default: false)
# no_sudo = false

# Skip protective snapshot creation (Snapper or Timeshift) (default: false)
# no_snapshot = false

# Do not record update runs in history (default: false)
# no_history = false

# Fast-forward clean Git checkout before running updates (default: true)
# self_update = true

# Skip update run when running on battery power (default: false)
# skip_on_battery = false

# Check for network reachability before running updates (default: false)
# check_network = false

[notifications]
# Send desktop notifications on completion (Linux notify-send / macOS osascript)
# enabled = false
# only_on_error_or_reboot = false

[modules]
# Permanently disable selected module keys (run `sysupdate --list` to inspect keys)
# disable = ["snap", "docker", "antigravity"]

# Skip selected modules by default
# skip = ["brew"]

# Run only selected modules by default
# only = ["dnf", "flatpak"]

[categories]
# Run only selected categories by default (e.g. "system", "containers", "dev", "gaming")
# only = ["system", "dev"]

# Skip selected categories by default
# skip = ["gaming"]

[timeouts]
# Override per-module timeouts in seconds using module keys or aliases (run `sysupdate --list`)
# Each module ships with an optimized default (e.g. system=1800, flatpak=900, brew=900, cargo=1200)
# system = 1800
# flatpak = 900
# brew = 900

[git]
# Local repositories to pull during an update run
# repos = ["~/dotfiles", "~/Projects/my-app"]

[pre_commands]
# Commands to run before update modules
# "Clean build cache" = "my-cleanup-command"

[commands]
# Additional update commands
# "Update custom tool" = "my-custom-cli update"

[post_commands]
# Commands to run after update modules
# "Refresh desktop database" = "update-desktop-database ~/.local/share/applications"
```

</details>

> [!WARNING]
> `[commands]`, `[pre_commands]`, and `[post_commands]` map display names directly to shell commands and run with the permissions available to the `sysupdate` process. Review custom entries carefully.

## Reboot handling

> [!IMPORTANT]
> Reboot detection is strictly scoped to host system components (`System Core` and `Firmware`). Userland package managers and runtimes (`brew`, `flatpak`, `npm`, `pip`, `docker`, etc.) never trigger machine restart requirements, even when upgrading packages with system names.

Detection leverages dynamic native OS tooling where available (`dnf needs-restarting -r`, openSUSE reboot markers, Debian/Ubuntu `/run/reboot-required` and `/run/reboot-required.pkgs`, running kernel module validation, and `fwupdmgr`) alongside core package pattern matching. When a host component requires a restart, it gets a blue `[^]` marker across live output, run history, and `--show-log` views, plus a dedicated `── Reboot ──` section below the summary. `--reboot` runs non-interactive `systemctl reboot` (or macOS restart) only after summary and history are flushed and only if zero modules failed; without `--reboot`, the requirement is reported and the machine stays running.

## Run history

Run history is stored under `~/.local/state/sysupdate/history/`, or `$XDG_STATE_HOME/sysupdate/history/` when set, retaining the last 30 runs with private permissions (`0700` directory, `0600` files). `sysupdate --history` lists saved runs, `sysupdate --last` opens the latest run log directly, and `sysupdate --show-log RUN_ID` inspects any saved run. While an update is in progress, `sysupdate --status` inspects the active step, timeout remaining, command, and recent redacted output from another terminal via `$XDG_RUNTIME_DIR/sysupdate.status.json` (`0600`).

<details>
<summary>Automatic secret redaction layers in captured logs</summary>

All command output and arguments stored on disk pass through [`redaction.py`](redaction.py) (plus sensitive probes marked with `[output withheld]`):

- PEM and OpenSSH private key blocks
- HTTP `Authorization` and `Proxy-Authorization` headers (including Basic auth and Bearer tokens)
- URLs containing embedded credentials across all URI schemes (`https://`, `git://`, `ssh://`, etc.)
- Developer ecosystem tokens (GitHub PATs, GitLab tokens, Slack, AWS Access Keys, OpenAI/Anthropic/HuggingFace API keys, PyPI, and npm tokens)
- Quoted and unquoted sensitive flags and environment variable assignments (`--password`, `token=`, `"apiKey":`, etc.)

</details>

## Development

SystemUpdater has zero third-party Python runtime dependencies. Run [`check.sh`](check.sh) to verify shell scripts, Python linting, formatting, typing, web portal checks, and unit tests:

```bash
./check.sh       # Run full quality and test suite
./check.sh -f    # Automatically format and fix issues
```

You can also run unit tests directly:

```bash
python3 -m pytest
```

The CLI entry point is [`main.py`](main.py), update integrations live in [`modules/`](modules), and the web documentation portal and ConfigBuilder live in [`web/`](web). See [CONTRIBUTING.md](.github/CONTRIBUTING.md) before opening a module PR, [SECURITY.md](.github/SECURITY.md) for reporting vulnerabilities, and [ACCESSIBILITY.md](.github/ACCESSIBILITY.md) for CLI and web accessibility details.

## License

SystemUpdater is maintained by [@Piotrunius](https://github.com/Piotrunius) and released under the [MIT License](LICENSE).

[^1]: If `XDG_CONFIG_HOME` is unset, empty, or relative, SystemUpdater falls back to `$HOME/.config`.
