"""ВК-Конструктор. Запуск окна, а также режимы без окна:

  main.py проект.vkproj                         открыть проект
  main.py --issue проект.vkproj папка ["комм."]  выпустить комплект; комментарий ставится к предупреждениям без него
  main.py --selftest отчёт.txt [снимок.png]     проверить собранную программу: расчёт, документы, окно
"""
from __future__ import annotations

import logging
import sys
import traceback
from functools import cache
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

from vkcore import APP, VERSION, paths


def setup_log() -> None:
    h = RotatingFileHandler(paths.user_dir() / "vk.log", maxBytes=500_000, backupCount=2, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logging.getLogger().addHandler(h)
    logging.getLogger("vk").setLevel(logging.INFO)
    logging.getLogger("vk").info("%s %s", APP, VERSION)


@cache
def qt() -> Any:
    """Одно приложение Qt на запуск: без него нет ни шрифтов, ни рисования."""
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([APP])


def issue(project: Path, folder: Path, comment: str = "") -> dict:
    from vkcore import docs
    from vkcore.engine import compute
    from vkcore.equipdb import EquipDB
    from vkcore.norms import Norms
    from vkcore.project import Project
    from vkcore.rules import Rules
    base = paths.user_dir() / "base"
    paths.seed(base)
    norms, db = Norms.load(base / "norms.json"), EquipDB(base / "equipment.sqlite")
    p = Project.load(project)
    r = compute(p, norms, db, Rules.load(base / "rules.json"))
    if comment:
        for c in r.open_warnings(p.comments):
            p.comments[c.code] = comment
    folder.mkdir(parents=True, exist_ok=True)
    rec = docs.issue(p, r, norms, base, folder)
    qt()
    from vkapp import pdf
    pdf.add(p, r, norms, base, rec, set(docs.KINDS))
    return rec


def window() -> tuple:
    from vkapp.state import State
    from vkapp.style import apply
    from vkapp.window import Window
    app = qt()
    app.setApplicationName(APP)
    app.setStyle("Fusion")
    st = State()
    apply(app, st.cfg)
    left = st.start_session()
    return app, Window(st), left


def selftest(out: Path, shot: Path | None) -> int:
    """Проверка собранной программы: пишет отчёт в файл, код возврата 0 — всё работает."""
    import tempfile
    fails: list[str] = []
    sys.excepthook = lambda t, v, tb: fails.append("".join(traceback.format_exception(t, v, tb)))      # сбои в обработчиках окна
    lines, code = [f"{APP} {VERSION}, Python {sys.version.split()[0]}, frozen={getattr(sys, 'frozen', False)}"], 0
    try:
        import ssl
        import urllib.request  # noqa: F401  — нужны проверке обновления
        lines.append(f"OK {ssl.OPENSSL_VERSION}")
        ex = paths.examples_dir()
        for f in sorted(ex.glob("*.vkproj")):
            rec = issue(f, Path(tempfile.mkdtemp()), "самопроверка")
            size = (Path(rec["folder"]) / rec["files"][0]).stat().st_size
            assert rec["files"][0].endswith(".pdf") and size > 100_000
            lines.append(f"OK выпуск «{f.stem}»: файлов {len(rec['files'])}, без данных {len(rec['missing'])}, PDF {size / 1e6:.1f} МБ")
        app, w, _ = window()
        from vkcore.project import Project
        w.show()
        w.st.replace(Project.load(next(ex.glob("Дом с двумя*"))))
        for key in w.pages:
            w.go(key)
            app.processEvents()
        w.go("zones")
        for _ in range(20):
            app.processEvents()
        assert w.st.result.ok and w.preview.pages
        assert w.papers.items and w.st.shelf.shipped
        lines.append(f"OK документы изготовителей: в справочнике {len(w.st.shelf.shipped)}, марок в примере {len(w.papers.items)}")
        lines.append(f"OK окно: страниц {len(w.pages)}, листов {len(w.preview.pages)}")
        import time

        from vkapp.style import DAY, THEMES
        from vkapp.variants import VariantsDialog
        from vkapp.viewer import Viewer
        t = time.perf_counter()
        for theme in (*THEMES, DAY):
            w.st.cfg["theme"] = theme
            w.apply_style()
            app.processEvents()
        lines.append(f"OK смена темы: {(time.perf_counter() - t) / (len(THEMES) + 1) * 1000:.0f} мс, тем {len(THEMES)}")
        t = time.perf_counter()
        docs_ = Viewer(w.st, w, w.go).docs
        lines.append(f"OK просмотр: документов {len(docs_)}, {(time.perf_counter() - t) * 1000:.0f} мс")
        t = time.perf_counter()
        lines.append(f"OK варианты: {len(VariantsDialog(w.st, w).c['heads'])}, {(time.perf_counter() - t) * 1000:.0f} мс")
        w.go("room")
        page = w.stack.currentWidget()
        page.set_view("3d")
        app.processEvents()
        v, ms = page.view, []
        for how in ("", "turn", "tick"):                     # подробный вид, поворот, бегущие стрелки
            t = time.perf_counter()
            for _ in range(10):
                if how != "tick":
                    v.busy, v.cost, v.yaw = how, 999.0, v.yaw + 9
                    v.update()
                v.clock += 0.04
                v.repaint()
            ms.append((time.perf_counter() - t) * 100)
            v.rest()
            v.repaint()
        lines.append(f"OK помещение: агрегатов {len(page.pl.units)}, замечаний {len(page.pl.problems)}, 3D подробно {ms[0]:.0f} мс, поворот {ms[1]:.0f} мс, стрелки {ms[2]:.1f} мс")
        page.set_view("plan")
        if shot:
            w.grab().save(str(shot))
        w.st.set_dirty(False)
        w.close()
    except Exception:
        fails.append(traceback.format_exc())
    if fails:
        code = 1
        lines += ["СБОЙ", *fails]
    out.write_text("\n".join(lines), encoding="utf-8")
    return code


def main() -> int:
    a = sys.argv[1:]
    setup_log()
    if a[:1] == ["--selftest"]:
        return selftest(Path(a[1]), Path(a[2]) if len(a) > 2 else None)
    if a[:1] == ["--issue"]:
        try:
            issue(Path(a[1]), Path(a[2]), a[3] if len(a) > 3 else "")
            return 0
        except Exception:
            logging.getLogger("vk").exception("--issue")
            return 1
    from PySide6.QtWidgets import QMessageBox
    app, w, left = window()

    def hook(t: type, v: BaseException, tb: object) -> None:
        logging.getLogger("vk").error("".join(traceback.format_exception(t, v, tb)))
        QMessageBox.critical(w, "Непредвиденная ошибка", f"{v}\n\nПроект открыт, данные на месте. Подробности: {paths.user_dir() / 'vk.log'}")
    sys.excepthook = hook
    w.showMaximized()
    w.auto_update()
    if left:
        if QMessageBox.question(w, "Восстановить работу?", f"Программа закрылась не штатно. Есть копия от {left.stem[6:8]}.{left.stem[4:6]} {left.stem[9:11]}:{left.stem[11:13]}. Открыть её?") == QMessageBox.StandardButton.Yes:
            from vkcore.project import Project
            p = Project.load(left)
            p.path = None
            w.st.replace(p, True)
        w.st.drop_old()
    if a and Path(a[0]).exists():
        w.open(Path(a[0]))
    elif not w.st.dirty and not w.st.project.path:
        w.go("objects")
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
