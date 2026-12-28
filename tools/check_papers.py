"""Проверка ссылок справочника документов: что скачивается, что нет. Нужен интернет. Запуск: python tools/check_papers.py [отчёт.txt]"""
import json
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from vkcore import fetch  # noqa: E402
from vkcore.equipdb import EquipDB  # noqa: E402


def main() -> None:
    urls = {a["url"]: f"{a['maker']} {a['name']}" for a in json.loads((ROOT / "data/papers.json").read_text("utf-8"))["papers"] if "url" in a}
    db = EquipDB(ROOT / "data/equipment.sqlite")
    for u, m in db.con.execute("SELECT DISTINCT url, maker FROM equipment WHERE url LIKE 'http%'"):
        urls.setdefault(u, f"{m}, источник данных базы")
    db.close()
    with tempfile.TemporaryDirectory() as d:
        def one(a: tuple[int, str]) -> str:
            i, u = a
            try:
                f = fetch.get(u, Path(d) / str(i))
                return f"файл     {f.stat().st_size / 1e6:6.1f} МБ {f.suffix}"
            except fetch.FetchError as e:
                return f"ССЫЛКА   {e}"
        with ThreadPoolExecutor(6) as pool:
            res = list(pool.map(one, enumerate(urls)))
    lines = [f"{r:34} {t[:70]:70} {u}" for r, (u, t) in zip(res, urls.items(), strict=True)]
    text = "\n".join([*sorted(lines), f"Скачивается {sum(r.startswith('файл') for r in res)} из {len(res)}"])
    Path(sys.argv[1]).write_text(text, "utf-8") if len(sys.argv) > 1 else None
    print(text)


if __name__ == "__main__":
    main()
