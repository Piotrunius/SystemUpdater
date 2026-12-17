import unittest
import urllib.error
from unittest.mock import Mock, patch

from modules.base import UpdateContext
from modules.gearlever import GearLeverModule
from modules.proton import ProtonPlusModule
from modules.system_pm import parse_dnf_packages


class GearLeverAndGitHubTests(unittest.TestCase):
    def test_parse_dnf_packages_with_epoch_replacements(self):
        output = """
Package                     Arch   Version         Repository          Size
Upgrading:
 nobara-updater             noarch 0:2.0.1-75.fc44 nobara-updates   1.0 MiB
   replacing nobara-updater noarch 0:2.0.1-72.fc44 nobara-updates   1.0 MiB

Transaction Summary:
 Upgrading:          1 package
 Replacing:          1 package
"""
        packages = parse_dnf_packages(output)
        self.assertEqual(packages, ["nobara-updater"])

    @patch("modules.base.urllib.request.urlopen")
    def test_gearlever_skips_when_github_api_rate_limited(self, mock_urlopen):
        # Simulate GitHub 403 rate limit
        from email.message import Message

        headers = Message()
        headers["x-ratelimit-remaining"] = "0"
        error = urllib.error.HTTPError(
            url="https://api.github.com/",
            code=403,
            msg="rate limit exceeded",
            hdrs=headers,
            fp=None,
        )
        self.addCleanup(error.close)
        mock_urlopen.side_effect = error

        context = UpdateContext()
        context.run_cmd = Mock()

        result = GearLeverModule().run(context)

        self.assertEqual(result.status, "warning")
        self.assertIn("GitHub API rate limit reached", result.message)
        # Should not have called flatpak at all
        context.run_cmd.assert_not_called()

    @patch("modules.base.urllib.request.urlopen")
    def test_gearlever_skips_when_github_api_unreachable(self, mock_urlopen):
        mock_urlopen.side_effect = urllib.error.URLError("Connection refused")

        context = UpdateContext()
        context.run_cmd = Mock()

        result = GearLeverModule().run(context)

        self.assertEqual(result.status, "warning")
        self.assertIn("GitHub API unreachable or timed out", result.message)
        context.run_cmd.assert_not_called()

    @patch("modules.base.urllib.request.urlopen")
    def test_gearlever_detects_rate_limit_in_command_output(self, mock_urlopen):
        mock_resp = Mock()
        mock_resp.headers = {"x-ratelimit-remaining": "50"}
        mock_urlopen.return_value.__enter__.return_value = mock_resp

        context = UpdateContext()
        context.run_cmd = Mock(
            return_value=(
                0,
                '403 Client Error: rate limit exceeded for url: https://api.github.com/repos/...\n{"schema_version": 1, "updates": []}',
                "",
            )
        )

        result = GearLeverModule().run(context)

        self.assertEqual(result.status, "warning")
        self.assertEqual(result.message, "GitHub API rate limit reached")

    @patch("modules.base.urllib.request.urlopen")
    def test_gearlever_successful_update_with_json(self, mock_urlopen):
        mock_resp = Mock()
        mock_resp.headers = {"x-ratelimit-remaining": "50"}
        mock_urlopen.return_value.__enter__.return_value = mock_resp

        context = UpdateContext()
        context.run_cmd = Mock(
            side_effect=[
                (
                    0,
                    '{"schema_version": 1, "updates": [{"name": "Steam Art Manager"}]}',
                    "",
                ),
                (0, "Updated successfully", ""),
            ]
        )

        result = GearLeverModule().run(context)

        self.assertEqual(result.status, "ok")
        self.assertEqual(result.message, "1 appimage updated")
        self.assertEqual(result.details, ["Steam Art Manager"])

    @patch("modules.base.urllib.request.urlopen")
    def test_gearlever_reports_running_appimage_as_skipped_not_updated(
        self, mock_urlopen
    ):
        mock_resp = Mock()
        mock_resp.headers = {"x-ratelimit-remaining": "50"}
        mock_urlopen.return_value.__enter__.return_value = mock_resp

        context = UpdateContext()
        context.run_cmd = Mock(
            return_value=(
                0,
                '{"schema_version": 1, "updates": [{"name": "Antigravity", "path": "/home/user/AppImages/antigravity.appimage", "running": true}]}',
                "",
            )
        )

        result = GearLeverModule().run(context)

        self.assertEqual(result.status, "unchanged")
        self.assertEqual(result.message, "")
        self.assertEqual(result.details, [])
        self.assertEqual(len(result.warnings), 1)
        self.assertIn("Antigravity", result.warnings[0])
        self.assertEqual(context.run_cmd.call_count, 1)

    @patch("modules.base.urllib.request.urlopen")
    def test_gearlever_filters_out_apps_skipped_during_update_output(
        self, mock_urlopen
    ):
        mock_resp = Mock()
        mock_resp.headers = {"x-ratelimit-remaining": "50"}
        mock_urlopen.return_value.__enter__.return_value = mock_resp

        context = UpdateContext()
        context.run_cmd = Mock(
            side_effect=[
                (
                    0,
                    '{"schema_version": 1, "updates": [{"name": "Antigravity", "path": "/home/user/AppImages/antigravity.appimage"}, {"name": "Obsidian", "path": "/home/user/AppImages/obsidian.appimage"}]}',
                    "",
                ),
                (
                    0,
                    "/home/user/AppImages/antigravity.appimage was skipped because the application is running; use --force to skip this check.\nUpdated Obsidian\n",
                    "",
                ),
            ]
        )

        result = GearLeverModule().run(context)

        self.assertEqual(result.status, "ok")
        self.assertEqual(result.message, "1 appimage updated")
        self.assertEqual(result.details, ["Obsidian"])
        self.assertEqual(len(result.warnings), 1)
        self.assertIn("Antigravity", result.warnings[0])

    @patch("modules.base.urllib.request.urlopen")
    def test_protonplus_skips_when_github_api_rate_limited(self, mock_urlopen):
        from email.message import Message

        headers = Message()
        headers["x-ratelimit-remaining"] = "0"
        error = urllib.error.HTTPError(
            url="https://api.github.com/",
            code=403,
            msg="rate limit exceeded",
            hdrs=headers,
            fp=None,
        )
        self.addCleanup(error.close)
        mock_urlopen.side_effect = error

        context = UpdateContext()
        context.run_cmd = Mock()

        result = ProtonPlusModule().run(context)

        self.assertEqual(result.status, "warning")
        self.assertIn("GitHub API rate limit reached", result.message)
        context.run_cmd.assert_not_called()

    @patch("modules.base.urllib.request.urlopen")
    def test_gearlever_formats_version_changes_when_present(self, mock_urlopen):
        mock_resp = Mock()
        mock_resp.headers = {"x-ratelimit-remaining": "50"}
        mock_urlopen.return_value.__enter__.return_value = mock_resp

        context = UpdateContext()
        context.run_cmd = Mock(
            side_effect=[
                (
                    0,
                    '{"schema_version": 1, "updates": [{"name": "App", "current_version": "1.0", "available_version": "2.0"}]}',
                    "",
                ),
                (0, "Updated", ""),
            ]
        )

        result = GearLeverModule().run(context)
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.details, ["App"])

    @patch("modules.base.urllib.request.urlopen")
    def test_gearlever_reports_appimage_names(self, mock_urlopen):
        mock_resp = Mock()
        mock_resp.headers = {"x-ratelimit-remaining": "50"}
        mock_urlopen.return_value.__enter__.return_value = mock_resp

        context = UpdateContext()
        context.run_cmd = Mock(
            side_effect=[
                (
                    0,
                    '{"schema_version": 1, "updates": [{"name": "Waywallen", "current_commit": "1a76dad", "available_commit": "8206f3f"}]}',
                    "",
                ),
                (0, "Updated", ""),
            ]
        )

        result = GearLeverModule().run(context)
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.details, ["Waywallen"])

    @patch("modules.base.urllib.request.urlopen")
    def test_gearlever_reports_appimage_from_path(self, mock_urlopen):
        mock_resp = Mock()
        mock_resp.headers = {"x-ratelimit-remaining": "50"}
        mock_urlopen.return_value.__enter__.return_value = mock_resp

        context = UpdateContext()
        context.run_cmd = Mock(
            side_effect=[
                (
                    0,
                    '{"schema_version": 1, "updates": [{"name": "TestApp", "path": "/fake/test.appimage"}]}',
                    "",
                ),
                (0, "Updated", ""),
            ]
        )

        mod = GearLeverModule()
        result = mod.run(context)

        self.assertEqual(result.status, "ok")
        self.assertEqual(result.details, ["TestApp"])

    def test_skills_ignores_summary_count_line(self):
        from modules.devtools import SkillsModule

        context = UpdateContext()
        raw_output = """Checking for skill updates…
Updating cloudflare…
  ✓ Updated cloudflare
✓ Updated 1 skill(s)
"""
        context.run_cmd = Mock(return_value=(0, raw_output, ""))
        result = SkillsModule().run(context)

        self.assertEqual(result.status, "ok")
        self.assertEqual(result.message, "1 skill updated")
        self.assertEqual(result.details, ["cloudflare"])

    def test_skills_reports_skill_name_without_hash(self):
        from modules.devtools import SkillsModule

        context = UpdateContext()
        raw_output = """Checking for skill updates…
Updating cloudflare…
  ✓ Updated cloudflare
✓ Updated 1 skill(s)
"""
        context.run_cmd = Mock(return_value=(0, raw_output, ""))
        mod = SkillsModule()
        result = mod.run(context)

        self.assertEqual(result.status, "ok")
        self.assertEqual(result.message, "1 skill updated")
        self.assertEqual(result.details, ["cloudflare"])

    def test_docker_reports_image_name_without_hash(self):
        from modules.docker import DockerModule

        context = UpdateContext()
        context.run_cmd = Mock(
            side_effect=[
                (0, "ghcr.io/pelican/panel:latest", ""),
                (
                    0,
                    "Digest: sha256:6d895cfb3a7cc8b939eda4f7f3cba5c45b569cd9532dad6e8da32cba76285654\nStatus: Downloaded newer image",
                    "",
                ),
            ]
        )
        result = DockerModule().run(context)

        self.assertEqual(result.status, "ok")
        self.assertEqual(
            result.details,
            ["ghcr.io/pelican/panel:latest"],
        )

    def test_docker_does_not_recreate_compose_services(self):
        from modules.docker import DockerModule

        context = UpdateContext()
        commands_run = []

        def mock_run(cmd, **kwargs):
            commands_run.append(cmd)
            if "images" in cmd:
                return (0, "ghcr.io/pelican/panel:latest", "")
            if "pull" in cmd:
                return (
                    0,
                    "Digest: sha256:6d895cfb3a7cc8b939eda4f7f3cba5c45b569cd9532dad6e8da32cba76285654\nStatus: Downloaded newer image",
                    "",
                )
            return (0, "", "")

        context.run_cmd = Mock(side_effect=mock_run)
        result = DockerModule().run(context)

        self.assertEqual(result.status, "ok")
        self.assertEqual(
            result.details,
            ["ghcr.io/pelican/panel:latest"],
        )
        self.assertFalse(
            any("compose" in cmd for cmd in commands_run),
            "Docker module should not invoke docker compose",
        )

    def test_docker_skips_local_images_without_digest_and_retries_pull(self):
        from modules.docker import DockerModule

        context = UpdateContext()
        context.run_cmd = Mock(
            side_effect=[
                (
                    0,
                    "local-dev:latest\t<none>\nghcr.io/pelican/panel:latest\tsha256:abc\n",
                    "",
                ),
                (0, "Status: Downloaded newer image\n", ""),
            ]
        )
        result = DockerModule().run(context)

        self.assertEqual(result.status, "ok")
        self.assertEqual(result.details, ["ghcr.io/pelican/panel:latest"])
        pull_call = context.run_cmd.call_args_list[1]
        self.assertEqual(
            pull_call.args[0], ["docker", "pull", "ghcr.io/pelican/panel:latest"]
        )
        self.assertEqual(pull_call.kwargs.get("retries"), 1)

    @patch("modules.base.urllib.request.urlopen")
    def test_protonplus_detects_successfully_updated_runner(self, mock_urlopen):
        mock_resp = Mock()
        mock_resp.headers = {"x-ratelimit-remaining": "50"}
        mock_urlopen.return_value.__enter__.return_value = mock_resp

        context = UpdateContext()
        context.run_cmd = Mock(
            return_value=(
                0,
                "Updating all runners...\nUpdating Proton-GE...\r\r\x1b[2K\r\x1b[32mSuccessfully updated Proton-GE\n\x1b[0mUpdating Proton-CachyOS...\r\r\x1b[2K\r\x1b[32mAlready up to date: Proton-CachyOS\n\x1b[0m",
                "",
            )
        )

        result = ProtonPlusModule().run(context)

        self.assertEqual(result.status, "ok")
        self.assertEqual(result.message, "1 runner updated")
        self.assertEqual(result.details, ["Proton-GE"])

    def test_flatpak_detects_piped_updating_lines(self):
        from modules.flatpak import FlatpakModule

        context = UpdateContext()
        context.run_cmd = Mock(
            side_effect=[
                (
                    0,
                    "Updating runtime/org.gnome.Platform/x86_64/51\nUpdating app/org.torproject.torbrowser-launcher/x86_64/stable\n",
                    "",
                ),
                (0, "Nothing to update.\n", ""),
            ]
        )

        result = FlatpakModule().run(context)

        self.assertEqual(result.status, "ok")
        self.assertEqual(result.message, "2 packages updated")
        self.assertEqual(
            result.details,
            ["org.gnome.Platform", "org.torproject.torbrowser-launcher"],
        )

    def test_distrobox_detects_updates_with_split_stdout_and_stderr(self):
        from modules.distrobox import DistroboxModule

        context = UpdateContext()
        stdout = (
            "distrobox: Installing basic packages...\n"
            ":: Starting full system upgrade...\n"
            "upgrading llvm-libs...\n"
            "distrobox: Installing basic packages...\n"
            "Nothing to do.\n"
        )
        stderr = "Upgrading arch...\nUpgrading fedora...\n"
        context.run_cmd = Mock(return_value=(0, stdout, stderr))

        result = DistroboxModule().run(context)

        self.assertEqual(result.status, "ok")
        self.assertEqual(result.message, "1 container updated")
        self.assertEqual(result.details, ["arch"])


if __name__ == "__main__":
    unittest.main()
