"""Двигатели насосов и приводов: по открытым источникам, январь 2027. Поле est перечисляет то, чего изготовитель не дал и что взято как типовое."""
from __future__ import annotations

from typing import Any

from vkcore.equipdb import EquipDB
from vkcore.motor import amps, typical

FI = dict(f=50, ph=3)
# ток, А, при 400 В; cos φ; обороты — каталог DAB NKV 10-15-20-32-45, таблица электрических данных
NKV = {.75: (1.62, .82, 2880), 1.1: (2.36, .82, 2870), 1.5: (3.35, .79, 2880), 2.2: (4.75, .81, 2870), 3: (5.85, .86, 2880), 4: (8.05, .85, 2910), 5.5: (10.4, .87, 2910), 7.5: (14, .88, 2900), 11: (20.2, .88, 2930), 15: (27, .89, 2940),
       18.5: (33, .89, 2940), 22: (39.5, .87, 2960), 30: (52, .90, 2950), 37: (64, .90, 2960), 45: (78.5, .90, 2960)}
# ток при 400 В, cos φ, КПД, обороты, класс — карточки wilo.com, по одной модели на мощность
HELIX: dict[float, tuple[float, float | None, float, int, str]] = {
    .37: (.95, .91, 64.7, 2900, "IE2"), .55: (1.32, .85, 77.2, 2900, "IE2"), .75: (1.6, None, 80.7, 2900, ""), 1.1: (2.5, .80, 82.7, 2900, "IE3"), 1.5: (3, .85, 84.2, 2900, "IE3"), 2.2: (4.3, .87, 85.9, 2900, "IE3"), 3: (5.5, .90, 87.1, 2900, "IE3"),
    4: (7.4, .87, 88.1, 2900, "IE3"), 5.5: (10.5, .86, 89.2, 2900, "IE3"), 7.5: (13.7, .88, 90.1, 2905, "IE3"), 9: (16.7, .87, 90.6, 2926, "IE3"), 11: (21, .84, 91.2, 2917, "IE3"), 15: (26.7, .88, 91.9, 2900, "IE3"), 18.5: (32.8, .89, 92.4, 2900, "IE3")}
# ток при 380 В — паспорт CNP TD, табл. 3
TD2 = {.75: 1.7, 1.1: 2.4, 1.5: 3.2, 2.2: 4.6, 3: 6.0, 4: 7.8, 5.5: 10.6, 7.5: 14.4, 11: 20.6, 15: 28, 18.5: 34.2, 22: 40.5, 30: 55, 37: 67.4}
TD4 = {5.5: 11.6, 7.5: 15.5, 11: 22.2, 15: 30, 18.5: 36, 22: 42.4, 30: 57.4, 37: 70.5, 45: 85.4}
# ток при 380 В — каталог «Ридан» RC.HE.15.02, таблицы кодовых номеров RV
RV2 = {1.1: 2.43, 1.5: 3.22, 2.2: 4.58, 3: 6.02, 4: 7.84, 5.5: 10.65, 7.5: 14.37, 11: 20.59, 15: 27.86, 18.5: 34.18, 22: 40.51, 30: 54.89}
RV4 = {5.5: 11.2, 7.5: 15.01, 11: 21.51, 15: 28.77, 18.5: 35.3, 22: 41.79, 30: 56.62, 37: 69.61, 45: 84.4}
# ток на наибольшей скорости — тот же каталог, RW и RWS
RW = {"RWS 25-40S": .28, "RWS 25-60S": .45, "RWS 25-80S": 1.1, "RWS 25-120S": 1.2, "RW 25-160S": 3.4, "RW 25-200S": 4.9, "RW 32-120S": 2.5, "RWS 32-40S": .28, "RWS 32-60S": .45, "RWS 32-80S": 1.1, "RWS 40-120FT": 1.3, "RWS 40-160FT": 1.6,
      "RWS 50-120FT": 1.6, "RWS 50-160FT": 2.6, "RWS 50-200FT": 2.6, "RWS 65-120FT": 2.6, "RWS 80-120FT": 2.6}
# ток, А, и мощность из сети, кВт — каталоги DAB
DRAIN = {"FEKA VS 550 M-A": (4.2, .927), "FEKA VS 750 M-A": (5.13, 1.111), "FEKA VS 1000 M-A": (6.63, 1.469), "FEKA VS 1200 M-A": (8.63, 1.936), "NOVA 300 M-A": (1.6, .35), "NOVA 600 M-A": (3.4, .8), "DRENAG 1000 M": (6, 1.29), "DRENAG 1200 M": (7.5, 1.85)}
AMB = {40: .25, 50: .25, 65: .25, 80: .25, 100: .25, 125: .35, 150: .37, 200: .31}               # ridan.ru, карточки приводов АМБ 220 В
TYPE = "КПД и пусковой ток — типовые, cos φ — из тока и КПД"
TYPE2 = "ток, КПД, cos φ и пусковой ток — типовые для IE2"


def guess(rec: dict[str, Any], new: dict[str, Any], *keys: str) -> dict[str, Any]:
    """Дописать типовые значения и перечислить их в est. Ток — из мощности, КПД и cos φ."""
    t = typical({**rec, **new})
    new.update({k: round(t[k], 3 if k == "cos" else 1) for k in keys if k in t})
    if new.get("i") and "cos" in keys:                         # ток известен — cos φ выходит из него
        new["cos"] = round(amps(rec["n"] / new["eff"] * 100, new.get("u") or rec["u"], 3, 1.0) / new["i"], 2)
    if "i" in keys:
        n, eff, cos = rec["n"], new["eff"], new["cos"]
        new["i"] = round(amps(n / eff * 100, new.get("u") or rec["u"], 3, cos), 2)
    new["est"] = " ".join(k for k in keys if new.get(k)) or None
    return new


def pump(r: dict[str, Any]) -> dict[str, Any]:
    mk, s, n, m = r["maker"], r.get("series") or "", r["n"], r["model"]
    if mk == "Антарус":
        if s.endswith("c"):
            return guess(r, dict(FI, rpm=2900, starts=100 if n <= 4 else 50, msrc="Руководство MLVc; " + TYPE2), "cos", "eff", "ik", "i")
        return guess(r, dict(FI, rpm=2900, ip="IP55", ins="F", ie="IE2", starts=200 if n <= 4 else 100, msrc="Карта насосов Антарус, 2023, и руководство MLV; " + TYPE2), "cos", "eff", "ik", "i")
    if mk == "CNP":
        four = m.endswith("/4")
        return guess(r, dict(FI, i=(TD4 if four else TD2)[n], rpm=1450 if four else 2900, ip="IP55", ins="F", ie="IE3", starts=100 if n <= 4 else 20, msrc="Паспорт CNP TD, табл. 3; " + TYPE), "cos", "eff", "ik")
    if mk == "Ридан" and s == "RV":
        four = m.endswith("/4")
        return guess(r, dict(FI, i=(RV4 if four else RV2)[n], rpm=1450 if four else 2900, ip="IP55", ins="F", ie="IE3", msrc="Каталог «Ридан» RC.HE.15.02; " + TYPE), "cos", "eff", "ik")
    if mk == "Ридан":
        one = not m.endswith("FT")
        return dict(f=50, ph=1 if one else 3, u=220 if one else 380, i=RW[m], p1=n, ip="IP44", ins="H", msrc="Каталог «Ридан» RC.HE.15.02: мокрый ротор, наибольшая скорость")
    if mk == "Wilo":
        i, cos, eff, rpm, ie = HELIX[n]
        new = dict(FI, u=400, i=i, cos=cos, eff=eff, rpm=rpm, ip="IP55", ins="F", ie=ie or None, msrc="wilo.com, карточка Helix V той же мощности; пусковой ток — типовой")
        return guess(r, new, *(() if cos else ("cos",)), "ik")
    if mk == "DAB":
        i, cos, rpm = NKV[n]
        big = s in ("NKV 65", "NKV 95")
        new = dict(FI, u=400, i=i, cos=cos, rpm=rpm, ip="IP55", ins="F", ie=None if big else "IE2", eff=round(n * 1000 / (3 ** .5 * 400 * i * cos) * 100, 1))
        guess(r, new, "ik")
        new["est"] = ("i cos rpm " if big else "") + "eff ik"
        new["msrc"] = "Каталог DAB NKV" + (" 10–45: двигатель той же мощности; " if big else "; ") + "КПД — из тока и cos φ, пусковой ток — типовой"
        return new
    raise KeyError(f"{mk} {m}")


def drain(r: dict[str, Any]) -> dict[str, Any]:
    if r["maker"] == "DAB":
        i, p1 = DRAIN[r["model"]]
        return dict(f=50, ph=1, i=i, p1=p1, ip="IP68", ins="F", msrc="Каталоги DAB FEKA VS, NOVA, DRENAG, 1×230 В")
    return guess(r, dict(FI, ins="F", msrc="Каталог Wellmix WQ: 3×380 В, 50 Гц; " + TYPE2), "cos", "eff", "ik", "i")


def evalve(r: dict[str, Any]) -> dict[str, Any]:
    if r["maker"] == "Ридан":
        return dict(f=50, ph=1, i=AMB[int(r["dn"])], ip="IP68", msrc="ridan.ru, карточки приводов АМБ 220 В")
    return dict(f=50, ph=1, ip="IP66", msrc="designcenter.danfoss.com, 082G7352; тока изготовитель не даёт")


def fill(db: EquipDB) -> None:
    for kind, fn in (("pump", pump), ("drain", drain), ("evalve", evalve)):
        for r in db.items(kind):
            db.put(kind, {**r, **fn(r)}, False)
