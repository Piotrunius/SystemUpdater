"""Terminal ANSI escape codes for SystemUpdater."""

import os


def colors_enabled() -> bool:
    """Return True when ANSI colors are not disabled via NO_COLOR."""
    return os.environ.get("NO_COLOR") is None


class Colors:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    RED = "\033[31m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    BLUE = "\033[34m"
    MAGENTA = "\033[35m"
    CYAN = "\033[36m"
    GRAY = "\033[90m"

    BOLD_GREEN = "\033[1;32m"
    BOLD_RED = "\033[1;31m"
    BOLD_YELLOW = "\033[1;33m"
    BOLD_MAGENTA = "\033[1;35m"
    BOLD_CYAN = "\033[1;36m"
    DIM_CYAN = "\033[2;36m"
    BOLD_BLUE = "\033[1;34m"


# Standard status markers: exactly 7 symbols with unique, consistent styling
# Allowed symbols: "!", "✗", "✓", "—", ":", "~", "^"
STATUS_MARKERS: dict[str, str] = {
    "✓": f"{Colors.DIM}[{Colors.RESET}{Colors.BOLD_GREEN}✓{Colors.RESET}{Colors.DIM}]{Colors.RESET}",
    "!": f"{Colors.DIM}[{Colors.RESET}{Colors.BOLD_YELLOW}!{Colors.RESET}{Colors.DIM}]{Colors.RESET}",
    "✗": f"{Colors.DIM}[{Colors.RESET}{Colors.BOLD_RED}✗{Colors.RESET}{Colors.DIM}]{Colors.RESET}",
    "—": f"{Colors.DIM}[—]{Colors.RESET}",
    ":": f"{Colors.DIM}[{Colors.RESET}{Colors.CYAN}:{Colors.RESET}{Colors.DIM}]{Colors.RESET}",
    "~": f"{Colors.DIM}[{Colors.RESET}{Colors.BOLD_MAGENTA}~{Colors.RESET}{Colors.DIM}]{Colors.RESET}",
    "^": f"{Colors.DIM}[{Colors.RESET}{Colors.BOLD_BLUE}^{Colors.RESET}{Colors.DIM}]{Colors.RESET}",
}

STATUS_SYMBOL_MAP: dict[str, str] = {
    "ok": "✓",
    "updated": "✓",
    "warning": "!",
    "error": "✗",
    "failed": "✗",
    "interrupted": "~",
    "cancelled": "~",
    "running": ":",
    "unchanged": "—",
    "up-to-date": "—",
    "skipped": "—",
    "reboot": "^",
    "reboot-required": "^",
    "^": "^",
}


def get_status_marker(status_or_symbol: str, plain: bool | None = None) -> str:
    """Return the styled status marker for any status or symbol."""
    use_plain = (not colors_enabled()) if plain is None else plain
    sym = STATUS_SYMBOL_MAP.get(status_or_symbol, status_or_symbol)
    if use_plain:
        return f"[{sym}]"
    return STATUS_MARKERS.get(sym, f"{Colors.DIM}[{sym}]{Colors.RESET}")
