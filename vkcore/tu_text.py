"""Технические условия текстом: находит в письме водоканала номер, дату, напоры, расходы и отметку. Решает инженер — здесь только находки."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .units import LS, M3H, M_PER_MPA, RHO, G

MONTHS = ("январ", "феврал", "март", "апрел", "ма", "июн", "июл", "август", "сентябр", "октябр", "ноябр", "декабр")
KGF = 98066.5 / (RHO * G)                                  # 1 кгс/см² = 10 м вод. ст.
HEADS = [(r"МПа", M_PER_MPA), (r"кПа", M_PER_MPA / 1000), (r"кгс?\s?/\s?см\s?[²2]", KGF), (r"бар(?:а|ов)?", M_PER_MPA / 10), (r"атм(?:осфер\w*)?|ати", KGF),
         (r"м(?:етр\w*)?\.?\s?(?:вод(?:\.|ян\w+)|в\.)\s?ст(?:\.|олба)?|м(?:етр\w*)?", 1.0)]
CUB = r"(?:м\s?[³3]|куб\.?\s?м(?:етр\w*)?\.?)\s?(?:/|в\s)\s?"
FLOWS = [("d", CUB + r"сут\w*", 1 / 86400.0), ("h", CUB + r"ч(?:ас)?\w*", M3H), ("s", r"л\s?/\s?с(?:ек)?", LS)]
NUM = r"[-+]?\d+(?:[.,]\d+)?"
OTHER = re.compile(r"постановлен|приказ|заяв|договор|обращен|письм|\bвх|распоряж|\bисх|закон|правил", re.I)       # чужие номера и даты


@dataclass
class Found:
    key: str
    value: Any
    quote: str                     # кусок письма, где это сказано
    sure: bool = True
    note: str = ""


def clean(text: str) -> str:
    t = text.replace("\u00a0", " ").replace("\u202f", " ").replace("\u00ad", "").replace("−", "-").replace("–", "-").replace("—", "-")
    t = re.sub(r"-\n(?=[а-яё])", "", t)                    # перенос слова
    t = re.sub(r"(?<![.;:\n])\n(?=[а-яё\d(]|[МкП]+а\b)", " ", t)          # строка письма оборвана по ширине
    return re.sub(r"[ \t]+", " ", t)


def num(t: str) -> float:
    return float(t.replace(",", "."))


def cut(text: str, a: int, b: int) -> str:
    """Предложение вокруг находки."""
    i = max(text.rfind(c, 0, a) for c in ("\n", ". ", "; ")) + 1
    j = min((k for k in (text.find(c, b) for c in ("\n", ". ", ";")) if k >= 0), default=len(text))
    q = text[i:j].strip(" .;")
    return q if len(q) < 170 else "…" + text[max(a - 100, i):min(b + 40, j)].strip() + "…"


def name(t: str) -> list[Found]:
    """Номер и дата: сначала там, где рядом сказано про условия."""
    word = rf"(\d{{1,2}})\.(\d{{1,2}})\.(\d{{4}})|(\d{{1,2}}) ({'|'.join(MONTHS)})\w* (\d{{4}})"
    out, best = [], None
    for m in re.finditer(r"(?:№|N[oо]?\.?)\s?([\w./-]*\w)", t):
        near = t[max(0, m.start() - 70):m.start()].split("\n")[-1]
        rank = 2 if re.search(r"услови|\bТУ\b", near, re.I) else 0 if OTHER.search(near) else 1
        if rank and (best is None or rank > best[0]):
            best = rank, m
    at = 0
    if best:
        m = best[1]
        out.append(Found("tu.number", m[1], cut(t, m.start(), m.end()), best[0] == 2, "" if best[0] == 2 else "проверьте, что это номер условий"))
        at = m.end()
    dates = [m for m in re.finditer(word, t) if not OTHER.search(t[max(0, m.start() - 40):m.start()].split("\n")[-1]) and not re.search(r"\bдо\s*$|действ|срок", t[max(0, m.start() - 30):m.start()], re.I)]
    d = next((m for m in dates if at <= m.start() < at + 25), None) or (dates[0] if dates else None)
    if d:
        day, mon, year = (d[1], int(d[2]), d[3]) if d[1] else (d[4], MONTHS.index(d[5].lower()) + 1, d[6])
        if 1 <= mon <= 12 and 1 <= int(day) <= 31:
            out.append(Found("tu.date", f"{int(day):02d}.{mon:02d}.{year}", cut(t, d.start(), d.end()), bool(at) and at <= d.start() < at + 25))
    return out


def heads(t: str) -> list[Found]:
    """Напоры. Что за напор — по словам перед числом в том же предложении."""
    units = "|".join(f"(?P<u{i}>{u})" for i, (u, _) in enumerate(HEADS))
    got: dict[str, Found] = {}
    prev, going = 0, False                                  # going — прошлое число было напором
    for m in re.finditer(rf"(?<![\d.,№])(?P<a>\d+(?:[.,]\d+)?)(?:\s?(?:-|\.\.\.|…|до)\s?(?P<b>\d+(?:[.,]\d+)?))?\s?(?:{units})(?![\w³²/])", t):
        k = next(HEADS[i][1] for i in range(len(HEADS)) if m[f"u{i}"])
        i = begin(t, m.start())
        words, prev = t[max(prev, i):m.start()].lower(), m.end()
        near = re.search(r"напор|давлен", t[i:m.start()], re.I) or going and re.search(r"пожар|макс|наиб", words)
        going = bool(near) and not re.search(r"глубин|длин|диаметр|расстоян|отметк|ширин", words)
        if not going:
            continue
        tail = t[m.end():m.end() + 40].lower()               # «35 м при пожаре», но не «40 м, при пожаре 35 м»
        key = "tu.h_gar_fire" if "пожар" in words or re.match(r"[ (]*(?:при|на|в случае) пожар\w*(?!\w|[ :-]*\d)", tail) else "tu.h_max" if re.search(r"макс|наибольш|не более|не выше|статич", words) else "tu.h_gar"
        a, b = num(m["a"]) * k, num(m["b"]) * k if m["b"] else None
        q = cut(t, m.start(), m.end())
        if b is not None and b > a and key == "tu.h_gar":
            got.setdefault("tu.h_max", Found("tu.h_max", round(b, 2), q, True, "верхнее число из пределов"))
        v = round(b if b is not None and key == "tu.h_max" else a, 2)
        if key in got:
            if abs(got[key].value - v) > 0.5 and not got[key].note:
                got[key].sure, got[key].note = False, "в письме есть и другое число, проверьте"
            continue
        got[key] = Found(key, v, q)
    return list(got.values())


def begin(t: str, i: int) -> int:
    """Начало предложения."""
    return max(*(t.rfind(c, 0, i) for c in ("\n", ". ", ";")), 0)


def flows(t: str) -> list[Found]:
    got: dict[str, Found] = {}
    for kind, unit, k in FLOWS[:2]:
        key = {"d": "tu.q_day", "h": "tu.q_hr"}[kind]
        for m in re.finditer(rf"(?<![\d.,])(\d+(?:[.,]\d+)?)\s?(?:{unit})", t, re.I):
            i = begin(t, m.start())
            words = t[i:m.start()].lower()
            last = max((words.rfind(w), w) for w in ("водоотвед", "канализ", "сток", "пожар", "полив", "водоснаб", "водопотреб", "лимит", "нагруз", "расход"))
            if last[0] >= 0 and last[1] in ("водоотвед", "канализ", "сток", "пожар", "полив"):
                continue
            v = num(m[1]) * k
            if key not in got:
                got[key] = Found(key, v, cut(t, m.start(), m.end()))
            elif abs(got[key].value - v) > 1e-9 and got[key].sure:
                got[key].sure, got[key].note = False, "в письме несколько расходов, взят первый"
    return list(got.values())


def level(t: str, zero: float | None = None) -> list[Found]:
    m = re.search(rf"отметк\w+[^\d\n+-]{{0,90}}({NUM})", t, re.I)
    if not m or not re.search(r"[.,]", m[1]):
        return []
    v = num(m[1])
    rel = m[1][0] in "+-" or abs(v) < 5
    if not rel and zero is not None:
        return [Found("tu.z_ref", round(v - zero, 3), cut(t, m.start(), m.end()), True, "пересчитано от нуля здания")]
    return [Found("tu.z_ref", v, cut(t, m.start(), m.end()), rel, "" if rel else "похоже на абсолютную отметку: нужна от 0,000 здания")]


def ban(t: str) -> list[Found]:
    m = re.search(r"(?:не допуска\w+|запреща\w+|без)[^.\n;]{0,60}(?:непосредственн\w+|прям\w+)[^.\n;]{0,60}(?:насос\w*|отбор\w*|присоединен\w*|подключен\w*)", t, re.I) \
        or re.search(r"(?:непосредственн\w+|прям\w+)[^.\n;]{0,60}(?:насос\w*|отбор\w*|присоединен\w*|подключен\w*)[^.\n;]{0,60}(?:не допуска\w+|запрещ\w+)", t, re.I)
    return [Found("tu.direct_ban", True, cut(t, m.start(), m.end()))] if m else []


def read(text: str, zero: float | None = None) -> list[Found]:
    """Всё, что нашлось, в порядке полей страницы. zero — абсолютная отметка нуля здания, если она известна."""
    t = clean(text)
    return [*name(t), *heads(t), *level(t, zero), *flows(t), *ban(t)]


def source(found: list[Found]) -> str:
    d = {f.key: f.value for f in found}
    return "ТУ" + (f" № {d['tu.number']}" if d.get("tu.number") else "") + (f" от {d['tu.date']}" if d.get("tu.date") else "")


__all__ = ["Found", "read", "source"]
