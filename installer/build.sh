#!/bin/bash
# Сборка установщика на Linux: Windows-Python под Wine + NSIS. Нужны: wine, nsis, xvfb; WIN — папка с Windows-Python (py/) и w.sh.
set -euo pipefail
export LC_ALL=C.UTF-8          # без UTF-8 makensis падает на русских именах файлов
ROOT=$(cd "$(dirname "$0")/.." && pwd); WIN=${WIN:-/home/claude/win}; V=$(python3 -c "import sys;sys.path.insert(0,'$ROOT');import vkcore;print(vkcore.VERSION)")
cd "$ROOT"; rm -rf build dist; mkdir -p dist
xvfb-run -a "$WIN/w.sh" WINEPATH="Z:${WIN//\//\\}\\py\\Library\\bin" wine "$WIN/py/python.exe" -m PyInstaller installer/vk.spec --noconfirm --distpath build/dist --workpath build/work --log-level WARN
test -f build/dist/VK-Konstruktor/VK-Konstruktor.exe
for f in sqlite3.dll ffi-8.dll libexpat.dll; do test -f "build/dist/VK-Konstruktor/_internal/$f" || { echo "в сборке нет $f"; exit 1; }; done
makensis -V2 -DVERSION="$V" -DROOT="$ROOT" -DDIST="$ROOT/build/dist/VK-Konstruktor" -DOUT="$ROOT/dist/VK-Konstruktor-$V-setup.exe" installer/setup.nsi
ls -la dist; du -sh build/dist/VK-Konstruktor
