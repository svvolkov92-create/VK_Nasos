"""Оформление: строгий светлый интерфейс, один акцент — как в ИТП-Конструкторе."""
from vkcore.paths import data_dir

UI = (data_dir() / "ui").as_posix()
INK, MUT, LINE, BG, SF, ACC, ACC_INK, ACC_BG = "#1b1a18", "#68655f", "#dedcd7", "#f3f3f1", "#ffffff", "#e8731a", "#b5520a", "#fdf0e6"
ERR, ERR_BG, WRN, WRN_BG, OK, OK_BG, INF = "#b02a20", "#fdecea", "#8a5a00", "#fff5e0", "#2d7a33", "#eaf5eb", "#2f5fa8"
QSS = f"""
* {{ font-family: "Segoe UI", "Inter", "Noto Sans", sans-serif; font-size: 13px; color: {INK}; }}
QMainWindow, QDialog, QWidget#page, QScrollArea, QWidget#body {{ background: {BG}; }}
QScrollArea {{ border: 0; }}
QLabel {{ background: transparent; }}
QLabel#h1 {{ font-size: 20px; font-weight: 600; }}
QLabel#h2 {{ font-size: 14px; font-weight: 600; }}
QLabel#sub {{ color: {MUT}; }}
QFrame#card {{ background: {SF}; border: 1px solid {LINE}; border-radius: 6px; }}
QFrame#top {{ background: {SF}; border-bottom: 1px solid {LINE}; }}
QLabel#logo {{ background: {ACC}; color: white; font-weight: 700; border-radius: 5px; }}
QListWidget#nav {{ background: {SF}; border: 0; border-right: 1px solid {LINE}; outline: 0; padding: 6px; }}
QListWidget#nav::item {{ padding: 7px 10px; border-radius: 5px; }}
QListWidget#nav::item:selected {{ background: {ACC_BG}; color: {ACC_INK}; }}
QListWidget#nav::item:hover:!selected {{ background: {BG}; }}
QListWidget#nav::item:disabled {{ color: {MUT}; background: transparent; padding: 12px 10px 4px; }}
QPushButton, QToolButton {{ background: {SF}; border: 1px solid {LINE}; border-radius: 5px; padding: 5px 12px; }}
QPushButton:hover, QToolButton:hover {{ background: #f8f8f6; border-color: #c9c6bf; }}
QPushButton:disabled, QToolButton:disabled {{ color: #aaa69e; background: {BG}; }}
QPushButton#pri {{ background: {ACC}; border-color: {ACC}; color: white; font-weight: 600; }}
QPushButton#pri:hover {{ background: #d96710; }}
QPushButton#pri:disabled {{ background: #f0c4a2; border-color: #f0c4a2; }}
QPushButton#chip {{ border-radius: 9px; padding: 1px 9px; font-size: 11px; color: {MUT}; background: {BG}; }}
QPushButton#chip[st="допущение"] {{ background: {WRN_BG}; color: {WRN}; border-color: #ecd9a8; }}
QPushButton#chip[st="задано"] {{ background: {OK_BG}; color: {OK}; border-color: #c5e0c7; }}
QToolButton::menu-indicator {{ image: none; }}
QLineEdit, QComboBox, QPlainTextEdit {{ background: {SF}; border: 1px solid {LINE}; border-radius: 4px; padding: 4px 7px; selection-background-color: {ACC}; }}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {{ border: 1px solid {ACC}; }}
QLineEdit[st="miss"], QComboBox[st="miss"] {{ border: 1px solid {ERR}; background: {ERR_BG}; }}
QLineEdit[st="bad"] {{ border: 2px solid {ERR}; }}
QLineEdit[st="допущение"], QComboBox[st="допущение"] {{ background: {WRN_BG}; }}
QLineEdit[st="man"] {{ background: {ACC_BG}; border-color: {ACC}; color: {ACC_INK}; font-weight: 600; }}
QComboBox::drop-down {{ border: 0; width: 22px; }}
QComboBox::down-arrow {{ image: url("{UI}/arrow.png"); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {SF}; border: 1px solid {LINE}; selection-background-color: {ACC_BG}; selection-color: {ACC_INK}; outline: 0; }}
QCheckBox {{ spacing: 7px; background: transparent; }}
QCheckBox::indicator, QTableWidget::indicator {{ width: 15px; height: 15px; border: 1px solid #b9b5ad; border-radius: 3px; background: {SF}; }}
QCheckBox::indicator:hover {{ border-color: {ACC}; }}
QCheckBox::indicator:checked, QTableWidget::indicator:checked {{ background: {ACC}; border-color: {ACC}; image: url("{UI}/check.png"); }}
QListWidget::item {{ padding: 6px 8px; border: 0; }}
QTableWidget, QTextBrowser, QTreeWidget, QListWidget {{ background: {SF}; border: 1px solid {LINE}; border-radius: 5px; gridline-color: #ecebe7; outline: 0; }}
QTableWidget::item {{ padding: 3px 6px; border: 0; }}
QTableWidget::item:selected, QListWidget::item:selected {{ background: {ACC_BG}; color: {INK}; }}
QHeaderView::section {{ background: #f8f8f6; color: {MUT}; border: 0; border-bottom: 1px solid {LINE}; border-right: 1px solid #ecebe7; padding: 6px; font-weight: 600; }}
QMenu {{ background: {SF}; border: 1px solid {LINE}; padding: 4px; }}
QMenu::item {{ padding: 6px 22px 6px 12px; border-radius: 4px; }}
QMenu::item:selected {{ background: {ACC_BG}; color: {ACC_INK}; }}
QMenu::item:disabled {{ color: #aaa69e; }}
QStatusBar {{ background: {SF}; border-top: 1px solid {LINE}; }}
QStatusBar::item {{ border: 0; }}
QSplitter::handle {{ background: {LINE}; }}
QTabBar::tab {{ padding: 6px 12px; border: 0; color: {MUT}; background: transparent; }}
QTabBar::tab:selected {{ color: {ACC_INK}; border-bottom: 2px solid {ACC}; font-weight: 600; }}
QToolTip {{ background: {INK}; color: white; border: 0; padding: 5px; }}
QScrollBar:vertical {{ background: transparent; width: 11px; }} QScrollBar:horizontal {{ background: transparent; height: 11px; }}
QScrollBar::handle {{ background: #cfccc5; border-radius: 4px; min-height: 28px; min-width: 28px; margin: 2px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }} QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
"""
