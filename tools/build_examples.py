"""Три условных примера: дом с двумя зонами (напоры и запасы контрольного примера ТЗ), дом с одной зоной, объект без насосов.

Репозиторий публичный: реквизитов настоящих объектов здесь быть не должно."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from vkcore.project import ASSUMED, Project  # noqa: E402
from vkcore.schema import new_zone  # noqa: E402

M3D, L = 1 / 86400, 1e-3
TZ = "ТЗ, раздел 11"
FAKE = "условное значение для примера"


def make(name, given, fake, zones, cons):
    p = Project()
    for k, v in given.items():
        p.set(k, v, TZ)
    for k, v in fake.items():
        p.set(k, v, FAKE, ASSUMED)
    p.data["zones"] = [{**new_zone(i + 1), **z} for i, z in enumerate(zones)]
    p.data["consumers"] = cons
    p.save(ROOT / "examples" / name)
    return p


V = "Жилой дом с ваннами длиной от 1500 мм и душем"
common = {"bld.floor_h": 3.0, "bld.z_pump": -3.0, "bld.z_meter": -3.0, "tu.z_ref": -0.9, "inlet.length": 18.0, "inlet.z": -2.7, "obj.author": "Исполнитель", "obj.contact": "", "gvs.dh_hx": 5.0}
make("Дом с двумя зонами.vkproj",
     {"obj.code": "ПРИМЕР-3-ВК", "obj.name": "Жилой дом, 18 этажей (условный пример)", "obj.address": "г. Хабаровск", "obj.gip": "ГИП", "tu.number": "3", "tu.date": "01.12.2026", "tu.h_gar": 40.0, "tu.h_gar_fire": 35.0, "fire.reserve": 0.0},
     {**common, "bld.floors": 18, "bld.flats": 216, "bld.volume": 42000.0, "tu.q_day": 130 * M3D, "tu.h_max": 48.0, "fire.jets": 2, "fire.z_pk": 52.35, "fire.h_net": 4.0, "gvs.q_ht": 24000.0, "gvs.h_sup": 1.5, "gvs.h_circ": 3.0,
      "room.l": 6.0, "room.w": 4.0, "room.h": 2.8, "room.pit_size": "500x500x700"},
     [dict(floors="1–9", z=25.1, z_low=1.1, h_c=4.5, h_h=5.5, reserve=2.0), dict(floors="10–18", z=52.1, z_low=28.1, h_c=5.5, h_h=6.5, reserve=2.8)],
     [dict(type=V, zone=1, u=270, n=324), dict(type=V, zone=2, u=270, n=324)])
make("Дом с одной зоной.vkproj", {},
     {**common, "obj.code": "ПРИМЕР-1-ВК", "obj.name": "Жилой дом, 9 этажей (условный пример)", "obj.address": "г. Хабаровск", "obj.gip": "ГИП", "tu.number": "1", "tu.date": "01.12.2026", "tu.h_gar": 28.0, "tu.h_gar_fire": 25.0,
      "bld.floors": 9, "bld.volume": 16000.0, "tu.q_day": 60 * M3D, "fire.on": False, "ps.n_work": 1, "ps.n_res": 1, "ps.control": "cascade"},
     [dict(floors="1–9", z=25.1, z_low=1.1, h_c=4.0, h_h=5.0, reserve=2.0)], [dict(type=V, zone=1, u=160, n=216)])
make("Без насосов.vkproj", {},
     {**common, "obj.code": "ПРИМЕР-2-ВК", "obj.name": "Административное здание, 3 этажа (условный пример)", "obj.address": "г. Хабаровск", "obj.gip": "ГИП", "obj.purpose": "Административное здание", "bld.fclass": "Ф4.3", "tu.number": "2",
      "tu.date": "01.12.2026", "tu.h_gar": 45.0, "tu.h_gar_fire": 40.0, "bld.floors": 3, "bld.volume": 6000.0, "tu.q_day": 10 * M3D, "fire.on": False, "gvs.scheme": "none", "room.pit": False},
     [dict(floors="1–3", z=7.1, z_low=1.1, h_c=3.0, reserve=2.0)], [dict(type="Административное здание, офис", zone=1, u=120, n=30)])
