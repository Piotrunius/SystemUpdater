# Contributing to SystemUpdater

SystemUpdater started as a direct replacement for a multi-tool Topgrade setup on Fedora/Nobara and macOS, with one goal: run one command, keep the terminal output clean, and avoid hanging on prompts or broken external scripts.

This is a small solo-maintained project (`@Piotrunius`), so contributions of any size are appreciated. Bug fixes, parser hardening, unit tests, and well-scoped modules are all welcome. If you plan to add a new module or change core behavior, open an issue first to check fit before spending time writing the patch.

## Design Philosophy and Intentional Non-Goals

A lot of the decisions in this repository came from running `sysupdate` daily and cutting away things that proved noisy or brittle. Keeping these constraints in mind avoids wasted work on PRs that will not be merged:

- **Python 3.11+ standard library only:** Core CLI code must have zero third-party PyPI dependencies. `sysupdate` needs to run cleanly out of the box even on systems with PEP 668 externally-managed Python or without virtual environments.
- **Non-interactive, fire-and-forget execution:** Commands must never hang waiting for interactive confirmation or expired `sudo` prompts (`sudo.py` handles credential keepalive up front, and subprocesses run in their own process sessions with timeouts).
- **Activity-driven progress only:** Live spinners intentionally tick on actual subprocess output rather than fake background timers, and internal availability or status probes pass `read_only=True` so they stay quiet even under `-v`.
- **Package names only in `details`:** Update modules report clean package or toolchain names (e.g. `["curl", "git"]`), never version strings or transition arrows (`"curl 8.0 -> 8.1"`), and never spawn extra commands solely to fetch versions.
- **Scoped host-only reboots:** Only `System Core` and `Firmware` modules may mark a machine for reboot. Userland tools (`brew`, `flatpak`, `npm`, `pip`, `docker`, etc.) never trigger host restarts even when upgrading formulas with system names like `systemd`. Reboot requirements belong in the blue `[^]` Reboot section, never inside `Warnings`.
- **Strict English, zero emojis:** Code, comments, UI labels, commit messages, and web content use plain English without decorative emojis or conversational filler.

### Features Deliberately Excluded

- **`--dry-run` / `--check`, `--json`, `--doctor`, and `--cleanup`:** Simulating upgrades reliably across dozens of package managers without mutating state is misleading, and SystemUpdater intentionally stays an update runner rather than a diagnostics suite or cache cleaner.
- **Standalone modules for OS-managed tools:** Tools already updated cleanly by `dnf`, `apt`, `pacman`, or `brew` (or tools whose package-manager builds disable self-update, like `deno`) do not get separate modules. Personal app-specific binary patches are also out of scope.
- **Automatic container restarts:** `DockerModule` pulls updated images for tracked containers and stops there; it intentionally does not tear down or recreate Compose stacks behind the user's back.

## Repository Layout

```text
main.py                      CLI entry point, locking, and execution flow
config.py                    TOML configuration loader and validation
cli_spec.py                  Shared CLI options and category definitions
completions.py               Bash, Zsh, and Fish completion generators
ui.py                        Terminal UI, activity spinner, summary, warning matching
colors.py                    Fixed ANSI palette and NO_COLOR handling
history_store.py             Private JSON run history, --last, --show-log
redaction.py                 Multi-layer token, credential, and URI redaction
reboot.py                    Scoped host reboot detection and priority scoring
sudo.py                      Sudo credential validation and background keeper
notifications.py             Native Linux (notify-send) and macOS (osascript) alerts
modules/                     Self-contained update modules (BaseModule subclasses)
tests/                       Hermetic unit tests using FakeContext
scripts/export_metadata.py   Exports modules and config schema to JSON for web/
web/                         Next.js documentation portal and ConfigBuilder
check.sh                     Unified quality runner for CLI, tests, and web/
```

## Development Workflow

```bash
git clone https://github.com/Piotrunius/SystemUpdater.git
cd SystemUpdater

# Test a single module safely without creating snapshots, history entries, or self-updating
python3 main.py --only <module_key> -v --no-snapshot --no-history --no-self-update

# Run the unit test suite (hermetic, completes in < 1s)
python3 -m pytest -q

# Run every formatter, linter, typechecker, web build, and test check
./check.sh
./check.sh -f    # Auto-fix formatting where supported
```

`./check.sh` runs `shfmt`, `shellcheck`, `ruff check`, `ruff format`, `basedpyright`, `prettier`, ESLint, `tsc --noEmit`, `next build`, and `pytest`. If your change only touches Python modules and tests, `python3 -m pytest -q` plus `ruff` and `basedpyright` cover the core CLI path, though running the full `./check.sh` before opening a PR is best.

If you edit `web/`, preview it locally with Bun (`predev` automatically regenerates `web/src/data/generated-metadata.json`):

```bash
bun run --cwd web dev
```

## Writing or Updating a Module

Every update integration lives in `modules/` and subclasses `BaseModule` (`modules/base.py`):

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

- **Distinguish installed vs. active targets:** Implement `availability_status()` (`not-installed`, `no-targets`, `no-project`, `unavailable`, `active`) so people who happen to have a CLI binary installed without using it do not get noisy no-op runs.
- **No localized parser breakage:** `UpdateContext.run_cmd()` already forces `LC_MESSAGES=C` and `LANGUAGE=C`, so parsers can reliably target English command output.
- **Keep probes silent:** Pass `read_only=True` to detection or pre-check commands so `-v` only streams real update output.
- **Respect GitHub API limits:** Modules that query unauthenticated GitHub releases should call `check_github_api()` first so rate limits turn into a clean warning instead of HTTP 403 traces.
- **Protect credentials:** Pass `sensitive_output=True` to `ctx.run_cmd()` for any probe that prints tokens or secrets so its output is stored as `[output withheld]`.
- **Keep labels concise:** Module `name` must not repeat `unit_name` (e.g. `Firmware`, not `Device Firmware`; `Agents`, not `Agent Skills`).
- **Keep tests fast and offline:** Mock commands via `FakeContext` in `tests/` instead of spawning live package managers or network requests.

When adding a new module:

1. Register it in `modules/__init__.py` (and update `history_store.py` / `cli_spec.py` if adding a category or CLI alias).
2. Add hermetic unit tests in `tests/`.
3. Regenerate web portal metadata:
   ```bash
   python3 scripts/export_metadata.py web/src/data/generated-metadata.json
   ```
4. Update `README.md` and `config.example.toml` if new configuration keys or categories were introduced.

## Terminal UI Conventions

Status markers are fixed in `colors.py` (`[` and `]` are always dim):

| Marker | Meaning                                |
| :----: | -------------------------------------- |
| `[✓]`  | Updated / succeeded                    |
| `[^]`  | Reboot required (system/firmware only) |
| `[!]`  | Non-fatal warning                      |
| `[✗]`  | Failed                                 |
| `[—]`  | Up to date / skipped                   |
| `[:]`  | Currently running                      |
| `[~]`  | Interrupted by user (`Ctrl+C`)         |

Section headers use cyan dividers (`── <Title> ──`) clamped to `min(terminal_width, 80)` and group output into a consistent 3-tier layout (`── Section ──` -> `[✓] Updated components:` -> `• Module: summary` -> `  - package`).

## Commits and Release Automation

Commits follow [Conventional Commits](https://www.conventionalcommits.org/). Keep this format clean because `.github/workflows/update-homebrew-formula.yml` inspects commit headers and bodies across the release range to calculate SemVer bumps (`feat` bumps minor, `fix`/`refactor`/`perf` bump patch, `!` or `BREAKING CHANGE:` bumps major) and update the `Piotrunius/homebrew-tap` formula automatically:

```text
fix(devtools): skip uv self update on Homebrew installations

Package-manager installations of uv disable the built-in self-update
command, causing unnecessary failures on Fedora and macOS.

- Detect package-managed uv error messages and continue to tool upgrades
- Add unit test coverage in tests/test_devtools_modules.py
```
