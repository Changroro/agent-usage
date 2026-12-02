"""macOS 앱(Swift)이 실행하는 JSON 입구. GTK 없이 사용량 조회, 계정 선택, 리셋권 사용, 로그인을 한다.

python -m agent_usage.cli usage [--force]       사용량을 한 줄 JSON 으로 출력
python -m agent_usage.cli select PROVIDER ID     부채꼴·패널에 보여 줄 계정 선택
python -m agent_usage.cli consume ID CREDIT      Codex 리셋권 1회 사용 (실제로 사용량을 쓴다)
python -m agent_usage.cli character set ID|orb     오브 자리에 그릴 캐릭터 선택
python -m agent_usage.cli character import ZIP     캐릭터 zip 을 가져와 선택
python -m agent_usage.cli login PROVIDER [--account ID] [--label NAME]
    {"url": ...} 와 {"done": bool, "message": ...} 를 줄마다 출력한다. stdin 한 줄은 로그인 코드로 넘긴다.
"""
import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from . import accounts, cache, characters, i18n, providers

DEFAULT_REFRESH_MINUTES = 5
DEFAULT_ALERT_THRESHOLD = 90
CHARACTER_SIZE = 72


def encode(value):
    if isinstance(value, datetime):
        # Swift 의 ISO8601 해석기는 마이크로초를 못 읽는다.
        return value.isoformat(timespec="seconds")
    raise TypeError(f"cannot encode {type(value).__name__}")


def emit(payload):
    print(json.dumps(payload, default=encode, ensure_ascii=False), flush=True)


def load():
    state = accounts.load_state()
    i18n.set_language(state.get("settings", {}).get("language", "system"))
    return state


def find(state, account_id, provider=None):
    found = next((account for account in accounts.list_accounts(state)
                  if account["id"] == account_id and (provider is None or account["provider"] == provider)), None)
    if found is None:
        raise ValueError(f"unknown account: {provider or ''} {account_id}")
    return found


def usage(force):
    state = load()
    settings = state.get("settings", {})
    interval = settings.get("refresh_minutes", DEFAULT_REFRESH_MINUTES) * 60
    reports, backoff, sent = cache.load()
    found = accounts.list_accounts(state)
    keys = [(account["provider"], account["id"]) for account in found]
    now = time.time()

    def polite(pair):
        key, account = pair
        report, backoff[key] = providers.fetch_cached(account, reports.get(key), backoff.get(key), now, interval, force)
        return report

    with ThreadPoolExecutor(max_workers=6) as pool:
        fresh = dict(zip(keys, pool.map(polite, zip(keys, found))))
    cache.save(fresh, backoff, sent)
    rows = []
    for key, account in zip(keys, found):
        report = fresh[key]
        rows.append({**account, "report": {**report, "headline": providers.headline(report) if report["status"] == "ok" else None}})
    emit({"accounts": rows, "selected": state["selected"], "language": i18n.LANGUAGE,
          "refresh_minutes": settings.get("refresh_minutes", DEFAULT_REFRESH_MINUTES), **character_payload(state, found, fresh)})


def character_payload(state, found, reports):
    """설치된 캐릭터 목록과, 고른 캐릭터의 상태별 페이지. 맥 부채꼴처럼 에이전트마다 고른 계정 하나로 상태를 정한다."""
    good, broken = characters.installed()
    current = state.get("settings", {}).get("character", characters.ORB)
    payload = {"characters": {"current": current if current in good else characters.ORB,
                              "installed": [{"id": name, "name": item["name"]} for name, item in good.items()], "broken": broken}}
    if current not in good:
        return payload
    items = []
    for provider in accounts.PROVIDERS:
        mine = [account for account in found if account["provider"] == provider]
        account = next((item for item in mine if item["id"] == state["selected"].get(provider)), mine[0] if mine else None)
        report = account and reports.get((provider, account["id"]))
        if report:
            top = providers.headline(report) if report["status"] == "ok" else None
            items.append((report["status"], top["used"] if top else None))
    threshold = state.get("settings", {}).get("alert_threshold", DEFAULT_ALERT_THRESHOLD)
    character = good[current]
    payload["character"] = {"id": current, "folder": str(character["folder"]),
                            "mood": characters.mood(items, False, threshold), "loading_mood": characters.mood(items, True, threshold),
                            "pages": {name: characters.page(character, name, CHARACTER_SIZE) for name in characters.MOODS}}
    return payload


def set_character(name):
    state = load()
    if name != characters.ORB and name not in characters.installed()[0]:
        raise ValueError(f"unknown character: {name}")
    state.setdefault("settings", {})["character"] = name
    accounts.save_state(state)
    emit({"ok": True})


def import_character(path):
    name = characters.import_zip(path)
    set_character(name)


def select(provider, account_id):
    state = load()
    state["selected"][provider] = find(state, account_id, provider)["id"]
    accounts.save_state(state)
    emit({"ok": True})


def consume(account_id, credit_id):
    state = load()
    emit({"code": providers.consume_reset_credit(find(state, account_id, "codex"), credit_id)})


def login(provider, account_id, label):
    state = load()
    session = accounts.relogin(find(state, account_id, provider)) if account_id else accounts.add_account(state, provider, label)

    def forward_codes():
        for line in sys.stdin:
            if line.strip():
                session.send_code(line.strip())

    threading.Thread(target=forward_codes, daemon=True).start()
    session.read(lambda: emit({"url": session.url}))
    done, message = session.result()
    emit({"done": done, "message": message})


def main(argv=None):
    parser = argparse.ArgumentParser(prog="agent_usage.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("usage").add_argument("--force", action="store_true")
    command = commands.add_parser("select")
    command.add_argument("provider", choices=accounts.PROVIDERS)
    command.add_argument("account")
    command = commands.add_parser("consume")
    command.add_argument("account")
    command.add_argument("credit")
    command = commands.add_parser("character")
    command.add_argument("action", choices=("set", "import"))
    command.add_argument("value")
    command = commands.add_parser("login")
    command.add_argument("provider", choices=accounts.PROVIDERS)
    command.add_argument("--account")
    command.add_argument("--label", default="")
    args = parser.parse_args(argv)
    try:
        if args.command == "usage":
            usage(args.force)
        elif args.command == "select":
            select(args.provider, args.account)
        elif args.command == "character":
            (set_character if args.action == "set" else import_character)(args.value)
        elif args.command == "consume":
            consume(args.account, args.credit)
        else:
            login(args.provider, args.account, args.label)
    except Exception as error:
        emit({"error": str(error)})
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
