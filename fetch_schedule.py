"""Шаг 1: получить график отключений ДТЭК КРЕМ (Киевская область) для одной группы.

Источник: открытый JSON-фид сообщества (обновляется каждые несколько минут
с сайта dtek-krem.com.ua): github.com/Baskerville42/outage-data-ua
Запасной фид с тем же форматом: github.com/s-deer/outage-data

Формат: fact.data[<unix-время начала суток по Киеву>]["GPV5.2"][<час 1..24>]
  "yes"    - свет есть весь час
  "no"     - отключение весь час
  "first"  - отключение первые 30 минут часа
  "second" - отключение вторые 30 минут часа
  "maybe"/"mfirst"/"msecond" - возможное отключение (весь час / половины)
Час "1" это 00:00-01:00, "24" это 23:00-24:00.
"""
import json
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

GROUP = "5.2"
KYIV = ZoneInfo("Europe/Kyiv")
FEEDS = [
    "https://raw.githubusercontent.com/Baskerville42/outage-data-ua/main/data/kyiv-region.json",
    "https://raw.githubusercontent.com/s-deer/outage-data/main/data/kyiv-region.json",
]

# Для каждого состояния часа: (отключено ли в 1-й половине, во 2-й половине)
OFF = {"no": (True, True), "first": (True, False), "second": (False, True)}
MAYBE = {"maybe": (True, True), "mfirst": (True, False), "msecond": (False, True)}


def load_feed() -> dict:
    last_err = None
    for url in FEEDS:
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return json.load(r)
        except Exception as e:  # пробуем следующий фид
            last_err = e
    raise RuntimeError(f"Не удалось загрузить ни один фид: {last_err}")


def half_hours(hours: dict, table: dict) -> list[bool]:
    """48 получасовых слотов: True, если в слоте отключение по таблице."""
    slots = []
    for h in range(1, 25):
        slots.extend(table.get(hours.get(str(h), "yes"), (False, False)))
    return slots


def to_intervals(slots: list[bool]) -> list[tuple[str, str]]:
    def fmt(i):
        return f"{i // 2:02d}:{'30' if i % 2 else '00'}"
    out, start = [], None
    for i, off in enumerate(slots + [False]):
        if off and start is None:
            start = i
        elif not off and start is not None:
            out.append((fmt(start), fmt(i)))
            start = None
    return out


def get_group_schedule(data: dict, group: str = GROUP) -> dict:
    """{'2026-12-16': {'off': [('03:30','09:30'), ...], 'maybe': [...]}, ...}"""
    result = {}
    for ts, groups in sorted(data.get("fact", {}).get("data", {}).items()):
        hours = groups.get(f"GPV{group}")
        if hours is None:
            continue
        day = datetime.fromtimestamp(int(ts), KYIV).date().isoformat()
        result[day] = {
            "off": to_intervals(half_hours(hours, OFF)),
            "maybe": to_intervals(half_hours(hours, MAYBE)),
        }
    return result


def main():
    data = load_feed()
    print(f"Группа {GROUP}, данные обновлены: {data.get('lastUpdated')}")
    att = (data.get("attention") or {}).get("text")
    if att:
        print(f"Объявление: {att}")
    for day, s in get_group_schedule(data).items():
        off = ", ".join(f"{a}-{b}" for a, b in s["off"]) or "отключений нет"
        print(f"{day}: без света {off}")
        if s["maybe"]:
            print("   возможно: " + ", ".join(f"{a}-{b}" for a, b in s["maybe"]))


if __name__ == "__main__":
    main()
