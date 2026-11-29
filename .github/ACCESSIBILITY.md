# Accessibility Statement

SystemUpdater aims to stay practical and readable across terminal environments, screen readers, and the accompanying web documentation portal.

## Terminal CLI

- **`NO_COLOR` and non-TTY detection:** `colors.py` disables ANSI escape sequences whenever `NO_COLOR` is set or stdout is not an interactive terminal.
- **Color is never the only signal:** Status markers pair distinct symbols (`[✓]`, `[^]`, `[!]`, `[✗]`, `[—]`, `[~]`) with explicit text labels (`updated`, `reboot`, `warning`, `failed`, `up-to-date`, `interrupted`).
- **Reduced motion and linear output:** Passing `-q` / `--quiet` (or piping output) disables the live activity spinner and prints a plain summary. Passing `-v` / `--verbose` streams line-by-line output without cursor-rewriting animations.
- **Clean text layout:** Output avoids decorative emojis, clamps divider bars to `min(terminal_width, 80)`, and strips terminal control sequences from captured external command output before displaying or replaying logs.

## Web Portal

The documentation portal and ConfigBuilder ([`https://piotrunius.github.io/SystemUpdater/`](https://piotrunius.github.io/SystemUpdater/)) under `web/` use semantic HTML landmarks (`<header>`, `<main>`, `<footer>`), descriptive `aria-label` attributes on icon buttons, keyboard-accessible module search and configuration toggles, and high-contrast Inter and JetBrains Mono typography.

## Known Limitations

- The default interactive spinner updates the current line in place with carriage returns (`\r`), which can be noisy in some terminal screen readers. Use `-q` or `-v` for strictly linear output.
- The web portal currently ships with a dark theme only and does not offer a light-theme toggle.

## Reporting Accessibility Barriers

If you run into an accessibility problem in either the CLI or the web portal, please open a GitHub issue with your terminal/screen reader or browser setup and what failed.
