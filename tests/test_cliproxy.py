import unittest
from unittest import mock

from agent_usage import cliproxy

NOW = 1_000_000


def entry(email, used, reset_at, observed="t1", limit="premium"):
    signals = {"X-Codex-Active-Limit": limit, "X-Codex-Primary-Used-Percent": str(used), "X-Codex-Primary-Reset-At": str(reset_at)}
    return {"provider": "codex", "email": email, "auth_index": email, "quota": {"observed_at": observed, "signals": signals}}


class ReleaseTest(unittest.TestCase):
    def run_release(self, files, open_emails, done):
        calls = []

        def request(_config, path, data=None):
            calls.append(data)
            return {"files": files} if path.endswith("auth-files") else {"status": "ok"}

        with mock.patch.object(cliproxy, "settings", return_value=("http://proxy", "key")), mock.patch.object(cliproxy, "request", request):
            released = cliproxy.release(open_emails, done, now=NOW)
        return released, [call for call in calls if call]

    def test_releases_only_stale_open_accounts_once(self):
        files = [entry("open@x", 100, NOW + 60), entry("closed@x", 100, NOW + 60), entry("fresh@x", 40, NOW + 60),
                 entry("expired@x", 100, NOW - 60), entry("image@x", 100, NOW + 60, limit="imagegen_premium")]
        done = {}
        released, resets = self.run_release(files, {"open@x", "fresh@x", "expired@x", "image@x"}, done)
        self.assertEqual(released, ["open@x"])
        self.assertEqual(resets, [{"auth_index": "open@x"}])
        self.assertEqual(self.run_release(files, {"open@x"}, done)[0], [])
        files[0]["quota"]["observed_at"] = "t2"
        self.assertEqual(self.run_release(files, {"open@x"}, done)[0], ["open@x"])

    def test_does_nothing_without_key(self):
        with mock.patch.object(cliproxy, "settings", return_value=None), mock.patch.object(cliproxy, "request") as request:
            self.assertEqual(cliproxy.release({"a@x"}, {}), [])
        request.assert_not_called()


if __name__ == "__main__":
    unittest.main()
