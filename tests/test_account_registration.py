import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from agent_usage import accounts, cli, providers


class RegistrationTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        for name, value in (("CONFIG_DIR", root), ("STATE_PATH", root / "accounts.json")):
            patched = patch.object(accounts, name, value)
            patched.start()
            self.addCleanup(patched.stop)

    def login_attempt(self, code):
        with patch.dict(providers.LOGIN_COMMANDS, codex=[sys.executable, "-c", code]):
            return accounts.add_account("codex", "work")

    def test_success_is_saved_only_after_authentication(self):
        session = self.login_attempt("""
import json, os
from pathlib import Path
tokens = {"access_token": "fixture", "account_id": "fixture"}
(Path(os.environ["CODEX_HOME"]) / "auth.json").write_text(json.dumps({"tokens": tokens}))
""")
        self.assertEqual(accounts.load_state()["accounts"], [])
        session.read(lambda: None)
        state = accounts.load_state()
        self.assertTrue(session.result(state)[0])
        self.assertEqual([item["label"] for item in accounts.load_state()["accounts"]], ["work"])

    def test_failed_empty_and_cancelled_attempts_leave_no_account_or_home(self):
        for code, cancel in (("raise SystemExit(1)", False), ("pass", False), ("import time; time.sleep(60)", True)):
            with self.subTest(code=code):
                session = self.login_attempt(code)
                if cancel:
                    session.cancel()
                session.read(lambda: None)
                self.assertFalse(session.result(accounts.load_state())[0])
                self.assertEqual(accounts.load_state()["accounts"], [])
                self.assertEqual(list((accounts.CONFIG_DIR / "homes/codex").iterdir()), [])

    def test_missing_cli(self):
        with patch.dict(providers.LOGIN_COMMANDS, codex=["/missing-login-cli"]), self.assertRaises(FileNotFoundError):
            accounts.add_account("codex", "")
        self.assertEqual(accounts.load_state()["accounts"], [])
        self.assertEqual(list((accounts.CONFIG_DIR / "homes/codex").iterdir()), [])

    def test_old_unfinished_entry_can_be_removed_without_removing_registered_account(self):
        home = accounts.CONFIG_DIR / "homes/codex/old"
        home.mkdir(parents=True)
        old = {"provider": "codex", "id": "old", "label": None, "home": str(home)}
        verified = {**old, "id": "verified", "home": str(home.parent / "verified"), "registered": True}
        accounts.save_state({"accounts": [old, verified], "selected": {"codex": "old"}})
        out = io.StringIO()
        with patch.object(accounts, "system_accounts", return_value=[]), \
             patch.object(cli.cache, "load", return_value=({}, {}, {})), patch.object(cli.cache, "save"), \
             patch.object(cli.characters, "installed", return_value=({}, {})), \
             patch.object(providers, "fetch", return_value={"status": "expired", "windows": []}), redirect_stdout(out):
            cli.usage(False)
        rows = json.loads(out.getvalue())["accounts"]
        self.assertEqual([(row["id"], row["registered"]) for row in rows], [("old", False), ("verified", True)])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["remove-account", "codex", "old"]), 0)
        self.assertFalse(home.exists())
        self.assertEqual(accounts.load_state(), {"accounts": [verified], "selected": {}})

    def test_removing_and_reconnecting_system_leaves_cli_home_intact(self):
        system_home = accounts.CONFIG_DIR / "system-codex"
        system_home.mkdir()
        auth = system_home / "auth.json"
        auth.write_text(json.dumps({"tokens": {"account_id": "fixture", "access_token": "fixture"}}))
        state = {"accounts": [], "selected": {"codex": "system"}}
        system = {"provider": "codex", "id": "system", "source": "system", "home": str(system_home), "label": None}
        with patch.object(accounts, "system_accounts", return_value=[system]), \
             patch.dict(providers.LOGIN_COMMANDS, codex=[sys.executable, "-c", "pass"]):
            accounts.remove_account(state, "system", "codex")
            self.assertEqual(accounts.list_accounts(state), [])
            self.assertTrue(auth.exists())
            session = accounts.relogin(system)
            session.read(lambda: None)
            self.assertTrue(session.result(state)[0])
            self.assertEqual([row["id"] for row in accounts.list_accounts(state)], ["system"])
