"""
Git repositories auto-pull module.
Pulls fast-forward updates for git repositories configured in config.toml [git].
"""

import os

from config import Config
from modules.base import BaseModule, UpdateContext
from ui import StepResult


class GitReposModule(BaseModule):
    name = "Git"
    key = "git"
    category = "Development Environment"
    description = "Pulls latest commits for repositories configured in config.toml"
    default_timeout = 90

    def __init__(self, config: Config):
        self.config = config

    def is_available(self, ctx: UpdateContext) -> bool:
        if ctx.which("git") is None:
            return False
        return len(self.config.git_repos) > 0

    def availability_status(self, ctx: UpdateContext) -> str:
        if ctx.which("git") is None:
            return "[Not Installed]"
        if not self.config.git_repos:
            return "[No Targets]"
        return "[Active]"

    def run(self, ctx: UpdateContext) -> StepResult:
        if not self.config.git_repos:
            return StepResult("unchanged")

        updated = []
        errors = []

        for repo_dir in self.config.git_repos:
            repo_name = os.path.basename(repo_dir)
            code, out, err = ctx.run_cmd(
                ["git", "-C", repo_dir, "pull", "--ff-only"],
                timeout=self.default_timeout,
            )
            if code != 0:
                errors.append(f"{repo_name}: {err or out}")
            elif "Already up to date" not in out:
                updated.append(repo_name)

        if errors:
            return StepResult(
                "error",
                "Git pull encountered errors",
                details=updated,
                error_output="\n".join(errors),
            )

        if updated:
            return StepResult(
                "ok",
                f"{len(updated)} repo{'s' if len(updated) != 1 else ''} updated",
                details=updated,
            )

        return StepResult("unchanged")
