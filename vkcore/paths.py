"""Папки программы: встроенные данные и рабочая база (своя или общая сетевая)."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

SHARED = ("norms.json", "rules.json", "equipment.sqlite", "note.txt")


def data_dir() -> Path:
    base = getattr(sys, "_MEIPASS", None)
    return (Path(base) if base else Path(__file__).resolve().parents[1]) / "data"


def examples_dir() -> Path:
    d = data_dir() / "examples"
    return d if d.exists() else data_dir().parent / "examples"


def user_dir() -> Path:
    root = os.environ.get("VK_HOME") or os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~/.config"), "VK-Konstruktor")
    p = Path(root)
    p.mkdir(parents=True, exist_ok=True)
    return p


def seed(folder: Path) -> list[str]:
    """Наполняет папку базы недостающими файлами; существующие не трогает."""
    folder.mkdir(parents=True, exist_ok=True)
    done = []
    for name in SHARED:
        if not (folder / name).exists():
            shutil.copyfile(data_dir() / name, folder / name)
            done.append(name)
    (folder / "fonts").mkdir(exist_ok=True)
    (folder / "templates").mkdir(exist_ok=True)
    for t in (data_dir() / "templates").glob("*.docx"):
        if not (folder / "templates" / t.name).exists():
            shutil.copyfile(t, folder / "templates" / t.name)
            done.append(t.name)
    return done
