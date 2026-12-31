"""Миниатюры объектов для стартового экрана: схема без рамки, рисуется при сохранении или когда программа свободна."""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QPainter

from vkcore import paths, sheet
from vkcore.engine import compute
from vkcore.project import Project, ProjectError

from .state import State
from .view import PRINT, SchemeView

W, H = 840, 300
log = logging.getLogger("vk")


def file(p: Path) -> Path:
    d = paths.user_dir() / "thumbs"
    d.mkdir(exist_ok=True)
    return d / (hashlib.sha1(str(p.resolve()).lower().encode()).hexdigest()[:20] + ".png")


def fresh(p: Path) -> Path | None:
    """Готовая миниатюра, если проект с тех пор не меняли."""
    f = file(p)
    try:
        return f if f.stat().st_mtime >= p.stat().st_mtime else None
    except OSError:
        return None


def draw(pages: list[Any], view: SchemeView) -> QImage:
    pg = sheet.bare(pages[0])
    im = QImage(W, H, QImage.Format.Format_RGB32)
    im.fill(QColor(PRINT.PAPER))
    q = QPainter(im)
    z = min((W - 24) / pg.w, (H - 24) / pg.h)
    q.translate((W - pg.w * z) / 2, (H - pg.h * z) / 2)
    q.scale(z, z)
    view.draw(q, pg)
    q.end()
    return im


class Thumbs(QObject):
    """Рисует недостающие миниатюры по одной, не задерживая окно надолго."""
    ready = Signal(object)

    def __init__(self, st: State):
        super().__init__()
        self.st = st
        self.view = SchemeView()
        self.view.pal = PRINT
        self.queue: list[Path] = []
        self.bad: set[Path] = set()               # не посчитались: второй раз не пробуем
        self.t = QTimer(self, interval=30)
        self.t.timeout.connect(self.step)

    def want(self, files: list[Path]) -> None:
        self.queue = [f for f in files if f not in self.bad and not fresh(f)]
        self.t.start() if self.queue else self.t.stop()

    def stop(self) -> None:
        self.t.stop()

    def keep(self, path: Path, pages: list[Any]) -> None:
        """Проект сохранили: лист уже собран, осталось его уменьшить."""
        try:
            if pages:
                draw(pages, self.view).save(str(file(path)))
        except (OSError, ValueError):
            log.exception("миниатюра %s", path)

    def step(self) -> None:
        if not self.queue:
            self.t.stop()
            return
        f = self.queue.pop(0)
        st = self.st
        try:
            p = Project.load(f)
            r = compute(p, st.norms, st.db, st.rules)
            if not r.scheme:
                raise ValueError("схемы нет")
            draw(sheet.compose(p, r), self.view).save(str(file(f)))
        except (OSError, ValueError, ProjectError, KeyError, TypeError, AttributeError) as e:
            log.warning("миниатюра %s: %s", f, e)
            self.bad.add(f)
            return
        self.ready.emit(f)


__all__ = ["Thumbs", "draw", "file", "fresh"]
