"""Оформление: темы программы. Лист схемы в большинстве тем белый, как на печати; документы, DXF и печать от темы не зависят."""
from types import SimpleNamespace
from typing import Any

from vkcore.paths import data_dir

UI = (data_dir() / "ui").as_posix()
WHITE = {"V0": "#2323c8", "V1": "#0f7fe0", "V1_2": "#123a8c", "V1_3": "#17a2d6", "V1_4": "#0c8a8a", "V2": "#d911c9", "V2_2": "#a00f5a", "V2_3": "#b23ad9", "V2_4": "#7a2bb8", "T3": "#d0211c", "T4": "#15803d", "DRENAZH": "#7a756c"}
BLACK = {"V0": "#8f9bff", "V1": "#4fb4ff", "V1_2": "#6d93f5", "V1_3": "#58dcf5", "V1_4": "#4fd0c0", "V2": "#ff6cf0", "V2_2": "#ff7fb0", "V2_3": "#d79bff", "V2_4": "#b99bff", "T3": "#ff8078", "T4": "#5fd08a", "DRENAZH": "#a8a297"}
_L = dict(ERR="#b02a20", ERR_BG="#fdecea", WRN="#8a5a00", WRN_BG="#fff3d9", OK="#2d7a33", OK_BG="#e6f4e7")
_D = dict(ERR="#ff9a90", ERR_BG="#4a2320", WRN="#f0c25a", WRN_BG="#3f331a", OK="#8ad892", OK_BG="#1f3a24")
# акцент прежних тем: цвет, темнее, надписи и фон в светлой теме, надписи и фон в тёмной
ACCENTS = {"orange": ("Оранжевый", "#e8731a", "#d96710", "#b5520a", "#fdf0e6", "#ffa866", "#42301f"), "blue": ("Синий", "#2f6fc4", "#255da8", "#22569b", "#e9f1fb", "#8db9f0", "#1f2f45"),
           "green": ("Зелёный", "#2e8a57", "#257348", "#206640", "#e7f4ec", "#7fd0a0", "#1d3527"), "graphite": ("Графит", "#57534c", "#46433d", "#46433d", "#ecebe7", "#cfcac1", "#383632")}


def _t(name: str, note: str, who: str, dark: bool = False, font: str = "Segoe UI", head: str = "", r: int = 5, fs: int = 13, bw: int = 1, **c: Any) -> SimpleNamespace:
    """Недостающие цвета темы выводятся из заданных: темы описаны одинаково и коротко."""
    base = {**(_D if dark else _L), **c}
    base.setdefault("PAPER", "#ffffff")
    base.setdefault("PIPES", WHITE)
    base.setdefault("PINK", "#1b1a18")
    base.setdefault("ACT", "#ffffff")
    base.setdefault("SEL", mix(base["SF"], base["ACC_BG"], 0.45))
    base.setdefault("OFF", mix(base["MUT"], base["BG"], 0.45))
    base.setdefault("ACC_DK", mix(base["ACC"], "#ffffff" if dark else "#000000", 0.12))
    base.setdefault("ACC_OFF", mix(base["ACC"], base["BG"], 0.62))
    base.setdefault("WRN_LN", mix(base["WRN"], base["WRN_BG"], 0.6))
    base.setdefault("OK_LN", mix(base["OK"], base["OK_BG"], 0.6))
    for k, v in (("NAV", base["SF"]), ("NAV_INK", base["INK"]), ("NAV_MUT", base["INK"]), ("NAV_SEL", base["ACC_BG"]), ("NAV_SELI", base["ACC_INK"])):
        base.setdefault(k, v)
    deep = lum(base["NAV"]) < 0.2                          # меню тёмное: знаки состояния — светлые
    st = _D if deep else _L
    base.setdefault("NAV_OK", st["OK"])
    base.setdefault("NAV_WRN", st["WRN"])
    base.setdefault("NAV_ERR", st["ERR"])
    base.setdefault("NAV_LN", mix(base["NAV_INK"], base["NAV"], 0.6))
    return SimpleNamespace(name=name, note=note, who=who, dark=dark, font=font, head=head or font, r=r, fs=fs, bw=bw, c=base)


def _rgb(h: str) -> tuple[int, int, int]:
    return int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)


def mix(a: str, b: str, k: float) -> str:
    """Цвет между a и b: k = 0 — a, 1 — b."""
    return "#" + "".join(f"{round(x + (y - x) * k):02x}" for x, y in zip(_rgb(a), _rgb(b), strict=True))


def lum(h: str) -> float:
    r, g, b = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in (x / 255 for x in _rgb(h)))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    x, y = sorted((lum(a), lum(b)), reverse=True)
    return (x + 0.05) / (y + 0.05)


THEMES: dict[str, SimpleNamespace] = {
    "tandem": _t("Тандем", "светлая, фирменная", "цвета логотипа мастерской, меню коричневое", head="Montserrat", INK="#1d1712", MUT="#6b6056", LINE="#e2dbd2", LINE2="#bfb3a5", BG="#f6f3ef", SF="#ffffff", HOV="#faf7f3", GRID="#eee8e0", DESK="#ddd5ca",
                 ACC="#e8731a", ACT="#1d1207", ACC_INK="#a34a08", ACC_BG="#fdeedf", NAV="#3a2a20", NAV_INK="#f7efe6", NAV_MUT="#d3c3b4", NAV_SEL="#5a4131", NAV_SELI="#ffc08a"),
    "night": _t("Тандем, ночь", "тёмная, фирменная", "для вечера и тёмного кабинета", True, head="Montserrat", INK="#f3ebe3", MUT="#b9aa9b", LINE="#43372d", LINE2="#6b5a4b", BG="#1e1814", SF="#29211b", HOV="#332921", GRID="#382e26", DESK="#120e0b",
                ACC="#f08a3c", ACT="#1d1207", ACC_INK="#ffb57d", ACC_BG="#4b301c", NAV="#17120f", NAV_INK="#f3ebe3", NAV_MUT="#b9aa9b", NAV_SEL="#4b301c", NAV_SELI="#ffb57d", PAPER="#f4efe8"),
    "sheet": _t("Ватман", "светлая, самая строгая", "цветное на экране — только трубы и замечания", font="IBM Plex Sans", r=0, INK="#111111", MUT="#5c5c57", LINE="#cfcfca", LINE2="#8d8d86", BG="#fbfbf9", SF="#ffffff", HOV="#f4f4f1", GRID="#e6e6e2", DESK="#e6e6e1",
                ACC="#1c1c1c", ACC_DK="#3a3a3a", ACC_INK="#111111", ACC_BG="#e9e9e4", NAV="#fbfbf9", NAV_INK="#111111", NAV_MUT="#4c4c48", NAV_SEL="#e4e4de", NAV_SELI="#111111"),
    "blue": _t("Синька", "тёмная, синий лист", "светокопия: для показа на экране", True, font="IBM Plex Sans", r=2, INK="#f2f7ff", MUT="#b9d0ee", LINE="#2f5f9f", LINE2="#6f9bd3", BG="#0f3563", SF="#15417a", HOV="#1b4a88", GRID="#24528f", DESK="#0a2749",
               ACC="#f2f7ff", ACC_DK="#cfe2ff", ACT="#0f3563", ACC_INK="#ffffff", ACC_BG="#2a63ab", NAV="#0c2c54", NAV_INK="#f2f7ff", NAV_MUT="#b9d0ee", NAV_SEL="#2a63ab", NAV_SELI="#ffffff", PAPER="#134079", PINK="#e8f1ff",
               ERR="#ffb0a8", ERR_BG="#6a2f45", WRN_BG="#4d4a3c", OK="#9be8b0", OK_BG="#1c5a5c", PIPES={**BLACK, "V0": "#a9b6ff", "V1": "#5cc6ff", "V1_2": "#ffffff", "V2": "#ff8df3", "T4": "#7ce0a0"}),
    "cad": _t("Чёрное поле", "тёмная, как в САПР", "когда рядом открыт nanoCAD или AutoCAD", True, r=3, INK="#eceff2", MUT="#aab2bc", LINE="#434951", LINE2="#6d7682", BG="#24272b", SF="#2d3136", HOV="#363b41", GRID="#3a3f46", DESK="#15171a",
              ACC="#4aa8b8", ACT="#07191c", ACC_INK="#8fdbe7", ACC_BG="#23474e", NAV="#1d2023", NAV_INK="#eceff2", NAV_MUT="#aab2bc", NAV_SEL="#23474e", NAV_SELI="#a5e6f0", PAPER="#0b0c0d", PINK="#e4e7ea", PIPES=BLACK),
    "hall": _t("Машинный зал", "светлая, зелёно-серая", "мягче белого, на весь рабочий день", font="PT Sans", r=3, fs=14, INK="#15211a", MUT="#46574c", LINE="#bccabf", LINE2="#8aa090", BG="#e3eae4", SF="#f7faf7", HOV="#edf2ed", GRID="#dbe4dc", DESK="#c3d0c6",
               ACC="#1f5a44", ACC_INK="#17503b", ACC_BG="#cfe3d6", NAV="#cbd8ce", NAV_INK="#15211a", NAV_MUT="#3b4c41", NAV_SEL="#1f5a44", NAV_SELI="#ffffff"),
    "panel": _t("Диспетчерская", "средне-серая", "цвет — только у ошибок и замечаний", r=2, INK="#17191b", MUT="#45494d", LINE="#a9aeb2", LINE2="#7d8489", BG="#c9ccce", SF="#dddfe1", HOV="#d2d5d7", GRID="#c4c8cb", DESK="#b0b5b9",
                ACC="#3b434a", ACC_INK="#17191b", ACC_BG="#b9c0c6", NAV="#b9bec2", NAV_INK="#17191b", NAV_MUT="#33383c", NAV_SEL="#3b434a", NAV_SELI="#ffffff", ERR="#9c1408", ERR_BG="#ffc9c2", WRN="#5f3c00", WRN_BG="#ffdd8f", OK="#1d4d24", OK_BG="#c3d6c5", NAV_OK="#1d4d24", NAV_WRN="#5f3c00", NAV_ERR="#9c1408"),
    "water": _t("Чистая вода", "светлая, прохладная", "мягче и современнее остальных", font="Golos Text", r=8, INK="#0d2227", MUT="#48646b", LINE="#cfe0e3", LINE2="#93b0b6", BG="#eef6f7", SF="#ffffff", HOV="#f3f9fa", GRID="#e2eef0", DESK="#cfe1e4",
                ACC="#00697a", ACC_INK="#005a69", ACC_BG="#d5edf1", NAV="#063f4a", NAV_INK="#ecfafc", NAV_MUT="#b2d6dc", NAV_SEL="#00697a", NAV_SELI="#ffffff"),
    "copper": _t("Бетон и медь", "светлая, тёплая", "если оранжевый слишком ярок", font="Golos Text", r=4, INK="#1e1c1a", MUT="#5b5650", LINE="#cbc7c1", LINE2="#99938b", BG="#e9e7e4", SF="#f8f7f5", HOV="#f0eeeb", GRID="#e2dfda", DESK="#cdc9c3",
                 ACC="#9a4a26", ACC_INK="#823a1a", ACC_BG="#f0dccf", NAV="#46433f", NAV_INK="#f5f2ee", NAV_MUT="#cdc7bf", NAV_SEL="#9a4a26", NAV_SELI="#ffffff"),
    "contrast": _t("Контраст", "светлая, крупная", "проектор, яркое солнце, слабое зрение", font="PT Sans", r=3, fs=15, bw=2, INK="#000000", MUT="#333333", LINE="#6b6b6b", LINE2="#000000", BG="#ffffff", SF="#ffffff", HOV="#f0f0f0", GRID="#bdbdbd", DESK="#c8c8c8",
                   ACC="#003a8c", ACC_INK="#003a8c", ACC_BG="#cfe0ff", NAV_MUT="#222222", NAV_SEL="#003a8c", NAV_SELI="#ffffff", ERR="#9b0000", ERR_BG="#ffe0dd", WRN="#5c3a00", WRN_BG="#ffe7a8", OK="#0b4f14", OK_BG="#d3f0d6"),
    "light": _t("Прежняя, светлая", "как до 0.15", "акцент можно выбрать", INK="#1b1a18", MUT="#68655f", LINE="#dedcd7", LINE2="#c4c0b8", BG="#f3f3f1", SF="#ffffff", HOV="#f8f8f6", GRID="#ecebe7", SEL="#fdf8f3", OFF="#aaa69e", DESK="#e4e2dd",
                ACC="#e8731a", ACC_INK="#b5520a", ACC_BG="#fdf0e6", WRN_BG="#fff5e0", WRN_LN="#ecd9a8", OK_BG="#eaf5eb", OK_LN="#c5e0c7", ACC_OFF="#e3cdbb"),
    "dark": _t("Прежняя, тёмная", "как до 0.15", "акцент можно выбрать", True, INK="#eceae6", MUT="#a5a19a", LINE="#3b3a37", LINE2="#5a5853", BG="#1d1c1b", SF="#272624", HOV="#302f2c", GRID="#33322f", SEL="#2b2521", OFF="#6f6c66", DESK="#141312",
               ACC="#e8731a", ACC_INK="#ffa866", ACC_BG="#42301f", ERR="#ff8b80", ERR_BG="#43211e", WRN="#e9b949", WRN_BG="#3b301a", WRN_LN="#5c4a22", OK="#7fce86", OK_BG="#1f3322", OK_LN="#35563a", ACC_OFF="#5a4a3d"),
}
DAY, NIGHT, OLD = "tandem", "night", ("light", "dark")
C = SimpleNamespace()


def set_theme(key: str = DAY, accent: str = "orange") -> None:
    t = THEMES.get(key, THEMES[DAY])
    C.__dict__.clear()
    C.__dict__.update(t.c, dark=t.dark, key=key if key in THEMES else DAY, r=t.r, fs=t.fs, bw=t.bw, font=t.font, head=t.head)
    if key in OLD and accent in ACCENTS:
        _, acc, dk, ink, bg, ink_d, bg_d = ACCENTS[accent]
        C.__dict__.update(ACC=acc, ACC_DK=dk, ACC_INK=ink_d if t.dark else ink, ACC_BG=bg_d if t.dark else bg)
        C.__dict__.update(NAV_SEL=C.ACC_BG, NAV_SELI=C.ACC_INK)


def chosen(cfg: dict[str, Any], dark_system: bool = False) -> str:
    """Тема из настроек. До 0.15 были «светлая» и «тёмная»: при первом запуске они становятся «Тандемом»; прежние остались в списке."""
    if cfg.get("theme_v") != 2:
        cfg["theme"] = {"dark": NIGHT, "system": "system"}.get(cfg.get("theme", ""), DAY)
        cfg["theme_v"] = 2
    key = cfg["theme"]
    return (NIGHT if dark_system else DAY) if key == "system" else key if key in THEMES else DAY


set_theme()


def qss() -> str:
    c, r, b, z = C, C.r, C.bw, C.fs
    head = f'"{c.head}", "{c.head} SemiBold", ' if c.head != c.font else ""
    check = "check" if lum(c.ACT) > 0.5 else "check_dark"
    return f"""
* {{ font-family: "{c.font}", "Segoe UI", "Inter", "Noto Sans", sans-serif; font-size: {z}px; color: {c.INK}; }}
QMainWindow, QDialog, QWidget#page, QScrollArea, QWidget#body {{ background: {c.BG}; }}
QScrollArea {{ border: 0; }}
QLabel {{ background: transparent; }}
QLabel#h1 {{ font-family: {head}"{c.font}", "Segoe UI", "Noto Sans", sans-serif; font-size: {z + 7}px; font-weight: 600; }}
QLabel#h2 {{ font-size: {z + 1}px; font-weight: 600; }}
QLabel#sub {{ color: {c.MUT}; }}
QLabel#tiny {{ color: {c.MUT}; font-size: {z - 2}px; }}
QFrame#card {{ background: {c.SF}; border: {b}px solid {c.LINE}; border-radius: {r + 1 if r else 0}px; }}
QFrame#top {{ background: {c.SF}; border-bottom: 1px solid {c.LINE}; }}
QLabel#logo {{ background: {c.ACC}; color: {c.ACT}; font-weight: 700; border-radius: {min(r, 6)}px; }}
QFrame#side {{ background: {c.NAV}; border: 0; border-right: {b}px solid {c.LINE}; }}
QPushButton#side {{ background: transparent; border: 0; color: {c.NAV_MUT}; text-align: left; padding: 6px 12px; }}
QPushButton#side:hover, QToolButton#rail:hover {{ background: {mix(c.NAV, c.NAV_SEL, 0.5)}; }}
QToolButton#rail {{ background: transparent; border: 0; padding: 7px 8px; min-width: 24px; min-height: 24px; }}
QToolButton#rail[st="on"] {{ background: {c.NAV_SEL}; }}
QToolButton#shot {{ padding: 6px; }}
QToolButton#shot:checked {{ background: {c.ACC_BG}; border-color: {c.ACC}; color: {c.ACC_INK}; font-weight: 600; }}
QFrame#numbers {{ background: {c.SF}; border: 0; border-bottom: 1px solid {c.LINE}; }}
QPushButton#num2 {{ font-size: {z + 2}px; font-weight: 600; border: 0; border-radius: 0; background: transparent; color: {c.ACC_INK}; padding: 0; text-align: left; }}
QPushButton#num2:hover {{ text-decoration: underline; }}
QTreeWidget#nav {{ background: {c.NAV}; color: {c.NAV_INK}; border: 0; border-radius: 0; outline: 0; padding: 6px 4px; }}
QTreeWidget#nav::item {{ padding: 6px 4px; border: 0; }}
QTreeWidget#nav::item:selected {{ background: {c.NAV_SEL}; color: {c.NAV_SELI}; }}
QTreeWidget#nav::item:hover:!selected {{ background: {mix(c.NAV, c.NAV_SEL, 0.5)}; }}
QTreeWidget#nav::branch, QTreeWidget#nav::branch:selected {{ background: {c.NAV}; image: none; }}
QPushButton, QToolButton {{ background: {c.SF}; border: {b}px solid {c.LINE}; border-radius: {r}px; padding: 5px 12px; }}
QPushButton:hover, QToolButton:hover {{ background: {c.HOV}; border-color: {c.LINE2}; }}
QPushButton:disabled, QToolButton:disabled {{ color: {c.OFF}; background: {c.BG}; }}
QPushButton#pri {{ background: {c.ACC}; border-color: {c.ACC}; color: {c.ACT}; font-weight: 600; }}
QPushButton#pri:hover {{ background: {c.ACC_DK}; }}
QPushButton#pri:disabled {{ background: {c.ACC_OFF}; border-color: {c.ACC_OFF}; }}
QPushButton#chip {{ border-radius: 9px; padding: 1px 9px; font-size: {z - 2}px; color: {c.MUT}; background: {c.BG}; }}
QPushButton#chip[st="допущение"] {{ background: {c.WRN_BG}; color: {c.WRN}; border-color: {c.WRN_LN}; }}
QPushButton#chip[st="wrong"] {{ background: {c.ERR_BG}; color: {c.ERR}; border-color: {c.ERR}; }}
QPushButton#chip[st="задано"] {{ background: {c.OK_BG}; color: {c.OK}; border-color: {c.OK_LN}; }}
QToolButton::menu-indicator {{ image: none; }}
QLineEdit, QComboBox, QPlainTextEdit {{ background: {c.SF}; border: {b}px solid {c.LINE}; border-radius: {min(r, 5)}px; padding: 4px 7px; selection-background-color: {c.ACC}; selection-color: {c.ACT}; }}
QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus {{ border: {b}px solid {c.ACC}; }}
QLineEdit[st="miss"], QComboBox[st="miss"] {{ border: {b}px solid {c.ERR}; background: {c.ERR_BG}; }}
QLineEdit[st="bad"] {{ border: 2px solid {c.ERR}; }}
QLineEdit[st="допущение"], QComboBox[st="допущение"] {{ background: {c.WRN_BG}; }}
QLineEdit[st="man"] {{ background: {c.ACC_BG}; border-color: {c.ACC}; color: {c.ACC_INK}; font-weight: 600; }}
QComboBox::drop-down {{ border: 0; width: 22px; }}
QComboBox::down-arrow {{ image: url("{UI}/arrow.png"); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {c.SF}; border: 1px solid {c.LINE}; selection-background-color: {c.ACC_BG}; selection-color: {c.ACC_INK}; outline: 0; }}
QCheckBox {{ spacing: 7px; background: transparent; }}
QCheckBox::indicator, QTableWidget::indicator {{ width: 15px; height: 15px; border: 1px solid {c.LINE2}; border-radius: 3px; background: {c.SF}; }}
QCheckBox::indicator:hover {{ border-color: {c.ACC}; }}
QCheckBox::indicator:checked, QTableWidget::indicator:checked {{ background: {c.ACC}; border-color: {c.ACC}; image: url("{UI}/{check}.png"); }}
QListWidget::item {{ padding: 6px 8px; border: 0; }}
QTableWidget, QTextBrowser, QTreeWidget, QListWidget {{ background: {c.SF}; border: {b}px solid {c.LINE}; border-radius: {min(r, 5)}px; gridline-color: {c.GRID}; outline: 0; }}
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
QToolTip {{ background: {c.INK}; color: {c.SF}; border: 0; padding: 5px; }}
QScrollBar:vertical {{ background: transparent; width: 11px; }} QScrollBar:horizontal {{ background: transparent; height: 11px; }}
QScrollBar::handle {{ background: {c.LINE2}; border-radius: 4px; min-height: 28px; min-width: 28px; margin: 2px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }} QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QWidget#strip {{ background: {c.SF}; border-bottom: 1px solid {c.LINE}; }}
QSplitterHandle {{ background: {c.LINE}; }}
QWidget#foot {{ background: {c.SF}; border-top: 1px solid {c.LINE}; }}
QFrame#panel {{ background: {c.SEL}; border: 1px solid {c.LINE}; border-top: 0; border-bottom: 0; }}
QLabel#bad {{ color: {c.ERR}; }}
QFrame#float QScrollArea, QFrame#float QWidget#plain, QFrame#plain {{ background: {c.SF}; border: 0; }}
QFrame#float {{ background: {c.SF}; border: 1px solid {c.LINE2}; border-radius: {min(r + 3, 10) if r else 0}px; }}
QFrame#need {{ background: {c.ERR_BG}; border: 0; border-bottom: 2px solid {c.ERR}; }}
QFrame#need QScrollArea, QWidget#needb {{ background: transparent; }}
QPushButton#needh {{ border: 0; background: transparent; color: {c.ERR}; font-weight: 600; padding: 2px 0; text-align: left; }}
QFrame#need QPushButton#link {{ color: {c.INK}; }}
QLabel#toast {{ background: {c.INK}; color: {c.SF}; border-radius: 6px; padding: 7px 12px; }}
QToolButton#ic {{ padding: 4px; min-width: 20px; min-height: 22px; }}
QToolButton#ic:checked, QPushButton#seg:checked, QToolButton#seg:checked {{ background: {c.ACC_BG}; border-color: {c.ACC}; color: {c.ACC_INK}; }}
QPushButton#seg {{ border-radius: 0; padding: 5px 10px; margin-left: -1px; }}
QPushButton#link {{ border: 0; background: transparent; color: {c.ACC_INK}; padding: 2px 0; text-align: left; }}
QPushButton#link:hover {{ text-decoration: underline; }}
QPushButton#row {{ border: 0; border-radius: 5px; background: transparent; text-align: left; padding: 7px 10px; }}
QPushButton#row:hover {{ background: {c.HOV}; }}
QLabel#pill {{ border-radius: 9px; padding: 2px 9px; font-size: {z - 2}px; background: {c.BG}; color: {c.MUT}; }}
QLabel#pill[st="ok"] {{ background: {c.OK_BG}; color: {c.OK}; }}
QLabel#pill[st="pre"], QLabel#pill[st="old"] {{ background: {c.WRN_BG}; color: {c.WRN}; }}
QLabel#pill[st="bad"] {{ background: {c.ERR_BG}; color: {c.ERR}; }}
QPushButton#num {{ font-size: {z + 5}px; font-weight: 600; border: 0; border-bottom: 1px dotted {c.ACC}; border-radius: 0; background: transparent; color: {c.ACC_INK}; padding: 0 0 1px 0; text-align: left; }}
QLabel#alt {{ color: {c.MUT}; font-size: {z - 2}px; padding-left: 2px; }}
QPushButton#more {{ border: 0; border-top: 1px solid {c.GRID}; border-radius: 0; background: transparent; color: {c.ACC_INK}; font-weight: 600; text-align: left; padding: 9px 0 5px 0; }}
QLabel#note {{ border-radius: {min(r, 5)}px; padding: 7px 10px; background: {c.OK_BG}; color: {c.INK}; }}
QLabel#note[st="warn"] {{ background: {c.WRN_BG}; }}
QLabel#note[st="bad"] {{ background: {c.ERR_BG}; }}
QPushButton#way {{ text-align: left; font-weight: 600; padding: 7px 11px; }}
QPushButton#way:checked {{ background: {c.ACC_BG}; border-color: {c.ACC}; color: {c.ACC_INK}; }}
QLabel#big {{ font-size: {z + 5}px; font-weight: 600; }}
"""


def dress(w: Any, n: int = 0) -> None:
    """Оформить часть окна. Каждая часть оформляется сама: страница, которую не видно, ждёт, пока её откроют."""
    w.setStyleSheet(qss())
    w.dressed = n


def fonts() -> None:
    """Шрифты тем из поставки (SIL OFL). Один раз на запуск; без них Qt возьмёт Segoe UI."""
    from PySide6.QtGui import QFontDatabase
    if not _LOADED:
        for f in sorted((data_dir() / "ui" / "fonts").glob("*.ttf")):
            _LOADED.append(QFontDatabase.addApplicationFont(str(f)))


_LOADED: list[int] = []


def apply(app: Any, cfg: dict[str, Any]) -> None:
    """Цвета приложения: «system» берёт настройку Windows. Сами виджеты оформляет dress()."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QPalette
    fonts()
    set_theme(chosen(cfg, app.styleHints().colorScheme() == Qt.ColorScheme.Dark), cfg.get("accent", "orange"))
    pal = QPalette()
    R = QPalette.ColorRole
    for role, c in ((R.Window, C.BG), (R.Base, C.SF), (R.AlternateBase, C.HOV), (R.Text, C.INK), (R.WindowText, C.INK), (R.Button, C.SF), (R.ButtonText, C.INK), (R.Highlight, C.ACC), (R.HighlightedText, C.ACT), (R.PlaceholderText, C.OFF),
                    (R.Link, C.ACC_INK)):
        pal.setColor(role, QColor(c))
    app.setPalette(pal)
