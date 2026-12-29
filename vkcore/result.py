"""Результат расчёта: значения, шаги с формулами, журнал проверок, позиции оборудования."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .flows import Flow
from .hydraulics import Pipe
from .pumps import System

ERROR, WARN, INFO = "ошибка", "предупреждение", "сообщение"


@dataclass
class Step:
    section: str
    title: str
    formula: str
    subst: str
    result: str
    ref: str = ""
    note: str = ""


@dataclass
class Check:
    level: str
    code: str                  # стабильный ключ — к нему привязан комментарий инженера
    title: str
    actual: str = ""
    limit: str = ""
    ref: str = ""
    hint: str = ""
    page: str = ""             # раздел программы, где это исправить
    fix: str = ""              # поле, которое снимает замечание
    soft: bool = False         # пустое поле, без которого можно обойтись: комментарий не нужен


@dataclass
class Val:
    key: str
    section: str
    title: str
    fam: str                   # семейство единиц
    value: float | None
    computed: float | None
    manual: bool = False
    nd: int = 2


@dataclass
class Option:
    rec: dict[str, Any]
    ok: bool
    reasons: list[str]
    metrics: dict[str, Any]
    rank: tuple = ()


@dataclass
class Position:
    """Позиция подбора: что требуется, какие есть варианты, что выбрано."""
    key: str
    kind: str
    title: str
    need: dict[str, float]
    options: list[Option] = field(default_factory=list)
    chosen: Option | None = None
    by_user: bool = False


@dataclass
class ZoneRes:
    idx: int
    n: int
    floors: str
    tot: Flow
    cold: Flow
    hot: Flow
    q: float = 0.0                 # расчётный расход питания зоны (через насосы)
    q_hr: float = 0.0
    h_c: float = 0.0               # требуемый напор по В1
    h_t: float | None = None       # по Т3
    h_req: float = 0.0
    lead: str = "В1"
    h_net: float = 0.0
    loss: dict[str, float] = field(default_factory=dict)          # потери в сети, взятые в расчёт: c — В1, h — Т3
    dh_common: float = 0.0
    z_dev: float = 0.0
    h_free: float = 0.0
    pumped: bool = False
    h_pump: float = 0.0
    reserve: float = 0.0
    prv: bool = False              # общий регулятор на зоне
    prv_set: float = 0.0           # его настройка, напор на выходе
    prv_dh: float | None = None    # потери в нём; None — в базе нет Kv
    h_after: float = 0.0           # напор у нижнего прибора после общего регулятора
    reg_text: str = ""             # «В1.1 и Т3: эт. 1–5, 40 шт.»
    regs: list[dict[str, Any]] = field(default_factory=list)      # этажи с регуляторами: floor, z, h (напор до регулятора)
    h_low: float | None = None
    night: Any = None              # работа ночью: reserve.Night
    small: PumpGroup | None = None # малый ночной насос
    h_dead: float = 0.0            # наибольший напор на выходе группы (нулевая подача), от оси насоса
    h_out: float = 0.0             # поддерживаемый напор на выходе группы
    pipe: Pipe | None = None
    pos: Position | None = None
    group: PumpGroup | None = None
    com: bool = False              # нежилые помещения
    dh_own: float = 0.0            # потери в своём счётчике зоны
    dh_gvs: float = 0.0            # потери в счётчике на подпитке ГВС


@dataclass
class PumpGroup:
    key: str
    sysm: str
    title: str
    q: float
    h: float
    n_work: int
    n_res: int
    system: System
    vfd: bool
    suction: Pipe | None = None
    pressure: Pipe | None = None
    branch: Pipe | None = None
    point: tuple[float, float] | None = None
    ratio: float | None = None
    p_shaft: float = 0.0
    p_motor: float | None = None   # кВт, один насос
    npsh_a: float | None = None
    npsh_r: float | None = None
    dead: float = 0.0              # напор насоса при нулевой подаче
    tank_v: float | None = None
    tank_w: float | None = None
    t: float = 10.0

    @property
    def fire(self) -> bool:
        return self.key.startswith("fire")


@dataclass
class FireZone:
    """Пожарный водопровод здания или одной зоны."""
    key: str                       # ключ насосной группы: fire, fire0, fire1…
    code: str                      # В2, В2.1…
    title: str
    z_pk: float
    z_low: float | None
    h_net: float
    h_req: float = 0.0
    pumped: bool = False
    group: PumpGroup | None = None
    jockey: PumpGroup | None = None
    prv_set: float | None = None   # настройка регулятора после насосов; None — регулятора нет
    prv_dh: float | None = None


@dataclass
class Result:
    ok: bool = False               # расчёт дошёл до конца
    steps: list[Step] = field(default_factory=list)
    vals: list[Val] = field(default_factory=list)
    journal: list[Check] = field(default_factory=list)
    zones: list[ZoneRes] = field(default_factory=list)
    positions: dict[str, Position] = field(default_factory=dict)
    groups: list[PumpGroup] = field(default_factory=list)
    flows: dict[str, Flow] = field(default_factory=dict)
    x: dict[str, Any] = field(default_factory=dict)      # прочие величины для схемы и документов
    rules: list[dict] = field(default_factory=list)
    scheme: Any = None
    data: dict[str, Any] = field(default_factory=dict)   # исходные данные без пустот: по ним шёл расчёт
    gaps: list[Any] = field(default_factory=list)        # что не заполнено и что взято вместо (gaps.Gap)

    wrong: list[Any] = field(default_factory=list)       # числа вне допустимых пределов и что взято вместо них (gaps.Gap)

    @property
    def missing(self) -> list[Any]:
        """Пустые поля, без которых подбор условный."""
        return [g for g in self.gaps if g.hard]

    def count(self, level: str) -> int:
        return sum(1 for c in self.journal if c.level == level)

    def open_warnings(self, comments: dict[str, str]) -> list[Check]:
        return [c for c in self.journal if c.level == WARN and not c.soft and not comments.get(c.code, "").strip()]
