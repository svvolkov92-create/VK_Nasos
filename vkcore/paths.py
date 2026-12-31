"""Папки программы: встроенные данные и рабочая база (своя или общая сетевая)."""
from __future__ import annotations

import hashlib
import logging
import os
import shutil
import sqlite3
import sys
from pathlib import Path

SHARED = ("norms.json", "rules.json", "equipment.sqlite", "note.txt")
OLD_NOTES = {"6bbfe18803f3e6cc385eed8cca90536d8f111f7279a5586d64ecd2237b54a5eb",          # текст ПЗ прежних поставок: 0.1–0.2
             "ab4c9d394aa2ba81e560ade4e632868f07c93fbe972d9dbd6e4602eb36e0d0eb",          # 0.3–0.4
             "c561cd5a8618ef8cbd880f7132a7389585aed11205fb0eba03a18390d58303cb",          # 0.5
             "59913add8e9fd073ee4aa532db0b4ea9e8289c0a3cc5d4093c0bf58c962ef12a",          # 0.6–0.12
             "6e59b26937c19b01a533cba910073c8e91a21d7852f0f8a8572b14cb5b763e69"}          # 0.13–0.14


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
    """Наполняет папку базы недостающими файлами; существующие не трогает, в базу оборудования дописывает новые записи поставки."""
    folder.mkdir(parents=True, exist_ok=True)
    done = []
    for name in SHARED:
        if not (folder / name).exists():
            shutil.copyfile(data_dir() / name, folder / name)
            done.append(name)
    note = folder / "note.txt"
    if hashlib.sha256(note.read_bytes().replace(b"\r\n", b"\n")).hexdigest() in OLD_NOTES:     # пользователь текст не менял — берём новый
        try:
            shutil.copyfile(data_dir() / "note.txt", note)
            done.append("note.txt обновлён")
        except OSError:                                    # общая папка только для чтения
            logging.getLogger("vk").warning("текст ПЗ не обновлён", exc_info=True)
    from .equipdb import EquipDB
    db = EquipDB(folder / "equipment.sqlite")
    try:
        n = db.update_from(data_dir() / "equipment.sqlite")
        if n:
            done.append(f"оборудование: новых и дополненных записей {n}")
    except sqlite3.OperationalError:                       # общая база только для чтения или занята: работаем с тем, что есть
        logging.getLogger("vk").warning("каталог не обновлён", exc_info=True)
    finally:
        db.close()
    (folder / "fonts").mkdir(exist_ok=True)
    (folder / "templates").mkdir(exist_ok=True)
    for t in (data_dir() / "templates").glob("*.docx"):
        if not (folder / "templates" / t.name).exists():
            shutil.copyfile(t, folder / "templates" / t.name)
            done.append(t.name)
    return done
