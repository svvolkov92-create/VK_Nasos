"""Темы: текст читается в каждой, прежние настройки не теряются."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from vkapp import style
from vkapp.style import THEMES, contrast

PAIRS = [("INK", "SF"), ("INK", "BG"), ("MUT", "SF"), ("MUT", "BG"), ("INK", "HOV"), ("INK", "ACC_BG"), ("ACC_INK", "SF"), ("ACC_INK", "ACC_BG"), ("ACT", "ACC"), ("ACT", "ACC_DK"), ("NAV_INK", "NAV"), ("NAV_MUT", "NAV"), ("NAV_SELI", "NAV_SEL"),
         ("ERR", "SF"), ("ERR", "ERR_BG"), ("INK", "ERR_BG"), ("WRN", "SF"), ("WRN", "WRN_BG"), ("INK", "WRN_BG"), ("OK", "SF"), ("OK", "OK_BG"), ("INK", "OK_BG"), ("PINK", "PAPER")]


@pytest.mark.parametrize("key", [k for k in THEMES if k not in style.OLD])
def test_text_is_readable(key):
    c = THEMES[key].c
    assert not {f"{a} на {b}": round(contrast(c[a], c[b]), 2) for a, b in PAIRS if contrast(c[a], c[b]) < 4.5}
    assert not {k: v for k, v in c["PIPES"].items() if contrast(v, c["PAPER"]) < 2.4}          # трубы — линии, а не текст
    assert not {k for k in ("NAV_OK", "NAV_WRN", "NAV_ERR") if contrast(c[k], c["NAV"]) < 3}


def test_old_settings_are_kept():
    for was, now in (("light", "tandem"), ("dark", "night"), (None, "tandem")):
        cfg = {"theme": was} if was else {}
        assert style.chosen(cfg) == now and cfg["theme_v"] == 2
    cfg = {"theme": "system"}
    assert style.chosen(cfg, True) == "night" and style.chosen(cfg, False) == "tandem"
    cfg["theme"] = "light"                                     # выбрали прежнюю уже в новой версии — она и остаётся
    assert style.chosen(cfg) == "light"
    assert style.chosen({"theme": "нет такой", "theme_v": 2}) == "tandem"


def test_fonts_are_shipped():
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from PySide6.QtGui import QFontDatabase
    style.fonts()
    have = set(QFontDatabase.families())
    assert app and {t.font for t in THEMES.values()} | {t.head for t in THEMES.values()} <= have | {"Segoe UI"}
