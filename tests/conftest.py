import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from vkcore.engine import compute  # noqa: E402
from vkcore.equipdb import EquipDB  # noqa: E402
from vkcore.norms import Norms  # noqa: E402
from vkcore.project import Project  # noqa: E402
from vkcore.rules import Rules  # noqa: E402

EX = {"two": "Дом с двумя зонами.vkproj", "one": "Дом с одной зоной.vkproj", "none": "Без насосов.vkproj"}


class Env:
    def __init__(self):
        self.norms = Norms.load(ROOT / "data/norms.json")
        self.rules = Rules.load(ROOT / "data/rules.json")
        self.db = EquipDB(ROOT / "data/equipment.sqlite")
        self.root = ROOT

    def load(self, name, plan=False):
        """Пример. Ручной счёт в тестах сделан при потерях в обвязке 2 м; plan — потери берутся с плана помещения."""
        p = Project.load(ROOT / "examples" / EX[name])
        if not plan:
            p.set("ps.h_int", 2.0)
        return p

    def run(self, p):
        return compute(p, self.norms, self.db, self.rules)


@pytest.fixture
def env():
    e = Env()
    yield e
    e.db.close()
