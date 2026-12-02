import io
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from agent_usage import cli, providers

ACCOUNT = {"provider": "claude", "id": "system", "label": "a@example.com", "home": None, "source": "system", "email": "a@example.com"}
REPORT = {"status": "ok", "plan": "Max 5x", "windows": [providers.window("5h", 40, providers.now(), providers.FIVE_HOURS),
                                                        providers.window("주간", 100, None, providers.WEEK)]}


class UsageTest(unittest.TestCase):
    def usage(self, state, setup=lambda root: None):
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(cli.cache.save, "__defaults__", (Path(folder) / "reports.json",)), \
                mock.patch.object(cli.cache.load, "__defaults__", (Path(folder) / "reports.json",)), \
                mock.patch.object(cli.characters.installed, "__defaults__", (Path(folder) / "characters",)), \
                mock.patch.object(cli.accounts, "load_state", return_value=state), \
                mock.patch.object(cli.accounts, "list_accounts", return_value=[ACCOUNT]), \
                mock.patch.object(providers, "fetch", return_value=REPORT):
            setup(Path(folder) / "characters")
            out = io.StringIO()
            with redirect_stdout(out):
                cli.usage(force=True)
        return json.loads(out.getvalue())

    def test_usage_prints_reports_with_headline(self):
        payload = self.usage({"accounts": [], "selected": {}})
        report = payload["accounts"][0]["report"]
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["headline"]["seconds"], providers.WEEK)
        self.assertIsInstance(report["windows"][0]["reset_at"], str)
        self.assertEqual(payload["characters"]["current"], "orb")
        self.assertNotIn("character", payload)

    def test_chosen_character_gets_a_page_per_mood(self):
        def install(root):
            (root / "cat" / "assets").mkdir(parents=True)
            (root / "cat" / "theme.json").write_text(json.dumps({"name": "Cat", "states": {"idle": ["idle.svg"], "sleeping": ["sleep.svg"]}}))
            for name in ("idle.svg", "sleep.svg"):
                (root / "cat" / "assets" / name).write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"/>')

        payload = self.usage({"accounts": [], "selected": {}, "settings": {"character": "cat"}}, install)
        self.assertEqual(payload["characters"]["installed"], [{"id": "cat", "name": "Cat"}])
        character = payload["character"]
        # 주간 한도 100% 라서 소진 상태이고, 조회 중이어도 더 나쁜 소진이 이긴다.
        self.assertEqual((character["mood"], character["loading_mood"]), ("exhausted", "exhausted"))
        self.assertIn("assets/sleep.svg", character["pages"]["exhausted"])
        self.assertIn("assets/idle.svg", character["pages"]["refreshing"])


class ClaudeKeychainTest(unittest.TestCase):
    def test_service_name_matches_claude_code(self):
        self.assertEqual(providers.claude_keychain_service(None), "Claude Code-credentials")
        self.assertRegex(providers.claude_keychain_service("/tmp/x"), r"^Claude Code-credentials-[0-9a-f]{8}$")

    def test_keychain_wins_on_macos(self):
        found = subprocess.CompletedProcess([], 0, stdout=json.dumps({"claudeAiOauth": {"accessToken": "k"}}), stderr="")
        with mock.patch.object(providers.sys, "platform", "darwin"), mock.patch.object(providers.subprocess, "run", return_value=found):
            self.assertEqual(providers.claude_oauth(None)["accessToken"], "k")

    def test_missing_keychain_item_falls_back_to_file(self):
        missing = subprocess.CompletedProcess([], 44, stdout="", stderr="")
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {"accessToken": "f"}}))
            with mock.patch.object(providers.sys, "platform", "darwin"), mock.patch.object(providers.subprocess, "run", return_value=missing):
                self.assertEqual(providers.claude_oauth(folder)["accessToken"], "f")

    def test_locked_keychain_is_an_error(self):
        locked = subprocess.CompletedProcess([], 36, stdout="", stderr="")
        with mock.patch.object(providers.sys, "platform", "darwin"), mock.patch.object(providers.subprocess, "run", return_value=locked):
            with self.assertRaises(RuntimeError):
                providers.claude_oauth(None)


if __name__ == "__main__":
    unittest.main()
