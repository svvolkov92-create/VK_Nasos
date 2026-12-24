"""Собирает data/equipment.sqlite — начальное наполнение базы (ТЗ, раздел 5). Все записи — «не проверено»."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from vkcore.equipdb import EquipDB  # noqa: E402

path = ROOT / "data/equipment.sqlite"
path.unlink(missing_ok=True)
db = EquipDB(path)
for s in json.loads((ROOT / "tools/pumps_source.json").read_text("utf-8"))["series"]:
    for m in s["models"]:
        db.put("pump", dict(maker=s["vendor"], model=m["model"], name=f"Насос {m['model']}", dn=m["dn"], pn=s["pn"] * 10,
                            conn="фланцевое", mass=m.get("mass"), url=s["url"], source=s["source"], date="12.2026",
                            series=s["series"], q=m["q"], h=m["h"], n=m["n"], qh=m.get("pts"), t_max=s["t_max"], u=None if s["series"] == "RW" else 380), False)
# Тепловодомер ВСХНд: описание типа СИ и карточка; S = 1/(q при потере 0,1 кгс/см²)², q в л/с
SRC = "all-pribors.ru, описание типа 40606-09; artr.ru"
EXP = {40: 6.4, 50: 12, 65: 17, 80: 36, 100: 65, 150: 140, 200: 210, 250: 380}
for dn, qmin, qn, qmax, thr, q01, L, mass, imp in [
        (40, .45, 30, 60, .15, 26, 200, 7.8, 100), (50, .45, 50, 90, .15, 38, 200, 9.8, 100),
        (65, .6, 60, 120, .2, 40, 200, 10.5, 100), (80, .6, 120, 200, .25, 100, 225, 13.2, 100),
        (100, .9, 230, 300, .25, 128, 250, 15.5, 100), (150, 2, 400, 600, 1.0, 310, 300, 40, 1000),
        (200, 4, 750, 1000, 1.5, 550, 350, 51, 1000), (250, 6, 1100, 1600, 3.0, 800, 450, 75, 1000)]:
    db.put("meter", dict(maker="Тепловодомер", model=f"ВСХНд-{dn}", name="Счётчик холодной воды турбинный с импульсным выходом",
                         dn=dn, pn=16, conn="фланцевое", size=f"L={L} мм", mass=mass, source=SRC, date="12.2026",
                         url="https://artr.ru/Armatura/Kounters/ArmaTrade_arma_kounters_VSHN_VSGN_VSTN_turb.htm",
                         mtype="turbine", qmin=qmin, qexp=EXP[dn], qn=qn, qmax=qmax, thr=thr, s=round(1 / (q01 / 3.6) ** 2, 7),
                         pulse=imp, s_note="по расходу при потере 0,1 кгс/см² из паспорта; эксплуатационный — СП 30, табл. 12.1"),
           False)
# Декаст ВКМ / ВСКМ 90 с импульсным выходом: каталог 2024. Потерь в каталоге нет: S по предельной потере 0,1 МПа при Qmax
for model, dn, qmin, qe, qn, qmax, L, mass in [
        ("ВКМ-15 ДГ", 15, .03, 1.2, 1.5, 3, 110, 1.5), ("ВКМ-20 ДГ", 20, .05, 2, 2.5, 5, 130, 1.7),
        ("ВСКМ 90-25 ДГ", 25, .07, 2.8, 3.5, 7, 260, 2.6), ("ВСКМ 90-32 ДГ", 32, .12, 4, 6, 12, 260, 2.8),
        ("ВСКМ 90-40 ДГ", 40, .2, 6.4, 10, 20, 300, 5.1), ("ВСКМ 90-50 ДГ", 50, .45, 12, 15, 30, 300, 11.2)]:
    db.put("meter", dict(maker="Декаст", model=model, name="Счётчик холодной воды крыльчатый с импульсным выходом", dn=dn,
                         pn=16, conn="фланцевое" if dn == 50 else "резьбовое", size=f"L={L} мм", mass=mass,
                         source="Каталог Декаст 2024 (класс B)", date="2024",
                         url="https://torg.ooo/wa-data/public/site/decast/catalog-decast-2024.pdf", mtype="vane", qmin=qmin,
                         qexp=qe, qn=qn, qmax=qmax, s=round(10 / (qmax / 3.6) ** 2, 6), pulse=10,
                         s_note="предельная потеря 0,1 МПа при Qmax (в каталоге S нет); порога в каталоге нет"), False)
# Трубы: один сортамент на материал
PIPES = [
    ("Сталь оцинкованная", "ГОСТ 3262-75", "steel", 0.2, 16, "резьбовое / грувлок",
     [(15, 21.3, 2.8, 1.28), (20, 26.8, 2.8, 1.66), (25, 33.5, 3.2, 2.39), (32, 42.3, 3.2, 3.09), (40, 48, 3.5, 3.84),
      (50, 60, 3.5, 4.88), (65, 75.5, 4, 7.05), (80, 88.5, 4, 8.34), (100, 114, 4.5, 12.15), (125, 140, 4.5, 15.04),
      (150, 165, 4.5, 17.81)]),
    ("Сталь электросварная", "ГОСТ 10704-91", "steel", 0.2, 16, "сварка / фланцы",
     [(50, 57, 3.5, 4.62), (65, 76, 3.5, 6.26), (80, 89, 3.5, 7.38), (100, 108, 4, 10.26), (125, 133, 4, 12.73),
      (150, 159, 4.5, 17.15), (200, 219, 6, 31.52)]),
    ("Сталь нержавеющая", "EN 10312", "steel", 0.03, 16, "пресс-фитинги",
     [(15, 18, 1, None), (20, 22, 1.2, None), (25, 28, 1.2, None), (32, 35, 1.5, None), (40, 42, 1.5, None),
      (50, 54, 1.5, None), (65, 76.1, 2, None), (80, 88.9, 2, None), (100, 108, 2, None)]),
    ("Полиэтилен ПЭ100 SDR17", "ГОСТ 18599-2001", "polymer", 0.01, 10, "сварка",
     [(50, 63, 3.8, None), (65, 75, 4.5, None), (80, 90, 5.4, None), (100, 110, 6.6, None), (100, 125, 7.4, None),
      (125, 140, 8.3, None), (150, 160, 9.5, None), (150, 180, 10.7, None), (200, 225, 13.4, None)]),
    ("Полипропилен PP-R SDR6", "ГОСТ 32415-2013", "polymer", 0.01, 20, "сварка",
     [(15, 20, 3.4, None), (20, 25, 4.2, None), (25, 32, 5.4, None), (32, 40, 6.7, None), (40, 50, 8.3, None),
      (50, 63, 10.5, None), (65, 75, 12.5, None), (80, 90, 15, None), (100, 110, 18.3, None)]),
]
for mat, doc, method, ke, pn, conn, rows in PIPES:
    for dn, d, s, m1 in rows:
        db.put("pipe", dict(maker="", model=f"{mat} {d:g}×{s:g}".replace(".", ","), name=f"Труба {mat[0].lower() + mat[1:]} {d:g}×{s:g}".replace(".", ","),
                            doc=doc, dn=dn, pn=pn, conn=conn, source="сортамент " + doc, date="", mat=mat, d=d, s=s, ke=ke,
                            method=method, m1=m1), False)
db.con.commit()
print({k: len(db.items(k)) for k in ("pump", "meter", "pipe")})
db.con.execute("VACUUM")
