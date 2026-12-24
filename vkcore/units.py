"""Единицы. Внутри — СИ: расход м³/с, напор м вод. ст., давление Па, длина м, мощность Вт."""
from __future__ import annotations

G = 9.80665
RHO = 1000.0
LS = 1e-3                      # л/с → м³/с
M3H = 1 / 3600.0               # м³/ч → м³/с
M_PER_MPA = 1e6 / (RHO * G)    # 101,97 м вод. ст. в 1 МПа

# единица на экране → множитель к СИ
UNITS: dict[str, dict[str, float]] = {
    "head": {"м": 1.0, "МПа": M_PER_MPA, "бар": M_PER_MPA / 10},
    "flow_s": {"л/с": LS, "м³/ч": M3H},
    "flow_h": {"м³/ч": M3H, "л/с": LS},
    "flow_d": {"м³/сут": 1 / 86400.0},
    "len": {"м": 1.0},
    "mm": {"мм": 1e-3},
    "power": {"кВт": 1e3},
    "volume_l": {"л": 1e-3},
    "volume": {"м³": 1.0},
    "area": {"м²": 1.0},
    "temp": {"°C": 1.0},
    "percent": {"%": 1e-2},
    "time_h": {"ч": 3600.0},
    "num": {"": 1.0},
}


def fmt(x: float | None, nd: int = 2, strip: bool = False) -> str:
    """Число для вывода: запятая, фиксированное число знаков. Округление — только здесь."""
    if x is None:
        return "—"
    s = f"{x:.{nd}f}"
    if float(s) == 0:
        s = s.lstrip("-")
    if strip and "." in s:
        s = s.rstrip("0").rstrip(".")
    return s.replace(".", ",")


def sig(x: float, n: int = 3) -> str:
    """Число с n значащими цифрами — для подстановок в формулы."""
    if x == 0:
        return "0"
    from math import floor, log10
    nd = max(0, n - 1 - floor(log10(abs(x))))
    return fmt(x, min(nd, 8), strip=True)


def elev(z: float | None) -> str:
    """Отметка: +0,000 / −2,500."""
    if z is None:
        return "—"
    s = f"{abs(z):.3f}".replace(".", ",")
    return s if abs(z) < 5e-4 else ("+" if z > 0 else "−") + s


def parse(text: str) -> float:
    """Число из строки пользователя: запятая или точка, пробелы, минусы разного вида."""
    t = text.strip().replace(" ", "").replace("\u00a0", "").replace("−", "-").replace("–", "-").replace(",", ".")
    return float(t)
