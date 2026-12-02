"""선택 기능: OpenAI 가 이미 풀어 준 Codex 한도를 CLIProxyAPI 가 쿨다운으로 계속 잠그고 있으면 푼다.

CLIProxyAPI 는 429 의 초기화 시각까지 업스트림에 다시 묻지 않는다. 그 사이 리셋권을 쓰거나 OpenAI 가 한도를 초기화하면
프록시만 모르고 계속 막는다. 관리 키가 설정돼 있지 않으면 아무것도 하지 않는다.
"""
import json
import os
import time

from . import providers
from .accounts import CONFIG_DIR
from .i18n import t

CONFIG_PATH = CONFIG_DIR / "cliproxy.json"


def settings():
    stored = json.loads(CONFIG_PATH.read_text()) if CONFIG_PATH.exists() else {}
    key = os.environ.get("CLIPROXY_MANAGEMENT_KEY", stored.get("management_key"))
    if not key:
        return None
    return os.environ.get("CLIPROXY_BASE_URL", stored.get("base_url", "http://127.0.0.1:8317")).rstrip("/"), key


def stale_marker(entry, now):
    """프록시가 마지막으로 본 일반 한도 중 아직 100% 로 남아 있는 관측 시각. 없으면 None."""
    observations = [entry.get("quota") or {}, *(entry.get("model_quotas") or {}).values()]
    marks = []
    for observation in observations:
        signals = observation.get("signals") or {}
        if signals.get("X-Codex-Active-Limit") in providers.IMAGE_LIMIT_IDS:
            continue
        for side in ("Primary", "Secondary"):
            if float(signals.get(f"X-Codex-{side}-Used-Percent") or 0) >= 100 and float(signals.get(f"X-Codex-{side}-Reset-At") or 0) > now:
                marks.append(observation.get("observed_at") or "")
    return max(marks, default=None)


def request(config, path, data=None):
    base, key = config
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    try:
        return providers.http_json(base + path, headers, data=json.dumps(data).encode() if data else None, method="POST" if data else None)[0]
    except providers.LoginExpired as error:
        raise RuntimeError(t("CLIProxy 관리 키가 거절됐습니다.")) from error


def release(open_emails, done, now=None):
    """open_emails 는 OpenAI 기준 한도가 남은 Codex 이메일. done 은 같은 관측에 두 번 풀지 않게 auth_index 별 마지막 관측을 기억한다.

    shortcut: 이메일로 프록시 계정을 찾는다. 한 이메일이 여러 워크스페이스에 있으면 모두 푼다. 문제가 되면 account_id 로 맞춘다.
    """
    config = settings()
    if not config or not open_emails:
        return []
    now = time.time() if now is None else now
    released = []
    for entry in request(config, "/v0/management/auth-files").get("files") or []:
        if entry.get("provider") != "codex" or entry.get("email") not in open_emails:
            continue
        marker = stale_marker(entry, now)
        if marker is None or done.get(entry["auth_index"]) == marker:
            continue
        request(config, "/v0/management/reset-quota", {"auth_index": entry["auth_index"]})
        done[entry["auth_index"]] = marker
        released.append(entry["email"])
    return released
