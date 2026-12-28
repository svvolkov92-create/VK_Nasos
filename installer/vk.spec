# PyInstaller: программа папкой (запускается быстрее, чем одним файлом). Запуск: pyinstaller installer/vk.spec
import os
ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
D = lambda *a: os.path.join(ROOT, *a)
datas = [(D("data", f), "data") for f in ("norms.json", "rules.json", "superseded.json", "sizes.json", "note.txt", "equipment.sqlite", "papers.json", "guide.html", "licenses.txt", "icon.ico", "font_metrics.json")]
datas += [(D("data", "templates"), "data/templates"), (D("data", "ui"), "data/ui"), (D("examples"), "data/examples")]
if os.path.exists(D("data", "fonts", "GOST_type_B.ttf")):
    datas.append((D("data", "fonts"), "data/fonts"))
from PyInstaller.utils.hooks import collect_data_files
datas += collect_data_files("ezdxf") + collect_data_files("docx")
a = Analysis([D("main.py")], pathex=[ROOT], datas=datas, hiddenimports=["openpyxl.cell._writer"],
             excludes=["tkinter", "matplotlib", "IPython", "pytest", "scipy", "pandas", "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtOpenGL", "PySide6.QtTest"])
DROP = ("opengl32sw", "Qt6Quick", "Qt6Qml", "Qt6Network", "Qt6Pdf", "Qt6VirtualKeyboard", "Qt6OpenGL", "qtvirtualkeyboard", "networkinformation", "tls", "_avif", "qdirect2d")
a.binaries = [b for b in a.binaries if not any(s.lower() in b[0].replace("\\", "/").lower() for s in DROP)]
a.datas = [b for b in a.datas if "translations" not in b[0].replace("\\", "/") or b[0].endswith(("qtbase_ru.qm", "qt_ru.qm"))]
a.datas = [b for b in a.datas if not b[0].endswith((".c", ".cpp", ".pyx", ".pxd", ".hpp"))]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="VK-Konstruktor", console=False, icon=D("data", "icon.ico"), upx=False, version=D("installer", "version.txt"))
coll = COLLECT(exe, a.binaries, a.datas, name="VK-Konstruktor", upx=False)
