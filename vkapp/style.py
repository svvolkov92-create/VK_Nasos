"""Оформление: строгий интерфейс, один акцент — как в ИТП-Конструкторе. Светлая и тёмная темы."""
from types import SimpleNamespace
from typing import Any

from vkcore.paths import data_dir

UI = (data_dir() / "ui").as_posix()
LIGHT = dict(INK="#1b1a18", MUT="#68655f", LINE="#dedcd7", LINE2="#c4c0b8", BG="#f3f3f1", SF="#ffffff", HOV="#f8f8f6", GRID="#ecebe7", SEL="#fdf8f3", OFF="#aaa69e", DESK="#e4e2dd",
             ERR="#b02a20", ERR_BG="#fdecea", WRN="#8a5a00", WRN_BG="#fff5e0", WRN_LN="#ecd9a8", OK="#2d7a33", OK_BG="#eaf5eb", OK_LN="#c5e0c7")
DARK = dict(INK="#eceae6", MUT="#a5a19a", LINE="#3b3a37", LINE2="#5a5853", BG="#1d1c1b", SF="#272624", HOV="#302f2c", GRID="#33322f", SEL="#2b2521", OFF="#6f6c66", DESK="#141312",
            ERR="#ff8b80", ERR_BG="#43211e", WRN="#e9b949", WRN_BG="#3b301a", WRN_LN="#5c4a22", OK="#7fce86", OK_BG="#1f3322", OK_LN="#35563a")
# акцент: цвет, темнее, надписи и фон в светлой теме, надписи и фон в тёмной
ACCENTS = {"orange": ("Оранжевый", "#e8731a", "#d96710", "#b5520a", "#fdf0e6", "#ffa866", "#42301f"), "blue": ("Синий", "#2f6fc4", "#255da8", "#22569b", "#e9f1fb", "#8db9f0", "#1f2f45"),
           "green": ("Зелёный", "#2e8a57", "#257348", "#206640", "#e7f4ec", "#7fd0a0", "#1d3527"), "graphite": ("Графит", "#57534c", "#46433d", "#46433d", "#ecebe7", "#cfcac1", "#383632")}
C = SimpleNamespace()


def set_theme(dark: bool = False, accent: str = "orange") -> None:
    _, acc, dk, ink, bg, ink_d, bg_d = ACCENTS.get(accent, ACCENTS["orange"])
    C.__dict__.update(DARK if dark else LIGHT, ACC=acc, ACC_DK=dk, ACC_INK=ink_d if dark else ink, ACC_BG=bg_d if dark else bg, ACC_OFF="#5a4a3d" if dark else "#e3cdbb", dark=dark)


set_theme()


def qss() -> str:
    c = C
    return f"""
* {{ font-family: "Segoe UI", "Inter", "Noto Sans", sans-serif; font-size: 13px; color: {c.INK}; }}
QMainWindow, QDialog, QWidget#page, QScrollArea, QWidget#body {{ background: {c.BG}; }}
QScrollArea {{ border: 0; }}
QLabel {{ background: transparent; }}
QLabel#h1 {{ font-size: 20px; font-weight: 600; }}
QLabel#h2 {{ font-size: 14px; font-weight: 600; }}
QLabel#sub {{ color: {c.MUT}; }}
QLabel#tiny {{ color: {c.MUT}; font-size: 11px; }}
QFrame#card {{ background: {c.SF}; border: 1px solid {c.LINE}; border-radius: 6px; }}
QFrame#top {{ background: {c.SF}; border-bottom: 1px solid {c.LINE}; }}
QLabel#logo {{ background: {c.ACC}; color: white; font-weight: 700; border-radius: 5px; }}
QTreeWidget#nav {{ background: {c.SF}; border: 0; border-right: 1px solid {c.LINE}; border-radius: 0; outline: 0; padding: 6px 4px; }}
QTreeWidget#nav::item {{ padding: 6px 4px; border: 0; }}
QTreeWidget#nav::item:selected {{ background: {c.ACC_BG}; color: {c.ACC_INK}; }}
QTreeWidget#nav::item:hover:!selected {{ background: {c.BG}; }}
QTreeWidget#nav::branch, QTreeWidget#nav::branch:selected {{ background: {c.SF}; image: none; }}
QPushButton, QToolButton {{ background: {c.SF}; border: 1px solid {c.LINE}; border-radius: 5px; padding: 5px 12px; }}
QPushButton:hover, QToolButton:hover {{ background: {c.HOV}; border-color: {c.LINE2}; }}
QPushButton:disabled, QToolButton:disabled {{ color: {c.OFF}; background: {c.BG}; }}
QPushButton#pri {{ background: {c.ACC}; border-color: {c.ACC}; color: white; font-weight: 600; }}
QPushButton#pri:hover {{ background: {c.ACC_DK}; }}
QPushButton#pri:disabled {{ background: {c.ACC_OFF}; border-color: {c.ACC_OFF}; }}
QPushButton#chip {{ border-radius: 9px; padding: 1px 9px; font-size: 11px; color: {c.MUT}; background: {c.BG}; }}
QPushButton#chip[st="допущение"] {{ background: {c.WRN_BG}; color: {c.WRN}; border-color: {c.WRN_LN}; }}
QPushButton#chip[st="wrong"] {{ background: {c.ERR_BG}; color: {c.ERR}; border-color: {c.ERR}; }}
QPushButton#chip[st="задано"] {{ background: {c.OK_BG}; color: {c.OK}; border-color: {c.OK_LN}; }}
QToolButton::menu-indicator {{ image: none; }}
QLineEdit, QComboBox, QPlainTextEdit {{ background: {c.SF}; border: 1px solid {c.LINE}; border-radius: 4px; padding: 4px 7px; selection-background-color: {c.ACC}; }}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {{ border: 1px solid {c.ACC}; }}
QLineEdit[st="miss"], QComboBox[st="miss"] {{ border: 1px solid {c.ERR}; background: {c.ERR_BG}; }}
QLineEdit[st="bad"] {{ border: 2px solid {c.ERR}; }}
QLineEdit[st="допущение"], QComboBox[st="допущение"] {{ background: {c.WRN_BG}; }}
QLineEdit[st="man"] {{ background: {c.ACC_BG}; border-color: {c.ACC}; color: {c.ACC_INK}; font-weight: 600; }}
QComboBox::drop-down {{ border: 0; width: 22px; }}
QComboBox::down-arrow {{ image: url("{UI}/arrow.png"); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {c.SF}; border: 1px solid {c.LINE}; selection-background-color: {c.ACC_BG}; selection-color: {c.ACC_INK}; outline: 0; }}
QCheckBox {{ spacing: 7px; background: transparent; }}
QCheckBox::indicator, QTableWidget::indicator {{ width: 15px; height: 15px; border: 1px solid {c.LINE2}; border-radius: 3px; background: {c.SF}; }}
QCheckBox::indicator:hover {{ border-color: {c.ACC}; }}
QCheckBox::indicator:checked, QTableWidget::indicator:checked {{ background: {c.ACC}; border-color: {c.ACC}; image: url("{UI}/check.png"); }}
QListWidget::item {{ padding: 6px 8px; border: 0; }}
QTableWidget, QTextBrowser, QTreeWidget, QListWidget {{ background: {c.SF}; border: 1px solid {c.LINE}; border-radius: 5px; gridline-color: {c.GRID}; outline: 0; }}
QTableWidget::item {{ padding: 3px 6px; border: 0; }}
QTableWidget::item:selected, QListWidget::item:selected {{ background: {c.ACC_BG}; color: {c.INK}; }}
QHeaderView::section {{ background: {c.HOV}; color: {c.MUT}; border: 0; border-bottom: 1px solid {c.LINE}; border-right: 1px solid {c.GRID}; padding: 6px; font-weight: 600; }}
QMenu {{ background: {c.SF}; border: 1px solid {c.LINE}; padding: 4px; }}
QMenu::item {{ padding: 6px 22px 6px 12px; border-radius: 4px; }}
QMenu::item:selected {{ background: {c.ACC_BG}; color: {c.ACC_INK}; }}
QMenu::item:disabled {{ color: {c.OFF}; }}
QStatusBar {{ background: {c.SF}; border-top: 1px solid {c.LINE}; }}
QStatusBar::item {{ border: 0; }}
QSplitter::handle {{ background: {c.LINE}; }}
QTabBar::tab {{ padding: 6px 9px; border: 0; color: {c.MUT}; background: transparent; }}
QTabBar::tab:selected {{ color: {c.ACC_INK}; border-bottom: 2px solid {c.ACC}; font-weight: 600; }}
QToolTip {{ background: {c.INK}; color: white; border: 0; padding: 5px; }}
QScrollBar:vertical {{ background: transparent; width: 11px; }} QScrollBar:horizontal {{ background: transparent; height: 11px; }}
QScrollBar::handle {{ background: {c.LINE2}; border-radius: 4px; min-height: 28px; min-width: 28px; margin: 2px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }} QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QWidget#strip {{ background: {c.SF}; border-bottom: 1px solid {c.LINE}; }}
QSplitterHandle {{ background: {c.LINE}; }}
QWidget#foot {{ background: {c.SF}; border-top: 1px solid {c.LINE}; }}
QFrame#panel {{ background: {c.SEL}; border: 1px solid {c.LINE}; border-top: 0; border-bottom: 0; }}
QLabel#bad {{ color: {c.ERR}; }}
QFrame#float QScrollArea, QFrame#float QWidget#plain, QFrame#plain {{ background: {c.SF}; border: 0; }}
QFrame#float {{ background: {c.SF}; border: 1px solid {c.LINE2}; border-radius: 8px; }}
QFrame#need {{ background: {c.ERR_BG}; border: 0; border-bottom: 2px solid {c.ERR}; }}
QFrame#need QScrollArea, QWidget#needb {{ background: transparent; }}
QPushButton#needh {{ border: 0; background: transparent; color: {c.ERR}; font-weight: 600; padding: 2px 0; text-align: left; }}
QFrame#need QPushButton#link {{ color: {c.INK}; }}
QLabel#toast {{ background: {c.INK}; color: {c.SF}; border-radius: 6px; padding: 7px 12px; }}
QToolButton#ic {{ padding: 4px; min-width: 20px; min-height: 22px; }}
QToolButton#ic:checked, QPushButton#seg:checked {{ background: {c.ACC_BG}; border-color: {c.ACC}; color: {c.ACC_INK}; }}
QPushButton#seg {{ border-radius: 0; padding: 5px 10px; margin-left: -1px; }}
QPushButton#link {{ border: 0; background: transparent; color: {c.ACC_INK}; padding: 2px 0; text-align: left; }}
QPushButton#link:hover {{ text-decoration: underline; }}
QPushButton#row {{ border: 0; border-radius: 5px; background: transparent; text-align: left; padding: 7px 10px; }}
QPushButton#row:hover {{ background: {c.HOV}; }}
QLabel#pill {{ border-radius: 9px; padding: 2px 9px; font-size: 11px; background: {c.BG}; color: {c.MUT}; }}
QLabel#pill[st="ok"] {{ background: {c.OK_BG}; color: {c.OK}; }}
QLabel#pill[st="pre"], QLabel#pill[st="old"] {{ background: {c.WRN_BG}; color: {c.WRN}; }}
QLabel#pill[st="bad"] {{ background: {c.ERR_BG}; color: {c.ERR}; }}
QPushButton#num {{ font-size: 18px; font-weight: 600; border: 0; border-bottom: 1px dotted {c.ACC}; border-radius: 0; background: transparent; color: {c.ACC_INK}; padding: 0 0 1px 0; text-align: left; }}
QLabel#alt {{ color: {c.MUT}; font-size: 11px; padding-left: 2px; }}
QPushButton#more {{ border: 0; border-top: 1px solid {c.GRID}; border-radius: 0; background: transparent; color: {c.ACC_INK}; font-weight: 600; text-align: left; padding: 9px 0 5px 0; }}
QLabel#big {{ font-size: 18px; font-weight: 600; }}
"""


def dress(w: Any, n: int = 0) -> None:
    """Оформить часть окна. Каждая часть оформляется сама: страница, которую не видно, ждёт, пока её откроют."""
    w.setStyleSheet(qss())
    w.dressed = n


def apply(app: Any, theme: str = "light", accent: str = "orange") -> None:
    """Цвета приложения: «system» берёт настройку Windows. Сами виджеты оформляет dress()."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QPalette
    set_theme(theme == "dark" or (theme == "system" and app.styleHints().colorScheme() == Qt.ColorScheme.Dark), accent)
    pal = QPalette()
    R = QPalette.ColorRole
    for role, c in ((R.Window, C.BG), (R.Base, C.SF), (R.AlternateBase, C.HOV), (R.Text, C.INK), (R.WindowText, C.INK), (R.Button, C.SF), (R.ButtonText, C.INK), (R.Highlight, C.ACC), (R.HighlightedText, "#ffffff"), (R.PlaceholderText, C.OFF),
                    (R.Link, C.ACC_INK)):
        pal.setColor(role, QColor(c))
    app.setPalette(pal)
