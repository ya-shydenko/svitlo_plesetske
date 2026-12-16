"""Шаг 2: проверка графика и уведомления в Telegram.

Запускается по расписанию (GitHub Actions каждые ~5 минут). За один запуск:
  1. скачивает график группы, сравнивает с прошлым (state.json);
  2. если что-то изменилось, присылает сообщение;
  3. отвечает на команду /now, если она пришла с прошлого запуска.

Переменные окружения:
  TELEGRAM_BOT_TOKEN  - токен от @BotFather (обязательно)
  TELEGRAM_CHAT_ID    - ваш chat id (необязательно: если не задан, бот
                        возьмёт его из первого сообщения, которое вы ему написали)
"""
import json
import os
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

from fetch_schedule import GROUP, KYIV, get_group_schedule, load_feed

STATE_FILE = Path(__file__).with_name("state.json")
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
DAYS_RU = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]


# ---------- Telegram ----------
def tg(method: str, **params):
    url = f"https://api.telegram.org/bot{TOKEN}/{method}"
    body = urllib.parse.urlencode(params).encode()
    with urllib.request.urlopen(url, data=body, timeout=30) as r:
        res = json.load(r)
    if not res.get("ok"):
        raise RuntimeError(f"Telegram {method}: {res}")
    return res["result"]


def send(chat_id, text: str):
    tg("sendMessage", chat_id=chat_id, text=text, parse_mode="HTML")


# ---------- форматирование ----------
def day_title(day: str) -> str:
    d = datetime.fromisoformat(day).date()
    today = datetime.now(KYIV).date()
    rel = {0: "сегодня", 1: "завтра"}.get((d - today).days)
    label = f"{d:%d.%m} ({DAYS_RU[d.weekday()]})"
    return f"{rel.capitalize()}, {label}" if rel else label


def fmt_intervals(iv) -> str:
    return ", ".join(f"{a}–{b}" for a, b in iv) if iv else "нет"


def total_off(iv) -> str:
    mins = 0
    for a, b in iv:
        ah, am = map(int, a.split(":"))
        bh, bm = map(int, b.split(":"))
        mins += (bh * 60 + bm) - (ah * 60 + am)
    return f"{mins // 60} ч {mins % 60:02d} мин" if mins % 60 else f"{mins // 60} ч"


def fmt_day(day: str, s: dict) -> str:
    if not s["off"]:
        lines = [f"<b>{day_title(day)}</b>: отключений нет ✅"]
    else:
        lines = [f"<b>{day_title(day)}</b>: без света {fmt_intervals(s['off'])} "
                 f"(всего {total_off(s['off'])})"]
    if s.get("maybe"):
        lines.append(f"   возможно: {fmt_intervals(s['maybe'])}")
    return "\n".join(lines)


def fmt_all(schedule: dict) -> str:
    today = datetime.now(KYIV).date().isoformat()
    days = [d for d in sorted(schedule) if d >= today]
    if not days:
        return "Графика пока нет."
    return "\n\n".join(fmt_day(d, schedule[d]) for d in days)


# ---------- сравнение ----------
def norm(s):
    """Привести к виду, который можно сравнивать с тем, что лежит в state.json."""
    return {"off": [list(x) for x in s.get("off", [])],
            "maybe": [list(x) for x in s.get("maybe", [])]}


def diff_messages(old: dict, new: dict) -> list[str]:
    today = datetime.now(KYIV).date().isoformat()
    msgs = []
    for day in sorted(new):
        if day < today:
            continue
        n, o = norm(new[day]), old.get(day)
        if o is None:
            msgs.append(f"🆕 Появился график\n{fmt_day(day, new[day])}")
        elif norm(o) != n:
            if o["off"] and not n["off"]:
                head = "✅ Отключения отменены"
            else:
                head = "⚠️ График изменился"
            msgs.append(f"{head}\n{fmt_day(day, new[day])}\n"
                        f"   было: {fmt_intervals(o['off'])}")
    return msgs


# ---------- основной запуск ----------
def load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    return {}


def save_state(state: dict):
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=1, sort_keys=True),
                          encoding="utf-8")


def main():
    if not TOKEN:
        raise SystemExit("Не задан TELEGRAM_BOT_TOKEN")
    state = load_state()

    # Входящие сообщения: узнать chat id и ответить на /now
    updates = tg("getUpdates", offset=state.get("update_offset", 0), timeout=0)
    chat_id = os.environ.get("TELEGRAM_CHAT_ID") or state.get("chat_id")
    wants_now = False
    for u in updates:
        state["update_offset"] = u["update_id"] + 1
        msg = u.get("message") or {}
        if msg.get("chat", {}).get("type") != "private":
            continue
        if not chat_id:
            chat_id = msg["chat"]["id"]
        if str(msg["chat"]["id"]) != str(chat_id):
            continue  # бот только для владельца
        text = (msg.get("text") or "").strip()
        if text.startswith(("/now", "/start")):
            wants_now = True
    if not chat_id:
        save_state(state)
        raise SystemExit("Напишите боту любое сообщение в Telegram, чтобы он узнал ваш чат")
    state["chat_id"] = chat_id

    data = load_feed()
    schedule = {d: norm(s) for d, s in get_group_schedule(data).items()}
    old = state.get("schedule")

    if old is None:
        send(chat_id, f"🔌 Бот запущен. Слежу за группой {GROUP}.\n\n{fmt_all(schedule)}")
    else:
        for m in diff_messages(old, schedule):
            send(chat_id, m)
        if wants_now:
            send(chat_id, f"Группа {GROUP}\n\n{fmt_all(schedule)}")

    # Объявление ДТЭК (например, «экстренные отключения»)
    att = ((data.get("attention") or {}).get("text") or "").strip()
    if old is not None and att and att != state.get("attention"):
        send(chat_id, f"📢 Объявление ДТЭК:\n{att}")
    state["attention"] = att

    today = datetime.now(KYIV).date().isoformat()
    state["schedule"] = {d: s for d, s in schedule.items() if d >= today}
    save_state(state)


if __name__ == "__main__":
    main()
