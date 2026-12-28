"""Состояние программы: проект, база, результат. Любая правка — пересчёт через четверть секунды."""
from __future__ import annotations

import json
import logging
import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QLockFile, QObject, QTimer, Signal

from vkcore import font, objects, paths
from vkcore.engine import compute
from vkcore.equipdb import EquipDB
from vkcore.norms import Norms
from vkcore.papers import Shelf
from vkcore.project import ASSUMED, SET, Project
from vkcore.result import Result
from vkcore.rules import Rules
from vkcore.schema import FIELDS
from vkcore.scheme import build

log = logging.getLogger("vk")
KEEP = 10


class State(QObject):
    changed = Signal()             # пересчитано
    replaced = Signal()            # открыт другой проект или откат: формы перечитать
    layout = Signal()              # схема переложена при протяжке мышью, расчёт прежний
    dirty_changed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.cfg_path = paths.user_dir() / "settings.json"
        try:
            self.cfg: dict[str, Any] = json.loads(self.cfg_path.read_text("utf-8"))
        except (OSError, json.JSONDecodeError):
            self.cfg = {}
        self.project = self.new_project()
        self.result = Result()
        self.dirty = False
        self.style = 0                 # номер оформления: страницы с картинками перерисовываются при смене темы
        self.drag: tuple[str, tuple[float, ...]] | None = None
        self.opened = 0                # номер открытого проекта: по нему видно, что схема стала другой целиком
        self.history: list[str] = []
        self.future: list[str] = []
        self.db: EquipDB | None = None
        self.open_base(Path(self.cfg.get("base") or paths.user_dir() / "base"))
        self.timer = QTimer(self, singleShot=True, interval=250)
        self.timer.timeout.connect(self.recompute)
        self.auto = QTimer(self, interval=60_000)
        self.auto.timeout.connect(self.autosave)
        self.auto.start()
        self.snap()

    # ---------------------------------------------------------------- база и настройки
    def open_base(self, folder: Path) -> None:
        paths.seed(folder)
        db = EquipDB(folder / "equipment.sqlite")
        norms, rules = Norms.load(folder / "norms.json"), Rules.load(folder / "rules.json")
        if self.db:
            self.db.close()
        font.FONT_DIRS[:] = [folder / "fonts"]
        self.base, self.db, self.norms, self.rules, self.shelf = folder, db, norms, rules, Shelf(folder)

    def new_project(self) -> Project:
        """Пустой проект с настройками «для новых проектов»."""
        p = Project()
        for k, v in self.cfg.get("defaults", {}).items():
            if k in FIELDS and v not in (None, ""):
                p.set(k, v, "настройки программы", ASSUMED if k in p.meta else SET)
        return p

    def save_cfg(self) -> None:
        self.cfg_path.write_text(json.dumps(self.cfg, ensure_ascii=False, indent=1), "utf-8")

    @property
    def who(self) -> str:
        """Кто сидит за программой: подпись замечаний."""
        import getpass
        try:
            return str(self.cfg.get("defaults", {}).get("obj.author") or getpass.getuser())
        except (OSError, KeyError, ImportError):
            return "инженер"

    @property
    def admin(self) -> bool:
        return bool(self.cfg.get("admin", True))

    def out_dir(self) -> Path:
        """Папка объекта: заданная для выпуска, рядом с проектом или «Документы»."""
        if self.cfg.get("out"):
            return Path(self.cfg["out"])
        return self.project.path.parent if self.project.path else Path.home() / "Documents"

    # ---------------------------------------------------------------- правки
    def snap(self) -> None:
        self.current = json.dumps(self.project.to_dict(), ensure_ascii=False)

    def touch(self) -> None:
        """Проект изменён: запомнить прежнее состояние, пересчитать."""
        self.history.append(self.current)
        del self.history[:-100]
        self.future.clear()
        self.snap()
        self.set_dirty(True)
        self.timer.start()

    def move(self, key: str, dx: float, dy: float, done: bool) -> None:
        """Сдвиг мышью на схеме: dx, dy — от начала протяжки. Пока тянут, схема только перекладывается, без пересчёта."""
        p = self.project
        if self.drag is None or self.drag[0] != key:
            self.drag = (key, tuple(p.shifts.get(key, (0.0, 0.0))))
        x, y = self.drag[1][0] + dx, self.drag[1][1] + dy
        if key.startswith(("m:zone", "m:fire", "m:aupt")):
            x = max(x, 0.0)                       # левее общего коллектора ряд не поставить
        if x or y:
            p.shifts[key] = [x, y]
        else:
            p.shifts.pop(key, None)
        if done:
            self.drag = None
            self.touch()
            self.recompute()
        elif self.result.scheme:
            self.result.scheme = build(p.on(self.result.data), self.result, self.rules)
            self.layout.emit()

    def unshift(self, key: str | None = None) -> None:
        """Вернуть на место: одно или всё."""
        p = self.project
        if key is None and p.shifts:
            p.shifts.clear()
        elif key is None or p.shifts.pop(key, None) is None:
            return
        self.touch()
        self.recompute()

    def go_history(self, n: int) -> None:
        """Перейти к состоянию n правок назад (n > 0) или вперёд (n < 0)."""
        a, b = (self.history, self.future) if n > 0 else (self.future, self.history)
        for _ in range(abs(n) - 1):
            b.append(self.current)
            self.current = a.pop()
        self.undo(n > 0)

    def undo(self, back: bool = True) -> None:
        a, b = (self.history, self.future) if back else (self.future, self.history)
        if a:
            b.append(self.current)
            path = self.project.path
            self.project = Project.from_dict(json.loads(a.pop()))
            self.project.path = path
            self.snap()
            self.set_dirty(True)
            self.recompute()
            self.replaced.emit()

    def set_dirty(self, v: bool) -> None:
        self.dirty = v
        self.dirty_changed.emit()

    def recompute(self) -> None:
        self.timer.stop()
        assert self.db is not None
        try:
            self.result = compute(self.project, self.norms, self.db, self.rules)
        except Exception as e:                  # сбой расчёта не должен закрывать окно: он виден в журнале и в файле журнала
            log.exception("расчёт")
            from vkcore.result import ERROR, Check
            self.result = Result()
            self.result.journal.append(Check(ERROR, "crash", f"Внутренняя ошибка расчёта: {e}", "", "", "", f"Журнал программы: {paths.user_dir() / 'vk.log'}"))
        self.changed.emit()

    def flush(self) -> None:
        if self.timer.isActive():
            self.recompute()

    # ---------------------------------------------------------------- файлы
    def replace(self, p: Project, dirty: bool = False) -> None:
        self.project = p
        self.opened += 1
        self.history.clear()
        self.future.clear()
        self.snap()
        self.set_dirty(dirty)
        self.recompute()
        self.replaced.emit()

    def open(self, path: Path) -> None:
        p = Project.load(path)
        old = p.norms
        self.replace(p)
        self.recent(path)
        self.norm_changes = [self.norms.data[k]["title"] for k, v in old.items() if k in self.norms.data and self.norms.data[k]["value"] != v["value"]]

    def save(self, path: Path) -> None:
        self.flush()
        self.project.summary = objects.summary(self.project, self.result)
        self.project.save(path)
        self.project.path = path
        self.set_dirty(False)
        self.recent(path)

    def recent(self, path: Path) -> None:
        items = [str(path)] + [a for a in self.cfg.get("recent", []) if a != str(path)]
        self.cfg["recent"] = items[:8]
        self.cfg["objects"] = ([str(path)] + [a for a in self.cfg.get("objects") or items if a != str(path)])[:300]
        self.save_cfg()

    # ---------------------------------------------------------------- автосохранение
    # У каждого запущенного окна своя папка с замком: две программы не мешают друг другу
    def start_session(self) -> Path | None:
        """Открывает сессию. Возвращает копию, оставшуюся после нештатного закрытия, если она есть."""
        root = paths.user_dir() / "autosave"
        root.mkdir(exist_ok=True)
        left: list[Path] = []
        for d in [a for a in root.iterdir() if a.is_dir()]:
            lock = QLockFile(str(d / "lock"))
            lock.setStaleLockTime(0)
            if not lock.tryLock(0):
                continue                          # окно ещё работает
            left += d.glob("*.vkproj")
            lock.unlock()
        self.session = root / f"{datetime.now():%Y%m%d-%H%M%S-%f}-{os.getpid()}"
        self.session.mkdir()
        self.lock = QLockFile(str(self.session / "lock"))
        self.lock.setStaleLockTime(0)
        self.lock.tryLock(0)
        return max(left, key=lambda a: a.name, default=None)

    def drop_old(self) -> None:
        for d in (paths.user_dir() / "autosave").iterdir():
            if d != self.session and d.is_dir() and QLockFile(str(d / "lock")).tryLock(0):
                shutil.rmtree(d, ignore_errors=True)

    def autosave(self) -> None:
        if not self.dirty:
            return
        try:
            self.project.save(self.session / f"{datetime.now():%Y%m%d-%H%M%S}.vkproj")
            for old in sorted(self.session.glob("*.vkproj"))[:-KEEP]:
                old.unlink()
        except OSError:
            log.exception("автосохранение")

    def end_session(self) -> None:
        self.auto.stop()
        self.lock.unlock()
        shutil.rmtree(self.session, ignore_errors=True)
