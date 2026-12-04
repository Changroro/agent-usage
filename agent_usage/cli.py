"""macOS 앱(Swift)이 실행하는 JSON 입구. GTK 없이 사용량 조회, 계정 선택, 리셋권 사용, 로그인을 한다.

python -m agent_usage.cli usage [--force]       사용량을 한 줄 JSON 으로 출력
python -m agent_usage.cli remove-account PROVIDER ID  설정에서 계정 삭제
python -m agent_usage.cli select PROVIDER ID     부채꼴·패널에 보여 줄 계정 선택
python -m agent_usage.cli consume ID CREDIT      Codex 리셋권 1회 사용 (실제로 사용량을 쓴다)
python -m agent_usage.cli setting NAME JSON         설정 한 개 저장 (accounts.json 의 settings, 리눅스와 같은 키)
python -m agent_usage.cli character set ID|orb     오브 자리에 그릴 캐릭터 선택
python -m agent_usage.cli character import ZIP     캐릭터 zip 을 가져와 선택
python -m agent_usage.cli character remove ID      가져온 캐릭터 삭제
python -m agent_usage.cli login PROVIDER [--account ID] [--label NAME]
    {"url": ...} 와 {"done": bool, "message": ...} 를 줄마다 출력한다. stdin 한 줄은 로그인 코드로 넘긴다.
"""
import argparse
import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import datetime

from . import accounts, cache, characters, i18n, providers

PREVIEW_SIZE = 120
THUMB_SIZE = 52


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
    found = next((account for account in accounts.list_accounts(state, include_duplicates=True)
                  if account["id"] == account_id and (provider is None or account["provider"] == provider)), None)
    if found is None:
        raise ValueError(f"unknown account: {provider or ''} {account_id}")
    return found


def usage(force):
    state = load()
    settings = accounts.settings(state)
    interval = settings["refresh_minutes"] * 60
    reports, backoff, sent = cache.load()
    found = accounts.list_accounts(state, include_duplicates=True)
    unique = [account for account in found if "duplicate_of" not in account]
    keys = [(account["provider"], account["id"]) for account in unique]
    now = time.time()

    def polite(pair):
        key, account = pair
        report, backoff[key] = providers.fetch_cached(account, reports.get(key), backoff.get(key), now, interval, force)
        return report

    with ThreadPoolExecutor(max_workers=6) as pool:
        fresh = dict(zip(keys, pool.map(polite, zip(keys, unique))))
    cache.save(fresh, backoff, sent)
    rows = []
    for account in found:
        report = fresh[account["provider"], account.get("duplicate_of", account["id"])]
        registered = account.get("registered") or report["status"] == "ok"
        if not registered:
            try:
                registered = accounts.has_credentials(account)
            except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError):
                registered = False
        headline = providers.headline(report) if report["status"] == "ok" else None
        rows.append({**account, "registered": bool(registered), "report": {**report, "headline": headline}})
    active = [row for row in rows if row["registered"] and "duplicate_of" not in row]
    emit({"accounts": rows, "selected": state["selected"], "language": i18n.LANGUAGE,
          "settings": settings, **character_payload(state, settings, active, fresh)})


def visible_accounts(state, settings, found):
    """부채꼴에 보이는 계정. 리눅스 fan_items 와 같다: 켠 에이전트마다 고른 계정 하나, 모든 계정 표시면 전부."""
    shown = []
    for provider in accounts.PROVIDERS:
        mine = [account for account in found if account["provider"] == provider]
        if provider not in settings["agents"] or not mine:
            continue
        chosen = next((item for item in mine if item["id"] == state["selected"].get(provider)), mine[0])
        shown += mine if settings["all_accounts"] else [chosen]
    return shown


def character_payload(state, settings, found, reports):
    """설치된 캐릭터 목록(카드용 작은 페이지 포함)과, 고른 캐릭터의 상태별 페이지(창 크기·미리보기 크기)."""
    good, broken = characters.installed()
    current = settings["character"] if settings["character"] in good else characters.ORB
    payload = {"characters": {"current": current, "dir": str(characters.CHARACTERS_DIR), "broken": broken,
                              "installed": [{"id": name, "name": item["name"], "kind": item["kind"], "folder": str(item["folder"]),
                                             "thumb": characters.page(item, "normal", THUMB_SIZE)} for name, item in good.items()]}}
    if current == characters.ORB:
        return payload
    items = []
    for account in visible_accounts(state, settings, found):
        report = reports.get((account["provider"], account["id"]))
        if report:
            top = providers.headline(report) if report["status"] == "ok" else None
            items.append((report["status"], top["used"] if top else None))
    threshold = settings["alert_threshold"]
    character = good[current]
    payload["character"] = {"id": current, "folder": str(character["folder"]),
                            "mood": characters.mood(items, False, threshold), "loading_mood": characters.mood(items, True, threshold),
                            "pages": {name: characters.page(character, name, settings["size"]) for name in characters.MOODS},
                            "previews": {name: characters.page(character, name, PREVIEW_SIZE) for name in characters.MOODS}}
    return payload


def set_setting(name, text):
    """맥 설정 창이 보낸 값 한 개. 이름과 형식이 기본값과 맞아야 저장한다."""
    if name not in accounts.DEFAULT_SETTINGS:
        raise ValueError(f"unknown setting: {name}")
    value, default = json.loads(text), accounts.DEFAULT_SETTINGS[name]
    if type(value) is not type(default) or (isinstance(value, list) and not set(value) <= set(accounts.PROVIDERS)):
        raise ValueError(f"bad value for {name}: {text}")
    state = load()
    state.setdefault("settings", {})[name] = value
    accounts.save_state(state)
    emit({"ok": True})


def remove_character(name):
    characters.remove(name)
    state = load()
    if accounts.settings(state)["character"] == name:
        state["settings"]["character"] = characters.ORB
        accounts.save_state(state)
    emit({"ok": True})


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
    if account_id == "system":
        account = next(item for item in accounts.system_accounts() if item["provider"] == provider)
        session = accounts.relogin(account)
    elif account_id:
        session = accounts.relogin(find(state, account_id, provider))
    else:
        session = accounts.add_account(provider, label)

    def forward_codes():
        with os.fdopen(os.dup(sys.stdin.fileno())) as input_stream:
            for line in input_stream:
                if line.strip() and session.process.poll() is None:
                    session.send_code(line.strip())
        if session.process.poll() is None:
            session.cancel()

    threading.Thread(target=forward_codes, daemon=True).start()
    session.read(lambda: emit({"url": session.url}))
    with accounts.state_lock():
        done, message = session.result(load())
    emit({"done": done, "message": message})


def main(argv=None):
    parser = argparse.ArgumentParser(prog="agent_usage.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("usage").add_argument("--force", action="store_true")
    command = commands.add_parser("remove-account")
    command.add_argument("provider", choices=accounts.PROVIDERS)
    command.add_argument("account")
    command = commands.add_parser("select")
    command.add_argument("provider", choices=accounts.PROVIDERS)
    command.add_argument("account")
    command = commands.add_parser("consume")
    command.add_argument("account")
    command.add_argument("credit")
    command = commands.add_parser("setting")
    command.add_argument("name")
    command.add_argument("value")
    command = commands.add_parser("character")
    command.add_argument("action", choices=("set", "import", "remove"))
    command.add_argument("value")
    command = commands.add_parser("login")
    command.add_argument("provider", choices=accounts.PROVIDERS)
    command.add_argument("--account")
    command.add_argument("--label", default="")
    args = parser.parse_args(argv)
    try:
        with accounts.state_lock() if args.command in ("select", "setting", "character", "remove-account") else nullcontext():
            if args.command == "usage":
                usage(args.force)
            elif args.command == "remove-account":
                accounts.remove_account(load(), args.account, args.provider)
                emit({"ok": True})
            elif args.command == "select":
                select(args.provider, args.account)
            elif args.command == "character":
                {"set": set_character, "import": import_character, "remove": remove_character}[args.action](args.value)
            elif args.command == "setting":
                set_setting(args.name, args.value)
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
