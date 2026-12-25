"""Ответы на замечания журнала: что можно сделать одной кнопкой. Ответ меняет поле или записывает решение инженера."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from . import gaps
from .result import Check, Result

AS_IS = "Принято как есть"


@dataclass
class Answer:
    text: str
    kind: str                      # set — записать в поле; note — записать решение; go — открыть страницу; home — вернуть сдвинутое на место
    key: str = ""
    value: Any = None


def note(text: str, comment: str = "") -> Answer:
    return Answer(text, "note", value=comment or text)


def put(text: str, key: str, value: Any) -> Answer:
    return Answer(text, "set", key, value)


def go(text: str, page: str) -> Answer:
    return Answer(text, "go", page)


ASK = {"fire:confirm": "Число струй и расход верны?", "diaphragm": "Чем снизить давление у пожарных кранов?", "reserve": "Запас по напору оставить таким?", "pump:pn0": "Какое исполнение насосов по давлению?", "db:unverified": "Марки сверены с каталогом?",
       "norms:unverified": "Нормы программы сверены с изданием?", "ps:reservoir": "Обойтись без резервуара?", "inlet:flats": "Оставить один ввод?", "fire:inlets": "Оставить один ввод?", "fire:lines": "Оставить один трубопровод к пожарным насосам?", "fire:heads": "Поставить патрубки для пожарных машин?",
       "fire:absent": "Пожарный водопровод действительно не нужен?", "res:volume": "Кто считает объём резервуара?", "approx": "Кривую насоса проверили у изготовителя?", "npsh0": "Кавитационный запас проверили у изготовителя?", "zone": "Оставить этот насос?"}


def question(c: Check) -> str:
    return ASK.get(c.code) or (ASK.get(c.code.split(":")[-1], "") if re.match(r"(zone\d+|fire\d*|jockey\d*|circ):", c.code) else "")


def answers(c: Check, r: Result) -> list[Answer]:
    """Первый ответ — самый вероятный. «Принять как есть» есть всегда: предупреждение не должно держать работу."""
    d, code, tail = r.data, c.code, c.code.split(":")[-1]
    if code == "fire:confirm":
        return [put("Подтверждаю", "fire.confirmed", True), go("Изменить", "fire#fire.jets")]
    if tail == "diaphragm":
        return [note("Диафрагмы", "У пожарных кранов предусмотреть диафрагмы"), put("Регуляторы давления", "fire.cut", "prv")]
    if tail == "reserve":
        key = c.fix
        cur = gaps.resolve(d, key)
        zero = cur is not None and not cur[1][cur[2]]
        return ([put("Добавить 2 м", key, 2.0)] if zero else [put("Уменьшить до 2 м", key, 2.0)]) + [note("Оставить без запаса" if zero else "Оставить такой", "Запас по напору оставлен по решению инженера")]
    if code == "pump:pn0":
        return [note("Уточнит поставщик", "Исполнение по давлению указать в опросном листе, подтверждает поставщик"), go("Выбрать другой насос", "select")]
    if code in ("db:unverified", "norms:unverified"):
        return [note("Сверил", "Сверено инженером"), note("Выпустить с пометкой", "Не сверено, выпущено с пометкой"), go("Открыть список", "db" if code[0] == "d" else "norms")]
    if tail in ("approx", "npsh0", "curve"):
        return [note("Проверил", "Проверено по данным изготовителя"), note("Проверит поставщик", "Рабочую точку и кавитационный запас подтверждает поставщик"), go("Другой насос", "select")]
    if tail == "zone" and code != "zone":
        return [note("Оставить", "Насос оставлен по решению инженера"), go("Другой насос", "select"), go("Число насосов", "ps#ps.n_work")]
    if code == "ps:reservoir":
        return [put("Поставить резервуар", "ps.reservoir", "auto"), note("Есть согласование", "Прямой отбор согласован с водоканалом")]
    if code in ("inlet:flats", "fire:inlets"):
        return [put("Поставить два ввода", "inlet.count", 2), note("Оставить один", "Один ввод — по решению инженера")]
    if code == "fire:lines":
        return [put("Поставить два", "fire.lines", "auto"), note("Оставить один", "Один трубопровод — по решению инженера")]
    if code == "fire:heads":
        return [put("Поставить", "fire.heads", True), note("Не нужны", "Патрубки не предусмотрены по решению инженера")]
    if code == "fire:absent":
        return [put("Включить В2", "fire.on", True), note("Не нужен", "Внутренний противопожарный водопровод не требуется по решению инженера")]
    if code == "res:volume":
        return [note("Раздел НВ", "Объём резервуара рассчитывает раздел НВ"), note("Отдельный расчёт", "Объём резервуара — отдельным расчётом")]
    if code == "layout:overlap":
        return [Answer("Вернуть на место", "home"), note("Оставить", "Расположение подписей проверено")]
    if code == "spec:old":
        return [go("Выбрать заново", "select"), note(AS_IS)]
    m = re.fullmatch(r"zone(\d+):hfree", code)
    if m:
        return [put("Взять 20 м", f"zone{m[1]}.h_free", 20.0), note("По паспортам приборов", "Свободный напор принят по паспортам приборов")]
    return [note(AS_IS), *([go("Открыть", f"{c.page}#{c.fix}" if c.fix else c.page)] if c.page else [])]


def act(p: Any, c: Check, a: Answer) -> bool:
    """Выполнить ответ. False — менять нечего, надо открыть страницу."""
    if a.kind == "set":
        gaps.put(p, a.key, a.value)
    elif a.kind == "note":
        p.comments[c.code] = a.value
    elif a.kind == "home":
        p.shifts.clear()
    else:
        return False
    return True
