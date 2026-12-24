"""Метрики чертёжного шрифта GOST type B: ширина надписей и замена знаков, которых в нём нет."""
from __future__ import annotations

import json
import os
import shutil
import sys
from functools import lru_cache
from pathlib import Path

from .paths import data_dir, user_dir

NAMES = {"gost_type_b.ttf", "gost type b.ttf"}
FONT_DIRS: list[Path] = []             # папка «fonts» общей базы, задаётся программой

# в шрифте 1997 года на местах этих знаков пусто или чужие буквы (проверено растром)
REPLACE = {"²": "2", "³": "3", "¹": "1", "×": "x", "–": "-", "—": "-", "−": "-", "°": "гр.", "≤": "не более ", "≥": "не менее ", "Δ": "d", "…": "...", "∅": "D",
           "₀": "0", "ζ": "z", "·": "*", "\u00a0": " ", "Ø": "D"}


@lru_cache(maxsize=20_000)
def clean(text: str) -> str:
    return "".join(REPLACE.get(c, c) for c in str(text).replace(" °C", " гр.C"))


@lru_cache(maxsize=1)
def _metrics() -> tuple[dict[int, float], float, float]:
    """Ширины знаков и доля прописной буквы в кегле — из data/font_metrics.json: раскладка не зависит от наличия шрифта."""
    m = json.loads((data_dir() / "font_metrics.json").read_text(encoding="utf-8"))
    adv = {int(k): v for k, v in m["adv"].items()}
    return adv, sum(adv.values()) / len(adv), m["cap"]


def cap() -> float:
    return _metrics()[2]


def gost_file() -> Path | None:
    """Файл GOST type B: папка базы, папка программы, шрифты пользователя, шрифты Windows. Шрифт АСКОН не распространяем."""
    win = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/Windows/Fonts" if os.environ.get("LOCALAPPDATA") else None
    dirs = [*FONT_DIRS, data_dir() / "fonts", user_dir() / "fonts", win, Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"]
    for d in dirs:
        if d and d.is_dir():
            for f in d.iterdir():
                if f.name.lower() in NAMES:
                    return f
    return None


def fallback_file() -> Path | None:
    for f in (Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/arial.ttf", Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"), Path("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf"),
              Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf")):
        if f.exists():
            return f
    return None


def install(src: Path) -> Path:
    """Ставит указанный файл шрифта для программы и для текущего пользователя Windows (его увидят AutoCAD и nanoCAD)."""
    from fontTools.ttLib import TTFont
    if TTFont(str(src), lazy=True)["name"].getDebugName(1) != "GOST type B":
        raise ValueError(f"{src.name}: это не шрифт GOST type B")
    dst = user_dir() / "fonts"
    dst.mkdir(exist_ok=True)
    out = dst / "GOST_type_B.ttf"
    shutil.copyfile(src, out)
    if sys.platform == "win32":
        import ctypes
        import winreg
        w = Path(os.environ["LOCALAPPDATA"]) / "Microsoft/Windows/Fonts"
        w.mkdir(parents=True, exist_ok=True)
        if not (w / out.name).exists():
            shutil.copyfile(src, w / out.name)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows NT\CurrentVersion\Fonts") as k:
            winreg.SetValueEx(k, "GOST type B (TrueType)", 0, winreg.REG_SZ, str(w / out.name))
        ctypes.windll.gdi32.AddFontResourceW(str(w / out.name))
    return out


@lru_cache(maxsize=20_000)
def _unit(text: str) -> float:
    """Ширина надписи при высоте 1. Почти все надписи листа от правки к правке те же, поэтому держится в памяти."""
    adv, avg, _ = _metrics()
    return sum(adv.get(ord(c), avg) for c in clean(text))


def width(text: str, h: float) -> float:
    return _unit(text) * h


def wrap(text: str, h: float, w: float) -> list[str]:
    return list(_wrap(str(text), h, w))


@lru_cache(maxsize=20_000)
def _wrap(text: str, h: float, w: float) -> tuple[str, ...]:
    lines = [""]
    for word in text.split():
        cand = (lines[-1] + " " + word).strip()
        if lines[-1] and width(cand, h) > w:
            lines.append(word)
        else:
            lines[-1] = cand
    return tuple(lines)
