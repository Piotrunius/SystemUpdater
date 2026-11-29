# Contributing to SystemUpdater

SystemUpdater started as a direct replacement for a multi-tool Topgrade setup on Fedora/Nobara and macOS, with one goal: run one command, keep the terminal output clean, and avoid hanging on prompts or broken external scripts.

This project is maintained solo by [@Piotrunius](https://github.com/Piotrunius) ([contact@piotrunius.dev](mailto:contact@piotrunius.dev)). Bug fixes, parser hardening, unit tests, and well-scoped modules are welcome.

> [!IMPORTANT]
> Core CLI code uses the **Python 3.11+ standard library only** (zero third-party PyPI dependencies). Before building a new module or large feature, open an issue first so we can confirm it fits the project's scope and non-goals.

## Design Philosophy and Intentional Non-Goals

Many conventions in this repository come from running `sysupdate` daily and removing features that proved noisy or brittle. Keeping them in mind prevents wasted work on pull requests that will not be merged:

- **Zero external Python dependencies:** Core CLI code runs strictly on the Python 3.11+ stdlib so `sysupdate` works out of the box even on systems with PEP 668 externally-managed Python or without virtual environments.
- **Non-interactive execution:** Commands must never hang waiting for prompts or expired `sudo` credentials ([`sudo.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/sudo.py) keeps credentials alive up front, and subprocesses run in isolated sessions with timeouts).
- **Activity-driven progress only:** Live spinners tick on real subprocess output rather than synthetic timers, and internal availability checks pass `read_only=True` so they stay hidden even under `-v`.
- **Package names only in `details`:** Modules return clean package or toolchain names, never version strings or arrows, and never spawn extra commands solely to query versions:

```diff
- StepResult("ok", "updated", details=["curl 8.6.0 -> 8.7.1", "git (2.44.0)"])
+ StepResult("ok", "updated", details=["curl", "git"])
```

- **Scoped host-only reboots:** Only `System Core` and `Firmware` modules may mark a machine for reboot. Userland tools (`brew`, `flatpak`, `npm`, `pip`, `docker`, etc.) never trigger host restarts even when upgrading formulas with system names like `systemd`. Reboot requirements belong in the blue `[^]` Reboot section ([`reboot.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/reboot.py)), never inside `Warnings`.
- **Strict English, zero emojis:** Code, comments, UI labels, commit messages, and web copy use plain English without decorative emojis or conversational filler.

### Features Deliberately Excluded

- **`--dry-run` / `--check`, `--json`, `--doctor`, and `--cleanup`:** Simulating upgrades reliably across dozens of package managers without mutating state is misleading, and SystemUpdater intentionally stays an update runner rather than a diagnostics suite or cache cleaner.
- **Standalone modules for OS-managed tools:** Tools already updated cleanly by `dnf`, `apt`, `pacman`, or `brew` (or tools whose package-manager builds disable self-update, such as `deno`) do not get standalone modules. Personal app-specific binary patches are also out of scope.
- **Automatic container restarts:** `DockerModule` pulls updated images for tracked containers and leaves running Compose stacks untouched.

## Repository Layout

<details>
<summary>Expand directory and module overview</summary>

| File / Directory                                                                                                 | Role                                                                   |
| ---------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------- |
| [`main.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/main.py)                                       | CLI entry point, single-instance locking, execution orchestration      |
| [`config.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/config.py)                                   | TOML configuration loader and key validation                           |
| [`cli_spec.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/cli_spec.py)                               | Shared CLI flags, aliases, and category definitions                    |
| [`completions.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/completions.py)                         | Bash, Zsh, and Fish shell completion generators                        |
| [`ui.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/ui.py)                                           | Terminal UI, activity spinner, summary renderer, warning extraction    |
| [`colors.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/colors.py)                                   | Fixed ANSI palette and `NO_COLOR` detection                            |
| [`history_store.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/history_store.py)                     | Private JSON run history, `--last`, and `--show-log`                   |
| [`redaction.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/redaction.py)                             | Multi-layer token, credential, and URI redaction                       |
| [`reboot.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/reboot.py)                                   | Scoped host reboot detection and package priority scoring              |
| [`sudo.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/sudo.py)                                       | Sudo credential validation and background keeper                       |
| [`notifications.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/notifications.py)                     | Native Linux (`notify-send`) and macOS (`osascript`) completion alerts |
| [`modules/`](https://github.com/Piotrunius/SystemUpdater/tree/main/modules)                                      | Self-contained update integrations (`BaseModule` subclasses)           |
| [`tests/`](https://github.com/Piotrunius/SystemUpdater/tree/main/tests)                                          | Hermetic unit tests using `FakeContext`                                |
| [`scripts/export_metadata.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/scripts/export_metadata.py) | Exports module and config schema metadata to JSON for `web/`           |
| [`web/`](https://github.com/Piotrunius/SystemUpdater/tree/main/web)                                              | Next.js documentation portal and interactive ConfigBuilder             |
| [`check.sh`](https://github.com/Piotrunius/SystemUpdater/blob/main/check.sh)                                     | Unified formatter, linter, typechecker, web build, and test runner     |

</details>

## Development Workflow

```bash
git clone https://github.com/Piotrunius/SystemUpdater.git
cd SystemUpdater

# Run unit tests (hermetic, completes in < 1s)
python3 -m pytest -q

# Run every formatter, linter, typechecker, web build, and test check
./check.sh
./check.sh -f    # Auto-fix formatting where supported
```

> [!TIP]
> To test a single module against your real machine without creating Btrfs snapshots, recording run history, or triggering Git self-update, run:
>
> ```bash
> python3 main.py --only <module_key> -v --no-snapshot --no-history --no-self-update
> ```

[`check.sh`](https://github.com/Piotrunius/SystemUpdater/blob/main/check.sh) runs `shfmt`, `shellcheck`, `ruff check`, `ruff format`, `basedpyright`, `prettier`, ESLint, `tsc --noEmit`, `next build`, and `pytest`. If your change only touches Python modules and tests, `pytest`, `ruff`, and `basedpyright` cover the CLI path, though running the full `./check.sh` before opening a PR is recommended.

If you edit [`web/`](https://github.com/Piotrunius/SystemUpdater/tree/main/web), preview it locally with Bun (`predev` automatically regenerates [`generated-metadata.json`](https://github.com/Piotrunius/SystemUpdater/blob/main/web/src/data/generated-metadata.json)):

```bash
bun run --cwd web dev
```

## Writing or Updating a Module

Every update integration lives under [`modules/`](https://github.com/Piotrunius/SystemUpdater/tree/main/modules) and subclasses `BaseModule` from [`modules/base.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/modules/base.py). Modules distinguish installed vs. actively configured tools via `availability_status()` so unused tools stay out of regular update runs:

```mermaid
flowchart LR
    A["availability_status()"] --> B{"Foreign OS / distro?"}
    B -- "Yes" --> C["[Unavailable]"]
    B -- "No" --> D{"Binary present?"}
    D -- "No" --> E["[Not Installed]"]
    D -- "Yes" --> F{"Active targets?"}
    F -- "No" --> G["[No Targets]"]
    F -- "Yes" --> H["[Active]"]
```

```python
from modules.base import BaseModule, UpdateContext
from ui import StepResult


class ExampleModule(BaseModule):
    name = "Example"
    key = "example"
    category = "Development Environment"
    description = "Updates Example packages"
    unit_name = "package"
    unit_name_plural = "packages"

    def availability_status(self, ctx: UpdateContext) -> str:
        if ctx.which("example") is None:
            return self.format_availability("not-installed")
        code, out, _ = ctx.run_cmd(["example", "list", "--quiet"], read_only=True)
        if code == 0 and not out.strip():
            return self.format_availability("no-targets")
        return self.format_availability("active")

    def is_available(self, ctx: UpdateContext) -> bool:
        return self.availability_status(ctx) == "[Active]"

    def run(self, ctx: UpdateContext) -> StepResult:
        code, out, err = ctx.run_cmd(["example", "upgrade", "--yes"])
        if code != 0:
            return StepResult(
                "error", "example upgrade failed", error_output=err or out
            )
        if "already up to date" in out.lower():
            return StepResult("unchanged")
        packages = []  # Extract clean package names only, no versions
        return StepResult("ok", "updated", details=packages)
```

Keep these module conventions in mind:

- **Distinguish installed vs. active targets:** Implement `availability_status()` (`not-installed`, `no-targets`, `no-project`, `unavailable`, `active`) so installed tools with nothing configured do not produce noisy no-op runs.
- **No localized parser failures:** `UpdateContext.run_cmd()` forces `LC_MESSAGES=C` and `LANGUAGE=C`, so parsers can reliably match English command output.
- **Keep probes silent:** Pass `read_only=True` to detection and status commands so `-v` only streams real update output.
- **Respect GitHub API limits:** Modules that hit unauthenticated GitHub releases should call `check_github_api()` first so rate limits degrade to a clean warning instead of HTTP 403 traces.
- **Protect credentials:** Pass `sensitive_output=True` to `ctx.run_cmd()` on any command that emits tokens or secrets so its captured output is stored as `[output withheld]`.
- **Keep labels concise:** Module `name` must not repeat `unit_name` (e.g. `Firmware`, not `Device Firmware`; `Agents`, not `Agent Skills`).
- **Keep tests fast and offline:** Mock commands via `FakeContext` in [`tests/`](https://github.com/Piotrunius/SystemUpdater/tree/main/tests) instead of invoking real package managers or live network calls.

Steps when adding a new module:

1. Register it in [`modules/__init__.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/modules/__init__.py) (and update [`history_store.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/history_store.py) or [`cli_spec.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/cli_spec.py) if adding a category or CLI alias).
2. Add hermetic unit tests in [`tests/`](https://github.com/Piotrunius/SystemUpdater/tree/main/tests).
3. Regenerate portal metadata with `python3 scripts/export_metadata.py web/src/data/generated-metadata.json`.
4. Update [`README.md`](https://github.com/Piotrunius/SystemUpdater/blob/main/README.md) and [`config.example.toml`](https://github.com/Piotrunius/SystemUpdater/blob/main/config.example.toml) if new keys or categories were added.

## Terminal UI Conventions

Status markers are fixed in [`colors.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/colors.py) (`[` and `]` are always dim):

| Marker | Meaning                                            |
| :----: | -------------------------------------------------- |
| `[✓]`  | Updated / succeeded                                |
| `[^]`  | Reboot required (system/firmware only)             |
| `[!]`  | Non-fatal warning                                  |
| `[✗]`  | Failed                                             |
| `[—]`  | Up to date / skipped                               |
| `[:]`  | Currently running                                  |
| `[~]`  | Interrupted by user (<kbd>Ctrl</kbd>+<kbd>C</kbd>) |

Section headers use cyan dividers (`── <Title> ──`) clamped to `min(terminal_width, 80)` and group output into a consistent 3-tier hierarchy (`── Section ──` -> `[✓] Updated components:` -> `• Module: summary` -> `  - package`).

## Commits and Release Automation

Commits follow [Conventional Commits](https://www.conventionalcommits.org/). Keep commit headers and bodies accurate because [the release workflow](https://github.com/Piotrunius/SystemUpdater/blob/main/.github/workflows/update-homebrew-formula.yml) inspects commits in a push to `main` to bump versions and update the `Piotrunius/homebrew-tap` formula automatically[^1]:

| Commit Format                         | SemVer Bump | Changelog Section       |
| ------------------------------------- | ----------- | ----------------------- |
| `fix:`, `refactor:`, `perf:`, `docs:` | Patch       | Bug Fixes / Maintenance |
| `feat:`                               | Minor       | Features                |
| `<type>!:` or `BREAKING CHANGE:`      | Major       | Breaking Changes        |

```text
fix(devtools): skip uv self update on Homebrew installations

Package-manager installations of uv disable the built-in self-update
command, causing unnecessary failures on Fedora and macOS.

- Detect package-managed uv error messages and continue to tool upgrades
- Add unit test coverage in tests/test_devtools_modules.py
```

[^1]: Changes confined to `paths-ignore` in [the release workflow](https://github.com/Piotrunius/SystemUpdater/blob/main/.github/workflows/update-homebrew-formula.yml) (documentation, `.github/`, `tests/`, `web/`, and tooling scripts) skip version bumps and releases automatically.
