import contextlib
import io
import json
import os
import re
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from live_status import (
    LiveStatusWriter,
    format_timeout_label,
    print_live_status,
    read_live_status,
)
from main import parse_args
from modules.system_pm import SystemPackagesModule


class LiveStatusTests(unittest.TestCase):
    def test_writer_persists_redacted_state_with_0600_permissions_and_cleans_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            status_path = Path(tmp) / "sysupdate.status.json"
            writer = LiveStatusWriter(path=str(status_path))
            mod = SystemPackagesModule()

            writer.start_step(3, 12, mod, 1800)
            mode = stat.S_IMODE(os.stat(status_path).st_mode)
            self.assertEqual(mode, 0o600)

            writer.set_command(
                ["sudo", "dnf", "upgrade", "token=secret123", "-y"],
                timeout=1800,
                sensitive_output=False,
                read_only=False,
            )
            # Read-only probe must not overwrite the primary command for this step
            writer.set_command(
                ["dnf", "needs-restarting", "-r"],
                timeout=30,
                read_only=True,
            )
            # Reset throttle timer to verify output line flush
            writer._last_flush_mono = 0.0
            writer.record_output_line("\x1b[32mRebuilding initramfs\x1b[0m\n")
            writer._last_flush_mono = 0.0
            writer.record_output_line("Authorization: Bearer supersecretvalue")

            data = read_live_status(str(status_path))
            self.assertIsNotNone(data)
            assert data is not None
            self.assertEqual(data["pid"], os.getpid())
            self.assertEqual(data["step_index"], 3)
            self.assertEqual(data["step_total"], 12)
            self.assertEqual(data["module_name"], "System")
            self.assertIn("token=[REDACTED]", data["command"])
            self.assertNotIn("secret123", data["command"])
            self.assertNotIn("needs-restarting", data["command"])
            self.assertEqual(
                data["recent_output"],
                ["Rebuilding initramfs", "Authorization: Bearer [REDACTED]"],
            )

            writer.cleanup()
            self.assertFalse(status_path.exists())
            self.assertIsNone(read_live_status(str(status_path)))

    def test_writer_withholds_sensitive_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            status_path = Path(tmp) / "status.json"
            writer = LiveStatusWriter(path=str(status_path))
            writer.start_step(1, 2, SystemPackagesModule(), 300)
            writer.set_command(
                ["gh", "auth", "token"], timeout=30, sensitive_output=True
            )
            writer._last_flush_mono = 0.0
            writer.record_output_line("ghp_supersecrettokenvalue", sensitive=True)

            data = read_live_status(str(status_path))
            assert data is not None
            self.assertTrue(data["output_withheld"])
            self.assertEqual(data["recent_output"], [])

            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                print_live_status(data, use_color=False, terminal_width=80)
            plain = out.getvalue()
            self.assertIn("(output withheld)", plain)
            self.assertNotIn("ghp_supersecrettokenvalue", plain)

    def test_read_live_status_rejects_invalid_or_dead_pid(self):
        with tempfile.TemporaryDirectory() as tmp:
            status_path = Path(tmp) / "status.json"
            status_path.write_text("{not json", encoding="utf-8")
            self.assertIsNone(read_live_status(str(status_path)))

            status_path.write_text(
                json.dumps({"pid": 99999999, "module_name": "System"}),
                encoding="utf-8",
            )
            with patch("live_status._is_pid_alive", return_value=False):
                self.assertIsNone(read_live_status(str(status_path)))

    def test_print_live_status_inactive_and_active_rendering(self):
        inactive_out = io.StringIO()
        with contextlib.redirect_stdout(inactive_out):
            print_live_status(None, use_color=False, terminal_width=80)
        self.assertEqual(inactive_out.getvalue().strip(), "No active update run.")

        now = time.time()
        payload = {
            "pid": os.getpid(),
            "run_started_at": now - 269,
            "step_index": 3,
            "step_total": 12,
            "module_key": "system",
            "module_name": "System",
            "module_category": "System Core",
            "step_started_at": now - 258,
            "last_activity_at": now - 22,
            "module_timeout": 1800,
            "command": "sudo dnf upgrade --refresh -y",
            "command_timeout": 1800,
            "output_withheld": False,
            "recent_output": [
                "Rebuilding initramfs for installed kernel 7.3.6-200.nobara.fc44.x86_64...",
                "Rebuilding initramfs for installed kernel 7.3.8-201.nobara.fc44.x86_64...",
            ],
        }
        active_out = io.StringIO()
        with (
            contextlib.redirect_stdout(active_out),
            patch("live_status.time.time", return_value=now),
        ):
            print_live_status(payload, use_color=False, terminal_width=80)
        plain = re.sub(r"\x1b\[[0-9;]*m", "", active_out.getvalue())
        self.assertIn("── System Updater ─ Live Status ─ 4m 29s", plain)
        self.assertIn("[:] System: working (4m 18s)", plain)
        self.assertNotIn("quiet", plain)
        self.assertIn("Step:    3/12 (System Core)", plain)
        self.assertIn("Timeout: 30m (25m 42s remaining)", plain)
        self.assertIn("Command: $ sudo dnf upgrade --refresh -y", plain)
        self.assertIn("── Recent Output", plain)
        self.assertIn("Rebuilding initramfs for installed kernel 7.3.8", plain)

        # Empty output omits Recent Output section
        payload_empty = dict(payload)
        payload_empty["recent_output"] = []
        empty_out = io.StringIO()
        with (
            contextlib.redirect_stdout(empty_out),
            patch("live_status.time.time", return_value=now),
        ):
            print_live_status(payload_empty, use_color=False, terminal_width=80)
        self.assertNotIn("Recent Output", empty_out.getvalue())

    def test_format_timeout_label_and_parse_args_status(self):
        self.assertEqual(format_timeout_label(45), "45s")
        self.assertEqual(format_timeout_label(90), "1m 30s")
        self.assertEqual(format_timeout_label(1800), "30m")

        with patch.object(sys, "argv", ["sysupdate", "--status"]):
            args = parse_args()
            self.assertTrue(args.status)

    def test_carriage_return_progress_frame_init_phase_and_lock_verification(self):
        import fcntl

        with tempfile.TemporaryDirectory() as tmp:
            status_path = Path(tmp) / "status.json"
            lock_path = Path(tmp) / "run.lock"

            with LiveStatusWriter(path=str(status_path)) as writer:
                writer.set_phase(
                    "Awaiting sudo authentication",
                    category="Authentication",
                    command="sudo -v",
                )
                writer._last_flush_mono = 0.0
                writer.record_output_line(
                    "10% | 1.0 KiB/s\r50% | 3.2 KiB/s\r\x1b[32m100% | 6.3 KiB/s\x1b[0m\r\n"
                )

                # Without lock held, explicit lock_path validation treats status as inactive
                lock_path.write_text("123\n", encoding="utf-8")
                self.assertIsNone(
                    read_live_status(str(status_path), lock_path=str(lock_path))
                )

                # With flock actively held, status is recognized as live
                with open(lock_path, "a+", encoding="utf-8") as lock_fd:
                    fcntl.flock(lock_fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    try:
                        data = read_live_status(
                            str(status_path), lock_path=str(lock_path)
                        )
                    finally:
                        fcntl.flock(lock_fd.fileno(), fcntl.LOCK_UN)

                self.assertIsNotNone(data)
                assert data is not None
                self.assertEqual(data["recent_output"], ["100% | 6.3 KiB/s"])

                phase_out = io.StringIO()
                with contextlib.redirect_stdout(phase_out):
                    print_live_status(data, use_color=False, terminal_width=80)
                rendered = phase_out.getvalue()
                self.assertIn("Awaiting sudo authentication", rendered)
                self.assertIn("Phase:   Authentication", rendered)
                self.assertNotIn("Timeout:", rendered)

            # Context manager exit cleans up the status file automatically
            self.assertFalse(status_path.exists())


if __name__ == "__main__":
    unittest.main()
