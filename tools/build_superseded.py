"""Собирает data/superseded.json: отпечатки норм и правил прежних выпусков, которые с тех пор исправлены.

Запускать после build_norms.py и правки rules.json: старые записи берутся из истории git."""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from vkcore.norms import stamp  # noqa: E402


def past(name: str) -> list:
    """Файл во всех коммитах, где он менялся."""
    log = subprocess.run(["git", "log", "--format=%H", "--", name], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    return [json.loads(subprocess.run(["git", "show", f"{h}:{name}"], cwd=ROOT, capture_output=True, check=True).stdout) for h in log]


norms, rules = (json.loads((ROOT / "data" / f).read_text("utf-8")) for f in ("norms.json", "rules.json"))
out: dict = {"norms": {}, "rows": [], "rules": {}}
now_rows = {stamp(a) for a in norms["consumers"]["value"]}
for old in past("data/norms.json"):
    for k, v in old.items():
        if k in norms and stamp(v) != stamp(norms[k]):
            out["norms"].setdefault(k, []).append(stamp(v))
    out["rows"] += [stamp(a) for a in old["consumers"]["value"] if stamp(a) not in now_rows]
now = {stamp(a) for a in rules}
for old in past("data/rules.json"):
    for a in old:
        if stamp(a) in now:
            continue
        i = [b for b in old if b["action"] == a["action"]].index(a)                       # то же действие, тот же номер среди его правил
        out["rules"][stamp(a)] = [b for b in rules if b["action"] == a["action"]][i]["title"]
out["norms"] = {k: sorted(set(v)) for k, v in out["norms"].items()}
out["rows"] = sorted(set(out["rows"]))
(ROOT / "data/superseded.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), "utf-8")
print({k: len(v) for k, v in out.items()})
