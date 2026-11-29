# Accessibility Statement

SystemUpdater is built to stay readable across terminal emulators, screen readers, and the accompanying web documentation portal.

## Terminal CLI

| Capability           | Behavior                                                                                                                                                                           |
| -------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `NO_COLOR` & non-TTY | [`colors.py`](https://github.com/Piotrunius/SystemUpdater/blob/main/colors.py) disables ANSI escape sequences automatically whenever `NO_COLOR` is set or stdout is not a TTY.     |
| Non-color cues       | Status markers pair distinct symbols (`[✓]`, `[^]`, `[!]`, `[✗]`, `[—]`, `[~]`) with explicit text labels (`updated`, `reboot`, `warning`, `failed`, `up-to-date`, `interrupted`). |
| Linear / low motion  | `-q` / `--quiet` (or piped stdout) suppresses live spinners and prints a plain summary; `-v` / `--verbose` streams line-by-line without cursor rewrites.                           |
| Clean text hygiene   | Output avoids decorative emojis, clamps divider bars to `min(terminal_width, 80)`, and strips terminal control sequences from captured external output.                            |

> [!TIP]
> If carriage-return (`\r`) spinner updates sound noisy in your screen reader, pass `-q` (summary only) or `-v` (linear streaming output). You can make either the default under `[behavior]` in `config.toml`.

## Web Portal

The documentation portal and interactive ConfigBuilder ([`https://piotrunius.github.io/SystemUpdater/`](https://piotrunius.github.io/SystemUpdater/)) under [`web/`](https://github.com/Piotrunius/SystemUpdater/tree/main/web) use semantic HTML landmarks (`<header>`, `<main>`, `<footer>`), descriptive `aria-label` attributes on icon buttons, keyboard-accessible search and configuration toggles, and high-contrast Inter and JetBrains Mono typography.

## Known Limitations

- The default interactive spinner overwrites the current line in place using carriage returns (`\r`), which can trigger repeated speech in some screen readers without `-q` or `-v`.
- The web portal currently ships with a dark theme only and does not offer a light-theme toggle.

## Reporting Accessibility Barriers

If you encounter an accessibility barrier in either the CLI or the web portal, please open a [GitHub issue](https://github.com/Piotrunius/SystemUpdater/issues/new/choose) or email [contact@piotrunius.dev](mailto:contact@piotrunius.dev) with your terminal/screen reader or browser setup and what failed.
