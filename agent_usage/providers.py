import base64
import getpass
import hashlib
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .i18n import t

WHAM = "https://chatgpt.com/backend-api/wham"
IMAGE_LIMIT_IDS = ("imagegen_premium", "image_gen")
# keyring 이 막히면 agy 가 HOME 아래 파일에 토큰을 저장한다. 추가 계정을 시스템 계정과 분리하는 유일한 방법이다.
NO_KEYRING = {"DBUS_SESSION_BUS_ADDRESS": "unix:path=/nonexistent"}


class LoginExpired(RuntimeError):
    pass


class RateLimited(RuntimeError):
    pass


def now():
    return datetime.now(timezone.utc)


def from_epoch(value):
    return datetime.fromtimestamp(float(value), timezone.utc) if value not in (None, "") else None


def from_iso(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) and value else None


FIVE_HOURS = 18000
WEEK = 604800
BACKOFF_START = 300
BACKOFF_MAX = 1800


def window(label, used, reset_at, seconds):
    """seconds 는 한도 길이다. 상단바·부채꼴에 어느 한도를 보여 줄지 고를 때 쓴다."""
    if not isinstance(used, (int, float)):
        raise RuntimeError(t("사용률 값이 올바르지 않습니다: {v0}", v0=label))
    return {"label": label, "used": max(0.0, min(100.0, float(used))), "reset_at": reset_at, "seconds": seconds}


def http_json(url, headers, data=None, method=None):
    request = urllib.request.Request(url, data=data, method=method, headers={"User-Agent": "agent-usage", **headers})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.load(response), response.headers
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            raise LoginExpired(t("로그인 만료")) from error
        if error.code == 429:
            raise RateLimited(t("대기")) from error
        raise RuntimeError(f"HTTP {error.code}: {url}") from error


def window_label(seconds):
    return {18000: "5h", 86400: "24h", 604800: t("주간")}.get(seconds) or (f"{seconds // 86400}d" if seconds % 86400 == 0 else f"{seconds // 3600}h")


# Codex

def jwt_claims(token):
    payload = token.split(".")[1]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


def codex_identity(home):
    tokens = json.loads((Path(home) / "auth.json").read_text())["tokens"]
    claims = jwt_claims(tokens["id_token"])
    email = claims.get("email") or claims.get("https://api.openai.com/profile", {}).get("email")
    return tokens["account_id"], email


def codex_headers(home):
    path = Path(home) / "auth.json"
    if not path.exists():
        raise LoginExpired(t("로그인 필요"))
    tokens = json.loads(path.read_text()).get("tokens") or {}
    if not tokens.get("access_token"):
        raise LoginExpired(t("로그인 필요"))
    return {"Authorization": f"Bearer {tokens['access_token']}", "ChatGPT-Account-Id": tokens["account_id"], "originator": "codex_cli_rs"}


def codex_refresh(home):
    # 토큰 갱신은 Codex 자신에게 맡긴다. 직접 갱신하면 CLI 가 쥔 refresh token 이 무효가 된다.
    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "agent-usage", "version": "0.1.0"}}},
        {"jsonrpc": "2.0", "method": "initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "account/rateLimits/read"},
    ]
    process = subprocess.Popen(["codex", "app-server"], env={**os.environ, "CODEX_HOME": str(home)},
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        process.stdin.write("".join(json.dumps(message) + "\n" for message in messages))
        process.stdin.flush()
        for line in process.stdout:
            reply = json.loads(line)
            if reply.get("id") == 2:
                return "result" in reply
    finally:
        process.kill()
    return False


def parse_reset_credits(payload):
    count = payload.get("available_count")
    credits = payload.get("credits")
    if not isinstance(count, int) or not isinstance(credits, list):
        raise RuntimeError(t("Codex 리셋권 응답 형식이 올바르지 않습니다."))
    available = [{"id": credit["id"], "expires": from_iso(credit.get("expires_at"))} for credit in credits if credit.get("status") == "available"]
    if len(available) != count:
        raise RuntimeError(t("Codex 리셋권 수와 만기일 수가 일치하지 않습니다."))
    # Codex CLI 처럼 만료가 빠른 순, 만료일이 없는 것은 맨 뒤.
    return {"count": count, "credits": sorted(available, key=lambda credit: (credit["expires"] is None, credit["expires"] or now()))}


def parse_image_headers(headers):
    if headers.get("x-codex-active-limit") not in IMAGE_LIMIT_IDS:
        raise RuntimeError(t("이미지 한도 헤더가 없습니다."))
    seconds = int(headers["x-codex-primary-window-minutes"]) * 60
    return window(t("이미지") + " · " + window_label(seconds), float(headers["x-codex-primary-used-percent"]),
                  from_epoch(headers.get("x-codex-primary-reset-at")), seconds)


def codex_image_limit(headers):
    # 빈 프롬프트는 서버가 400(한도 소진 시 429)으로 거절해 이미지를 만들지 않으면서 이미지 한도 헤더만 돌려준다.
    request = urllib.request.Request(f"https://chatgpt.com/backend-api/codex/images/generations", data=b'{"prompt":""}', method="POST",
                                     headers={"User-Agent": "agent-usage", "Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            raise RuntimeError(t("이미지 한도 조회가 예상과 달리 성공했습니다: {v0}", v0=response.status))
    except urllib.error.HTTPError as error:
        if error.code not in (400, 429):
            raise RuntimeError(f"HTTP {error.code}: images/generations") from error
        return parse_image_headers(error.headers)


def parse_codex_usage(usage):
    rate = usage.get("rate_limit")
    if not isinstance(rate, dict):
        raise RuntimeError(t("Codex 사용량 정보가 없습니다."))
    windows = [window(window_label(source["limit_window_seconds"]), source.get("used_percent"), from_epoch(source.get("reset_at")), source["limit_window_seconds"])
               for source in (rate.get("primary_window"), rate.get("secondary_window")) if source]
    for extra in usage.get("additional_rate_limits") or []:
        for source in (extra.get("rate_limit") or {}).get("primary_window"), (extra.get("rate_limit") or {}).get("secondary_window"):
            if source:
                windows.append(window(f"{extra.get('limit_name')} · {window_label(source['limit_window_seconds'])}", source.get("used_percent"), from_epoch(source.get("reset_at")),
                                      source["limit_window_seconds"]))
    if not windows:
        raise RuntimeError(t("Codex 사용량 창이 없습니다."))
    return {"plan": usage.get("plan_type"), "windows": windows,
            "reset_count": (usage.get("rate_limit_reset_credits") or {}).get("available_count", 0)}


def fetch_codex(account):
    home = account["home"]
    headers = codex_headers(home)
    try:
        usage, _ = http_json(f"{WHAM}/usage", headers)
    except LoginExpired:
        if not codex_refresh(home):
            raise
        headers = codex_headers(home)
        usage, _ = http_json(f"{WHAM}/usage", headers)
    report = parse_codex_usage(usage)
    report["reset_credits"] = {"count": 0, "credits": []}
    if report.pop("reset_count"):
        report["reset_credits"] = parse_reset_credits(http_json(f"{WHAM}/rate-limit-reset-credits", headers)[0])
    try:
        report["image"] = codex_image_limit(headers)
    except RuntimeError as error:
        report["image_error"] = str(error)
    return report


def consume_reset_credit(account, credit_id):
    payload, _ = http_json(f"{WHAM}/rate-limit-reset-credits/consume", {**codex_headers(account["home"]), "Content-Type": "application/json"},
                           data=json.dumps({"redeem_request_id": str(uuid.uuid4()), "credit_id": credit_id}).encode(), method="POST")
    return payload.get("code")


# Claude

CLAUDE_PLANS = {"default_claude_max_20x": "Max 20x", "default_claude_max_5x": "Max 5x"}


def claude_paths(config_dir):
    if config_dir:
        return Path(config_dir) / ".credentials.json", Path(config_dir) / ".claude.json"
    return Path.home() / ".claude" / ".credentials.json", Path.home() / ".claude.json"


def antigravity_email(home):
    """시스템 계정만 키링에서 읽는다. 추가 계정은 HOME 아래 파일에 저장되는데 그 위치는 아직 확인하지 않았다."""
    if home:
        return None
    secret = subprocess.run(["secret-tool", "lookup", "service", "gemini", "username", "antigravity"], capture_output=True, text=True, timeout=5).stdout
    return json.loads(secret).get("id_token_email") if secret else None


def claude_email(config_dir):
    profile = claude_paths(config_dir)[1]
    return (json.loads(profile.read_text()).get("oauthAccount") or {}).get("emailAddress") if profile.exists() else None


def parse_claude_usage(usage):
    windows = [window(label, usage[key]["utilization"], from_iso(usage[key]["resets_at"]), seconds)
               for key, label, seconds in (("five_hour", "5h", FIVE_HOURS), ("seven_day", t("주간"), WEEK)) if usage.get(key)]
    for limit in usage.get("limits") or []:
        model = ((limit.get("scope") or {}).get("model") or {}).get("display_name")
        if limit.get("kind") == "weekly_scoped" and model:
            windows.append(window(f"{t('주간')} · {model}", limit.get("percent"), from_iso(limit.get("resets_at")), WEEK))
    if not windows:
        raise RuntimeError(t("Claude 사용량 창이 없습니다."))
    return windows


def claude_keychain_service(config_dir):
    # Claude Code 의 맥 키체인 이름 규칙이다. 설정 폴더를 따로 준 계정은 sha256(폴더) 앞 8자가 붙는다.
    return "Claude Code-credentials" + (f"-{hashlib.sha256(str(config_dir).encode()).hexdigest()[:8]}" if config_dir else "")


def remove_claude_keychain(config_dir):
    if sys.platform == "darwin":
        result = subprocess.run(["security", "delete-generic-password", "-a", os.environ.get("USER") or getpass.getuser(),
                                 "-s", claude_keychain_service(config_dir)], capture_output=True, timeout=10)
        if result.returncode not in (0, 44):
            raise RuntimeError(t("키체인 항목을 지우지 못했습니다: {v0}", v0=result.returncode))


def claude_oauth(config_dir):
    if sys.platform == "darwin":
        # Claude Code 는 맥에서 키체인을 먼저 읽고, 항목이 없을 때(종료 코드 44)만 파일을 쓴다.
        result = subprocess.run(["security", "find-generic-password", "-a", os.environ.get("USER") or getpass.getuser(), "-w", "-s", claude_keychain_service(config_dir)],
                                capture_output=True, text=True, timeout=10)
        if result.returncode == 0:
            return json.loads(result.stdout).get("claudeAiOauth") or {}
        if result.returncode != 44:
            raise RuntimeError(t("키체인을 읽지 못했습니다: {v0}", v0=result.returncode))
    credentials = claude_paths(config_dir)[0]
    if not credentials.exists():
        raise LoginExpired(t("로그인 필요"))
    return json.loads(credentials.read_text()).get("claudeAiOauth") or {}


def fetch_claude(account):
    oauth = claude_oauth(account.get("home"))
    if not oauth.get("accessToken") or oauth.get("expiresAt", 0) / 1000 < now().timestamp():
        raise LoginExpired(t("로그인 만료"))
    usage, _ = http_json("https://api.anthropic.com/api/oauth/usage", {"Authorization": f"Bearer {oauth['accessToken']}", "anthropic-beta": "oauth-2025-04-20"})
    plan = CLAUDE_PLANS.get(oauth.get("rateLimitTier")) or (oauth.get("subscriptionType") or "").title() or None
    return {"plan": plan, "windows": parse_claude_usage(usage)}


# Antigravity

def antigravity_env(home):
    env = {**os.environ, "AGY_CLI_DISABLE_AUTO_UPDATE": "true"}
    return {**env, "HOME": str(home), **NO_KEYRING} if home else env


def antigravity_window(group, bucket):
    lengths = {"5h": ("5h", FIVE_HOURS), "weekly": (t("주간"), WEEK)}
    if bucket["window"] not in lengths:
        raise RuntimeError(t("agy 사용량 응답을 해석하지 못했습니다: {v0}", v0=bucket["window"]))
    name, seconds = lengths[bucket["window"]]
    return window(f"{group['name'].replace(' Models', '').replace(' models', '')} · {name}",
                  (1 - bucket["remaining_fraction"]) * 100, from_iso(bucket.get("reset_time")), seconds)


def parse_antigravity(stdout):
    if "Authentication required" in stdout:
        raise LoginExpired(t("로그인 필요"))
    for line in stdout.splitlines():
        if line.startswith("{") and '"command"' in line:
            groups = json.loads(line)["command"]["data"]["groups"]
            return [antigravity_window(group, bucket) for group in groups for bucket in group["buckets"] if not bucket.get("disabled")]
    raise RuntimeError(t("agy 사용량 응답을 해석하지 못했습니다: {v0}", v0=stdout[:200]))


def fetch_antigravity(account):
    result = subprocess.run(["agy", "-p", "/usage", "--output-format", "json", "--print-timeout", "20s"], env=antigravity_env(account.get("home")),
                            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=40)
    return {"plan": None, "windows": parse_antigravity(result.stdout + result.stderr)}


FETCHERS = {"codex": fetch_codex, "claude": fetch_claude, "antigravity": fetch_antigravity}
LOGIN_ENV = {
    "codex": lambda home: {"CODEX_HOME": str(home)},
    "claude": lambda home: {"CLAUDE_CONFIG_DIR": str(home)},
    "antigravity": lambda home: {"HOME": str(home), **NO_KEYRING},
}
LOGIN_COMMANDS = {"codex": ["codex", "login"], "claude": ["claude", "auth", "login"], "antigravity": ["agy"]}


def fetch(account):
    try:
        return {**FETCHERS[account["provider"]](account), "status": "ok"}
    except LoginExpired as error:
        return {"status": "expired", "error": str(error), "windows": []}
    except RateLimited as error:
        return {"status": "limited", "error": str(error), "windows": []}
    except Exception as error:
        return {"status": "error", "error": str(error), "windows": []}


def with_backoff(previous, fetched, backoff, now):
    """429 를 받은 계정은 5분부터 두 배씩(최대 30분) 쉬고, 그동안 마지막 정상값을 보여 준다.
    backoff 는 (다시 조회할 시각, 대기 초) 또는 None 이다. (보여 줄 보고, 새 backoff) 를 돌려준다."""
    if fetched["status"] != "limited":
        return fetched, None
    seconds = min(BACKOFF_MAX, backoff[1] * 2) if backoff else BACKOFF_START
    shown = previous if previous and previous["status"] == "ok" else fetched
    return shown, (now + seconds, seconds)


def headline(report):
    """상단바·부채꼴·패널 줄에 보여 줄 한도. 평소엔 가장 짧은 한도다. 다 쓴 한도가 있으면 그보다 긴 한도 중 가장 짧은 것을,
    더 긴 한도가 없으면 다 쓴 그 한도를 보여 준다. 길이가 같은 모델별 한도는 가장 많이 쓴 것을 쓴다."""
    tiers = {}
    for window in report.get("windows") or []:
        if window["seconds"] not in tiers or window["used"] > tiers[window["seconds"]]["used"]:
            tiers[window["seconds"]] = window
    ordered = [tiers[seconds] for seconds in sorted(tiers)]
    if not ordered:
        return None
    exhausted = [index for index, window in enumerate(ordered) if window["used"] >= 100]
    return ordered[min(exhausted[-1] + 1, len(ordered) - 1)] if exhausted else ordered[0]


def fetch_cached(account, previous, backoff, now, interval, force):
    """429 대기 중이거나 갱신 주기가 안 지났으면 이전 보고를 돌려준다. (보여 줄 보고, 새 backoff) 를 돌려준다.
    force 는 사용자가 누른 새로고침이다. 갱신 주기를 무시하지만 429 대기는 지킨다."""
    if backoff and now < backoff[0]:
        return previous or {"status": "limited", "error": t("대기"), "windows": []}, backoff
    # 자동 갱신 타이머가 주기보다 조금 일찍 울려도 건너뛰지 않게 30초 여유를 둔다.
    if not force and previous and now - previous.get("fetched_at", 0) < interval - 30:
        return previous, backoff
    return with_backoff(previous, {**fetch(account), "fetched_at": now}, backoff, now)
