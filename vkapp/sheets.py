"""Выбор листа: кнопка с названием, под ней все листы картинками."""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QFrame, QGridLayout, QToolButton

from .style import C

W, H = 132, 82


class Sheets(QToolButton):
    """Ведёт себя как ряд вкладок: сколько листов, какой открыт."""
    currentChanged = Signal(int)

    def __init__(self, view: Any):
        super().__init__()
        self.view, self.pages, self.cur = view, [], 0
        self.setToolTip("Листы: схема, спецификация и остальные")
        self.clicked.connect(self.drop)
        self.menu_: QFrame | None = None
        self.tight = False

    def fill(self, pages: list[Any]) -> None:
        """Состав листов другой или те же с новым содержимым; открытый остаётся открытым, пока он есть."""
        self.pages = pages
        self.cur = self.cur if self.cur < len(pages) else 0
        self.caption()

    def count(self) -> int:
        return len(self.pages)

    def currentIndex(self) -> int:
        return self.cur if self.pages else -1

    def setCurrentIndex(self, i: int) -> None:
        if 0 <= i < len(self.pages) and i != self.cur:
            self.cur = i
            self.caption()
            self.currentChanged.emit(i)

    def squeeze(self, on: bool) -> None:
        self.tight = on
        self.caption()

    def caption(self) -> None:
        n = len(self.pages)
        self.setEnabled(n > 0)
        t = self.pages[self.cur].tab if n else "Листов нет"
        self.setText(f"{t} ▾" if self.tight or n < 2 else f"{t} · {self.cur + 1} из {n} ▾")

    def shot(self, pg: Any) -> QPixmap:
        """Миниатюра листа теми же линиями, что и сам лист."""
        k = 2
        pm = QPixmap(W * k, H * k)
        pm.fill(QColor(C.PAPER))
        q = QPainter(pm)
        z = min(W * k / pg.w, H * k / pg.h)
        q.translate((W * k - pg.w * z) / 2, (H * k - pg.h * z) / 2)
        q.scale(z, z)
        self.view.draw(q, pg)
        q.end()
        return pm

    def drop(self) -> None:
        f = QFrame(self.window(), Qt.WindowType.Popup)
        f.setObjectName("float")
        f.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        g = QGridLayout(f)
        g.setContentsMargins(10, 10, 10, 10)
        g.setSpacing(6)
        for i, pg in enumerate(self.pages):
            b = QToolButton()
            b.setObjectName("shot")
            b.setCheckable(True)
            b.setChecked(i == self.cur)
            b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            b.setIcon(QIcon(self.shot(pg)))
            b.setIconSize(QSize(W, H))
            b.setText(pg.tab)
            b.setToolTip(f"{pg.title}, {pg.fmt}")
            b.setFixedWidth(W + 18)
            b.clicked.connect(lambda _=False, i=i: (f.close(), self.setCurrentIndex(i)))
            g.addWidget(b, i // 4, i % 4)
        self.menu_ = f
        f.adjustSize()
        f.move(self.mapToGlobal(QPoint(0, self.height() + 2)))
        f.show()


__all__ = ["Sheets"]
