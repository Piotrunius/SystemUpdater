import unittest
from unittest.mock import Mock

from modules.base import UpdateContext
from modules.custom import CustomCommandModule


class CustomCommandModuleTests(unittest.TestCase):
    def _make_ctx(self, code: int, out: str = "", err: str = "") -> UpdateContext:
        ctx = UpdateContext()
        ctx.run_cmd = Mock(return_value=(code, out, err))
        return ctx

    def test_default_zero_exit_returns_completed(self):
        mod = CustomCommandModule("Task", "echo ok")
        res = mod.run(self._make_ctx(0, "all good\n"))
        self.assertEqual(res.status, "ok")
        self.assertEqual(res.message, "Completed")

    def test_unchanged_marker_without_message(self):
        mod = CustomCommandModule("Backup", "dotfiles-backup --sysupdate")
        res = mod.run(self._make_ctx(0, "SYSUPDATE_STATUS=unchanged\n"))
        self.assertEqual(res.status, "unchanged")
        self.assertEqual(res.message, "")

    def test_unchanged_marker_with_message(self):
        mod = CustomCommandModule("Backup", "dotfiles-backup --sysupdate")
        res = mod.run(
            self._make_ctx(0, "SYSUPDATE_STATUS=unchanged: nothing changed\n")
        )
        self.assertEqual(res.status, "unchanged")
        self.assertEqual(res.message, "nothing changed")

    def test_ok_marker_without_message_uses_updated(self):
        mod = CustomCommandModule("Backup", "dotfiles-backup --sysupdate")
        res = mod.run(self._make_ctx(0, "SYSUPDATE_STATUS=ok\n"))
        self.assertEqual(res.status, "ok")
        self.assertEqual(res.message, "updated")
        self.assertEqual(res.details, [])

    def test_ok_marker_with_details(self):
        mod = CustomCommandModule("Backup", "dotfiles-backup --sysupdate")
        res = mod.run(
            self._make_ctx(
                0,
                "SYSUPDATE_DETAIL=scripts\nSYSUPDATE_DETAIL=dotfiles\nSYSUPDATE_STATUS=ok\n",
            )
        )
        self.assertEqual(res.status, "ok")
        self.assertEqual(res.message, "updated")
        self.assertEqual(res.details, ["scripts", "dotfiles"])
        self.assertEqual(mod.unit_name, "item")
        self.assertEqual(mod.unit_name_plural, "items")

    def test_ok_marker_with_message(self):
        mod = CustomCommandModule("Backup", "dotfiles-backup --sysupdate")
        res = mod.run(self._make_ctx(0, "SYSUPDATE_STATUS=ok: synced dotfiles\n"))
        self.assertEqual(res.status, "ok")
        self.assertEqual(res.message, "synced dotfiles")

    def test_warn_marker_maps_to_warning(self):
        mod = CustomCommandModule("Backup", "dotfiles-backup --sysupdate")
        res = mod.run(
            self._make_ctx(0, "SYSUPDATE_STATUS=warn: saved locally (offline)\n")
        )
        self.assertEqual(res.status, "warning")
        self.assertEqual(res.message, "saved locally (offline)")

    def test_nonzero_exit_overrides_unchanged_marker(self):
        mod = CustomCommandModule("Backup", "dotfiles-backup --sysupdate")
        res = mod.run(
            self._make_ctx(1, "SYSUPDATE_STATUS=unchanged\n", "betterleaks failed\n")
        )
        self.assertEqual(res.status, "error")
        self.assertEqual(res.message, "Custom command failed")

    def test_last_marker_wins(self):
        mod = CustomCommandModule("Backup", "dotfiles-backup --sysupdate")
        res = mod.run(
            self._make_ctx(
                0,
                "SYSUPDATE_STATUS=unchanged\nSYSUPDATE_STATUS=ok: synced scripts\n",
            )
        )
        self.assertEqual(res.status, "ok")
        self.assertEqual(res.message, "synced scripts")


if __name__ == "__main__":
    unittest.main()
