"""Условные обозначения (УГО). Одно описание для DXF-блоков и для экрана.

Начертания — из библиотеки мастерской ITP_UGO 0.5.0, сверенной с ГОСТ 21.205-2016 и 21.208-2013. Мм на листе, поток
слева направо, вход — в (0, 0). Примитивы: poly, fill, circle, disc, text. Атрибуты: видимые — у приборов, остальные скрыты.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from math import cos, pi, sin

Pt = tuple[float, float]


@dataclass
class Sym:
    name: str
    title: str
    gost: str
    length: float = 6.0                                   # длина по оси трубы; 0 — подключается сбоку
    prims: list[tuple] = field(default_factory=list)
    tags: list[tuple[str, float, float, float]] = field(default_factory=list)      # видимые атрибуты: имя, x, y, высота
    box: tuple[float, float, float, float] = (0, -2, 6, 2)

    def poly(self, *p: Pt, closed: bool = False, dash: bool = False) -> Sym:
        self.prims.append(("poly", list(p), closed, dash))
        return self

    def fill(self, *p: Pt) -> Sym:
        self.prims.append(("fill", list(p)))
        return self

    def circle(self, x: float, y: float, r: float) -> Sym:
        self.prims.append(("circle", x, y, r))
        return self

    def disc(self, x: float, y: float, r: float) -> Sym:
        self.prims.append(("disc", x, y, r))
        return self

    def text(self, s: str, x: float, y: float, h: float = 2.5) -> Sym:
        self.prims.append(("text", s, x, y, h))
        return self

    def bow(self, h: float = 2.0) -> Sym:
        return self.poly((0, -h), (0, h), (3, 0), closed=True).poly((6, -h), (6, h), (3, 0), closed=True)

    def motor(self, y: float) -> Sym:
        return self.circle(3, y + 2.5, 2.5).text("M", 3, y + 2.5)


SYMS: dict[str, Sym] = {}


def sym(name: str, title: str, gost: str, box: tuple[float, float, float, float], length: float = 6.0) -> Sym:
    s = Sym("VK_" + name, title, gost, length, box=box)
    SYMS[name] = s
    return s


def tags(name: str, rot: int) -> list[tuple[str, float, float, float]]:
    """Видимые атрибуты в осях блока. У повёрнутого прибора буквы и позиция всё равно стоят друг над другом внутри круга."""
    ts = SYMS[name].tags
    if not rot or len(ts) < 2:
        return ts
    x0, y0, s = sum(t[1] for t in ts) / len(ts), sum(t[2] for t in ts) / len(ts), 1 if rot > 0 else -1
    return [(t, x0 + (y - y0) * s, y0, h) for t, _, y, h in ts]


def ellipse(cx: float, cy: float, a: float, b: float, n: int = 24) -> list[Pt]:
    return [(round(cx + a * cos(2 * pi * i / n), 4), round(cy + b * sin(2 * pi * i / n), 4)) for i in range(n)]


T = "ГОСТ 21.205-2016 табл. "
K = "ГОСТ 21.208-2013"
sym("KRAN", "Кран шаровой", T + "6 п. 16", (0, -2, 6, 2)).bow().circle(3, 0, .7)
sym("ZADVIZHKA", "Задвижка", T + "6 п. 10", (0, -2, 6, 2)).bow().poly((3, -1.5), (3, 1.5))
sym("ZATVOR", "Затвор дисковый поворотный", T + "6 п. 12", (0, -2, 6, 2)).poly((0, -2), (6, -2), (6, 2), (0, 2), closed=True).poly((1.4, 1.5), (4.6, -1.5))
sym("ZATVOR_M", "Затвор дисковый с электроприводом", T + "6 п. 12 + табл. 5 п. 4г", (0, -2, 6, 8)).poly((0, -2), (6, -2), (6, 2), (0, 2), closed=True).poly((1.4, 1.5), (4.6, -1.5)).poly((3, 2), (3, 3)).motor(3)
sym("KLAPAN_OBR", "Клапан обратный", T + "6 п. 5а", (0, -2, 6, 2)).poly((0, -2), (0, 2), (3, 0), closed=True).fill((6, -2), (6, 2), (3, 0))
sym("REG_DAVL", "Регулятор давления «после себя»", T + "7", (0, -2, 8, 6.5), 8).bow().poly((3, 0), (3, 3.5)).poly(*ellipse(3, 5, 1.8, 1.5), closed=True).poly((1.2, 5), (4.8, 5)).poly((4.8, 5), (8, 5), (8, 0)).poly((6, 0), (8, 0))
sym("FILTR", "Фильтр сетчатый", T + "1 п. 1", (0, -3, 6, 3)).poly((0, 0), (3, 3), (6, 0), (3, -3), closed=True).poly((3, -2.4), (3, 2.4), dash=True)
sym("VSTAVKA", "Вставка гибкая", T + "4 п. 6а", (0, -1.8, 6, 1.8)).poly((0, 0), (2.1, 0)).poly((3.9, 0), (6, 0)).poly((1.8, -1.8), (2.4, 1.8), (3, -1.8), (3.6, 1.8), (4.2, -1.8))
sym("SCHETCHIK", "Счётчик воды", T + "6 п. 26", (0, -2, 6, 2)).poly((0, -2), (6, -2), (6, 2), (0, 2), closed=True).fill((.4, -2), (6, -2), (6, 1.7))
sym("NASOS", "Насос центробежный", T + "2 п. 3а", (0, -4, 8, 4), 8).circle(4, 0, 4).fill((8, 0), (5.6, 1.35), (5.6, -1.35))
_bak = [(-3.4, 2.0), (3.4, 2.0)] + [(round(3.4 + .93 * sin(pi * i / 8), 3), 2 + 5 * i / 8) for i in range(1, 8)] + [(3.4, 7.0), (-3.4, 7.0)] + [(round(-3.4 - .93 * sin(pi * i / 8), 3), 7 - 5 * i / 8) for i in range(1, 8)]
sym("BAK", "Бак мембранный", T + "2 п. 1б", (-4.4, 0, 4.4, 7), 0).poly((0, 0), (0, 2)).poly(*_bak, closed=True)
sym("SPUSKNIK", "Кран спускной (контрольный) с заглушкой", T + "6 п. 16", (-2, -9.6, 2, 0), 0).poly((0, 0), (0, -2)).poly((-2, -2), (2, -2), (0, -5), closed=True).poly((-2, -8), (2, -8), (0, -5), closed=True).circle(0, -5, .7).poly((0, -8), (0, -9)).poly((-1.5, -9), (1.5, -9), (1.5, -9.6), (-1.5, -9.6), closed=True)
_m = sym("MANOMETR", "Манометр показывающий", K + " прил. Б", (-5, 0, 5, 15), 0).poly((0, 0), (0, 1)).poly((-1.2, 1), (1.2, 1), (0, 2.7), closed=True).poly((-1.2, 4.4), (1.2, 4.4), (0, 2.7), closed=True).poly((1.7, 1.5), (1.7, 3.9), (0, 2.7), closed=True).disc(0, 2.7, .35).poly((0, 4.4), (0, 5)).circle(0, 10, 5)
_m.tags = [("TAG", 0, 11.9, 2.5), ("POS", 0, 8.1, 2.5)]
_d = sym("DATCHIK", "Прибор по месту", K + " табл. 1", (-5, 0, 5, 12), 0).poly((0, 0), (0, 2)).circle(0, 7, 5)
_d.tags = [("TAG", 0, 8.9, 2.5), ("POS", 0, 5.1, 2.5)]
sym("VODOPODG", "Блок водоподготовки", "начертание мастерской", (0, -8, 30, 8), 30).poly((0, -8), (30, -8), (30, 8), (0, 8), closed=True).text("Водо-", 15, 2.2, 3.5).text("подготовка", 15, -3, 3.5)
sym("REZERVUAR", "Резервуар с разрывом струи", T + "2 п. 1а", (0, -10, 30, 6), 30).poly((0, 6), (0, -10), (30, -10), (30, 6)).poly((0, 0), (4, 0), (4, -1)).poly((3, -4), (27, -4), dash=True).poly((30, 0), (30, 0.01)).text("V", 15, -7)
sym("VORONKA", "Сброс с разрывом струи", "начертание мастерской", (-2.5, -6, 2.5, 0), 0).poly((-2.5, -1), (0, -4), (2.5, -1)).poly((0, -4), (0, -6))
sym("PRIYAMOK", "Приямок с дренажным насосом", "начертание мастерской", (0, -8, 16, 4), 16).poly((0, 3), (0, -8), (16, -8), (16, 3)).poly((2, -2), (14, -2), dash=True).poly((8, 0), (16, 0)).poly((8, 0), (8, -6))
sym("ZATVOR_K", "Затвор дисковый с контролем положения", T + "6 п. 12", (0, -2, 6, 2)).poly((0, -2), (6, -2), (6, 2), (0, 2), closed=True).poly((1.4, 1.5), (4.6, -1.5)).disc(3, 0, .55)
sym("RASHOD", "Расходомер для проверки подачи насосов", T + "6 п. 26", (0, -2, 8, 2), 8).poly((0, -2), (8, -2), (8, 2), (0, 2), closed=True).fill((0, 2), (0, -2), (7.6, -2))
sym("GOLOVKA", "Головка пожарная ГМ-80 с заглушкой", "начертание мастерской", (0, -2, 3, 2), 3).poly((2, 2), (0, 2), (0, -2), (2, -2)).poly((0, 0), (3, 0))
_s = sym("STENA", "Наружная стена", "начертание мастерской", (0, -4.5, 2, 4.5), 2).poly((0, -4.5), (0, 4.5)).poly((2, -4.5), (2, 4.5)).poly((0, 0), (2, 0))
for _k in range(6):
    _s.poly((0, -4.5 + 1.5 * _k), (2, -3 + 1.5 * _k))
sym("UZEL_UPR", "Узел управления", "начертание мастерской", (0, -2.6, 6, 2.6)).poly((0, -2.6), (0, 2.6)).poly((6, -2.6), (6, 2.6)).poly((0, 2.6), (6, -2.6))
sym("NASOS_J", "Жокей-насос", T + "2 п. 3а", (0, -2.8, 5.6, 2.8), 5.6).circle(2.8, 0, 2.8).fill((5.6, 0), (3.9, 1), (3.9, -1))
sym("UZEL_UCH", "Водомерный узел (схема отдельно)", "начертание мастерской", (0, -5, 20, 5), 20).poly((0, -5), (20, -5), (20, 5), (0, 5), closed=True).fill((0, -5), (20, -5), (20, 5))
sym("UZEL", "Соединение труб", "ГОСТ 21.206-2012", (-.6, -.6, .6, .6), 0).disc(0, 0, .6)
sym("STRELKA", "Направление потока", "ГОСТ 21.206-2012", (-2.4, -1.6, 0, 1.6), 0).fill((0, 0), (-2.4, 1.2), (-2.4, -1.2))
_o = sym("OTMETKA", "Отметка уровня", "ГОСТ Р 21.101-2026", (-3, 0, 15, 9), 0).poly((-3, 0), (3, 0)).poly((-1.8, 1.8), (0, 0), (1.8, 1.8)).poly((0, 0), (0, 5), (15, 5))
_o.tags = [("OTM", 7.8, 7, 2.5)]
ATTRS = [("POS", "Позиция"), ("MARKA", "Марка"), ("DN", "DN"), ("PN", "PN")]
