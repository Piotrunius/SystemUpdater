import re

from modules.base import BaseModule, UpdateContext
from ui import StepResult


class DistroboxModule(BaseModule):
    name = "Distrobox"
    key = "distrobox"
    category = "Applications & Gaming"
    description = (
        "Upgrades packages inside all active Distrobox containers across distributions"
    )
    unit_name = "container"
    unit_name_plural = "containers"
    default_timeout = 900

    def _availability(self, ctx: UpdateContext) -> str:
        if ctx.which("distrobox") is None:
            return "not-installed"
        code, out, _ = ctx.run_cmd(
            ["distrobox", "list", "--no-color"],
            timeout=5,
            read_only=True,
        )
        if code != 0:
            return "unavailable"
        has_containers = any(
            "|" in line and not line.strip().lower().startswith("id")
            for line in out.splitlines()
        )
        return "active" if has_containers else "no-targets"

    def is_available(self, ctx: UpdateContext) -> bool:
        return self._availability(ctx) in ("active", "unavailable")

    def availability_status(self, ctx: UpdateContext) -> str:
        return self.format_availability(self._availability(ctx))

    def run(self, ctx: UpdateContext) -> StepResult:
        code, out, err = ctx.run_cmd(
            ["distrobox", "upgrade", "--all"], timeout=self.default_timeout
        )

        if code != 0:
            return StepResult(
                "error", "Distrobox upgrade failed", error_output=err or out
            )

        # Parse which containers were upgraded.
        # Distrobox writes "Upgrading <name>..." to stderr while package manager
        # output goes to stdout (separated per container by "distrobox: Installing basic packages...").
        def _has_upgrade_activity(text: str) -> bool:
            for line in text.splitlines():
                line_l = line.lower()
                if any(
                    token in line_l
                    for token in [
                        "upgrading ",
                        "upgrading:",
                        "installing:",
                        "upgraded:",
                    ]
                ) and (
                    "nothing to do" not in line_l
                    and "there is nothing to do" not in line_l
                ):
                    return True
            return False

        updated_containers: list[str] = []
        out_text = out or ""
        err_text = err or ""
        err_boxes = re.findall(r"Upgrading\s+([\w\.\-_]+)\.\.\.", err_text)
        out_has_boxes = bool(re.search(r"Upgrading\s+([\w\.\-_]+)\.\.\.", out_text))

        if err_boxes and not out_has_boxes:
            marker = "distrobox: Installing basic packages..."
            raw_chunks = out_text.split(marker)
            chunks = raw_chunks[1:] if len(raw_chunks) > 1 else [out_text]
            if len(chunks) == len(err_boxes):
                for box_name, chunk in zip(err_boxes, chunks, strict=False):
                    if _has_upgrade_activity(chunk):
                        updated_containers.append(box_name)
            elif _has_upgrade_activity(out_text):
                updated_containers.extend(err_boxes)
        else:
            current_box = None
            box_had_update = False
            combined = f"{out_text}\n{err_text}"
            for line in combined.splitlines():
                m = re.search(r"Upgrading\s+([\w\.\-_]+)\.\.\.", line)
                if m:
                    if current_box and box_had_update:
                        updated_containers.append(current_box)
                    current_box = m.group(1)
                    box_had_update = False
                    continue

                if _has_upgrade_activity(line):
                    box_had_update = True

            if current_box and box_had_update:
                updated_containers.append(current_box)

        updated_containers = list(dict.fromkeys(updated_containers))

        if updated_containers:
            count = len(updated_containers)
            return StepResult(
                "ok",
                f"{count} container{'s' if count != 1 else ''} updated",
                details=updated_containers,
            )

        return StepResult("unchanged")
