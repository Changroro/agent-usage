import fcntl
import json
import os
import shutil
import subprocess
import re
import uuid
from contextlib import contextmanager
from pathlib import Path

from . import providers
from .i18n import t

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "agent-usage"
STATE_PATH = CONFIG_DIR / "accounts.json"
PROVIDERS = ("codex", "claude", "antigravity")
REFRESH_CHOICES = (2, 5, 10, 15, 30)
# 리눅스 위젯과 맥 앱이 같이 쓰는 설정 기본값. "orb" 는 characters.ORB 와 같다(순환 import 를 피하려고 글자로 둔다).
DEFAULT_SETTINGS = {"refresh_minutes": 5, "display": "used", "agents": list(PROVIDERS), "indicators": True, "language": "system",
                    "alerts": False, "alert_threshold": 90, "all_accounts": False, "character": "orb",
                    "size": 72, "opacity": 100, "always_on_top": True}
URL = re.compile(r"https://[^\s\x1b\x07]+")
ANSI = re.compile(r"\x1b\][^\x07\x1b]*(\x07|\x1b\\)|\x1b\[[0-9;?]*[A-Za-z]")


def load_state():
    if not STATE_PATH.exists():
        return {"accounts": [], "selected": {}}
    return json.loads(STATE_PATH.read_text())


def settings(state):
    return {**DEFAULT_SETTINGS, **state.get("settings", {})}


def save_state(state):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    temporary = STATE_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2))
    temporary.replace(STATE_PATH)


@contextmanager
def state_lock():
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    with (CONFIG_DIR / ".accounts.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def system_accounts():
    codex_home = Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))
    yield {"provider": "codex", "id": "system", "label": None, "home": str(codex_home), "source": "system"}
    yield {"provider": "claude", "id": "system", "label": None, "home": os.environ.get("CLAUDE_CONFIG_DIR"), "source": "system"}
    yield {"provider": "antigravity", "id": "system", "label": None, "home": None, "source": "system"}


def account_email(account):
    try:
        if account["provider"] == "codex":
            return providers.codex_identity(account["home"])[1]
        if account["provider"] == "claude":
            return providers.claude_email(account["home"])
        if account["provider"] == "antigravity":
            return providers.antigravity_email(account["home"])
    except (OSError, KeyError, ValueError, IndexError, subprocess.SubprocessError):
        return None
    return None


def list_accounts(state, *, include_duplicates=False):
    seen = {}
    result = []
    for account in [*system_accounts(), *({**item, "source": "own"} for item in state["accounts"])]:
        if account["source"] == "system" and account["provider"] in state.get("hidden_system", []):
            continue
        email = account_email(account)
        if account["provider"] == "codex":
            try:
                key = ("codex", *providers.codex_identity(account["home"]))
            except (OSError, KeyError, ValueError, IndexError):
                key = ("codex", account["id"])
            if key in seen:
                if not include_duplicates:
                    continue
                account["duplicate_of"] = seen[key]
            else:
                seen[key] = account["id"]
        fallback = t("시스템 기본값") if account["source"] == "system" else t("이름 없는 계정")
        result.append({**account, "label": account.get("label") or email or fallback, "email": email})
    return result


def has_credentials(account):
    home = account["home"]
    try:
        if account["provider"] == "codex":
            providers.codex_headers(home)
            return True
        if account["provider"] == "claude":
            return bool(providers.claude_oauth(home).get("accessToken"))
    except providers.LoginExpired:
        return False
    return False


class LoginSession:
    """로그인 CLI 를 터미널 없이 실행한다. CLI 가 직접 브라우저를 열고, 붙여 넣을 코드는 pty 로 넘긴다."""

    def __init__(self, account, new=False):
        self.account = account
        self.new = new
        self.provider = account["provider"]
        self.label = account["label"] or self.provider
        self.url = None
        self.cancelled = False
        self.lines = []
        env = providers.LOGIN_ENV[self.provider](account["home"]) if account["home"] else {}
        # agy 는 stdin 이 파이프면 로그인을 거부해서 pty 를 stdin 으로 준다.
        self.master, slave = os.openpty()
        try:
            self.process = subprocess.Popen(providers.LOGIN_COMMANDS[self.provider], stdin=slave, stdout=subprocess.PIPE,
                                            stderr=subprocess.STDOUT, env={**os.environ, **env}, text=True, errors="replace")
        except OSError:
            os.close(self.master)
            raise
        finally:
            os.close(slave)

    def read(self, on_change):
        for line in self.process.stdout:
            clean = ANSI.sub("", line).strip()
            if clean:
                self.lines.append(clean)
            if self.url is None and (match := URL.search(line)):
                self.url = match.group(0)
                on_change()
        self.process.stdout.close()
        self.process.wait()
        os.close(self.master)

    def send_code(self, code):
        os.write(self.master, code.encode() + b"\n")

    def cancel(self):
        self.cancelled = True
        self.process.terminate()

    def result(self, state):
        account = self.account
        saved = False
        updated = dict(state)
        try:
            if self.cancelled or self.process.returncode != 0:
                return False, self.lines[-1] if self.lines else ""
            if self.provider == "antigravity":
                providers.fetch_antigravity(account)
            elif not has_credentials(account):
                return False, t("로그인 필요")
            if self.new:
                updated["accounts"] = [*state["accounts"], {**account, "registered": True}]
            elif account["id"] == "system":
                updated["hidden_system"] = [provider for provider in state.get("hidden_system", []) if provider != self.provider]
            else:
                if not any(item["id"] == account["id"] for item in state["accounts"]):
                    raise ValueError(f"unknown account: {account['id']}")
                updated["accounts"] = [{**item, "registered": True} if item["id"] == account["id"] else item for item in state["accounts"]]
            save_state(updated)
            state.update(updated)
            saved = True
            return True, ""
        except Exception as error:
            return False, str(error)
        finally:
            if self.new and not saved:
                delete_home(account)


def add_account(provider, label):
    if provider not in PROVIDERS:
        raise ValueError(provider)
    account_id = str(uuid.uuid4())
    home = CONFIG_DIR / "homes" / provider / account_id
    home.mkdir(parents=True, mode=0o700)
    try:
        return LoginSession({"provider": provider, "id": account_id, "label": label or None, "home": str(home)}, new=True)
    except OSError:
        home.rmdir()
        raise


def relogin(account):
    return LoginSession(account)


def rename_account(state, account_id, label):
    for item in state["accounts"]:
        if item["id"] == account_id:
            item["label"] = label or None
    save_state(state)


def delete_home(item):
    home = Path(item["home"])
    target = CONFIG_DIR.resolve() / "homes" / item["provider"] / item["id"]
    if (item["provider"] not in PROVIDERS or item["id"] in ("", ".", "..", "system")
            or Path(item["id"]).name != item["id"]
            or home.resolve() != target):
        raise RuntimeError(t("이 위젯이 만든 계정만 지울 수 있습니다."))
    if item["provider"] == "claude":
        providers.remove_claude_keychain(str(home))
    if target.exists():
        shutil.rmtree(target)


def remove_account(state, account_id, provider=None):
    if account_id == "system":
        if provider not in PROVIDERS:
            raise ValueError(provider)
        hidden = state.setdefault("hidden_system", [])
        if provider not in hidden:
            hidden.append(provider)
    else:
        item = next((item for item in state["accounts"] if item["id"] == account_id
                     and (provider is None or provider == item["provider"])), None)
        if item is None:
            raise ValueError(f"unknown account: {account_id}")
        provider = item["provider"]
        delete_home(item)
        state["accounts"].remove(item)
    if state["selected"].get(provider) == account_id:
        del state["selected"][provider]
    save_state(state)
