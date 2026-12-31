"""Собирает data/equipment.sqlite — начальное наполнение базы (ТЗ, раздел 5). Все записи — «не проверено»."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import motors  # noqa: E402
from tools.catalog3 import fill  # noqa: E402
from vkcore.equipdb import KINDS, EquipDB  # noqa: E402
from vkcore.pumps import at  # noqa: E402

path = ROOT / "data/equipment.sqlite"
CATALOG = 4                                  # выпуск каталога: записи новее, чем в базе у пользователя, добавляются при обновлении
path.unlink(missing_ok=True)
db = EquipDB(path)
for s in json.loads((ROOT / "tools/pumps_source.json").read_text("utf-8"))["series"]:
    for m in s["models"]:
        db.put("pump", dict(maker=s["vendor"], model=m["model"], name=f"Насос {m['model']}", dn=m["dn"], pn=s["pn"] * 10,
                            conn="фланцевое", mass=m.get("mass"), url=s["url"], source=s["source"], date="12.2026",
                            series=s["series"], q=m["q"], h=m["h"], n=m["n"], qh=m.get("pts"), t_max=s["t_max"], u=None if s["series"] == "RW" else 380), False)
# Тепловодомер ВСХНд: описание типа СИ и карточка; S = 1/(q при потере 0,1 кгс/см²)², q в л/с
SRC = "artr.ru; описание типа 61401-15 (прежний номер 40606-09)"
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
old = db.con.execute("SELECT MAX(id) FROM equipment").fetchone()[0]

# ---------------------------------------------------------------- выпуск 2: многоступенчатые насосы, арматура, баки
multi = json.loads((ROOT / "tools/multistage_source.json").read_text("utf-8"))
a = multi["antarus"]
for s in a["series"]:
    eta = [tuple(e) for e in s["eta"]]
    for m in s["models"]:
        qh = [list(t) for t in zip(s["q"], m["h"], strict=True)]
        # кривая мощности — из напора и КПД средней модели серии: N = ρ·g·Q·H/(3600·1000·η)
        qn = [[q, round(9.80665 * q * at(qh, q) / 3600 / (e / 100), 3)] for q, e in eta if qh[0][0] <= q <= qh[-1][0]]
        db.put("pump", dict(maker=a["maker"], model=m["model"], name=f"Насос вертикальный многоступенчатый Antarus {m['model']}", conn="", mass=m["mass"], url=a["url"],
                            source=a["source"], date="12.2026", series=f"MLV {s['nom']}", q=s["nom"], h=round(at(qh, s["nom"]), 1), n=m["n"], qh=qh, qn=qn, qnpsh=s["npsh"], u=380,
                            t_max=a["t_max"]), False)
w = multi["wilo"]
for m in w["models"]:
    # Q–H в открытом доступе нет: H = H0 − c·Q² через края паспортного диапазона (на V 1606 — ниже настоящей на 6–7 %)
    (qa, qb), (ha, hb) = m["q"], m["h"]
    c = (ha - hb) / (qb * qb - qa * qa)
    qh = [[round(q, 2), round(ha + c * (qa * qa - q * q), 1)] for q in (qa + (qb - qa) * i / 7 for i in range(8))]
    nom = int(m["model"].split()[-1].split("/")[0][:-2])
    db.put("pump", dict(maker=w["maker"], model=m["model"], name=f"Насос вертикальный многоступенчатый Wilo {m['model']}", dn=m["dn"], pn=w["pn"], conn="", mass=m["mass"], url=w["url"],
                        source=w["source"], date="12.2026", series=f"Helix V {nom}", q=nom, h=round(at(qh, nom), 1), n=m["n"], qh=qh, approx="да", rpm=w["rpm"], u=380, t_max=w["t_max"]), False)

DF = dict(maker="Danfoss", source="Каталог «Арматура для систем водоснабжения» RB.16.A10.50, 2021; поставку уточнить (в РФ с 2022 г. — Ридан)", date="2021",
          url="https://assets.danfoss.com/documents/192080/AF300943833616ru-RU0204.pdf")
for dn, kv, mass, L, art in [(15, 15, .2, 61, "065B8207"), (20, 28, .34, 70, "065B8208"), (25, 39, .48, 84, "065B8209"), (32, 84, .76, 96, "065B8210"), (40, 156, 1.12, 106.5, "065B8211"),
                             (50, 243, 1.88, 127.5, "065B8212"), (65, 476, 3.63, 133, "065B8213"), (80, 770, 5.6, 156, "065B8214"), (100, 1200, 8.55, 192, "065B8215")]:
    db.put("valve", dict(DF, model=f"BVR DN{dn}", article=art, name="Кран шаровой латунный полнопроходной", dn=dn, pn=40, conn="резьбовое", size=f"L={L:g} мм", mass=mass, vtype="кран", mat="латунь", kv=kv), False)
for dn, mass, kv, art in [(50, 3.3, 79, "065B8400"), (65, 3.6, 174, "065B8401"), (80, 4, 275, "065B8402"), (100, 6.3, 496, "065B8403"), (125, 7.5, 883, "065B8404"), (150, 8.5, 1212, "065B8405"), (200, 12.2, 2500, "065B8406")]:
    db.put("valve", dict(DF, model=f"VFY-WH DN{dn}", article=art, name="Затвор дисковый поворотный межфланцевый с ручкой", dn=dn, pn=16, conn="межфланцевое", mass=mass, vtype="затвор", mat="чугун", kv=kv), False)
for dn, art, n, t in [(50, "065B8440", .015, 12), (65, "065B8441", .015, 12), (80, "065B8442", .045, 7), (100, "065B8443", .045, 12), (125, "065B8444", .045, 12), (150, "065B8445", .045, 12), (200, "065B8446", .045, 35)]:
    db.put("evalve", dict(DF, model=f"VFY-WA DN{dn} с AMB-Y", article=art, name="Затвор дисковый поворотный с электроприводом", dn=dn, pn=16, conn="межфланцевое", n=n, u=230, t_open=t), False)
for dn, mass in [(25, 1.9), (32, 1.9), (40, 2.1), (50, 2.9), (65, 3), (80, 3.6), (100, 4.4), (125, 6.6), (150, 7.6), (200, 11.4)]:
    db.put("valve", dict(maker="АДЛ", model=f"Гранвэл ЗПВС-FL-3 DN{dn}", name="Затвор дисковый поворотный межфланцевый с ручкой", dn=dn, pn=16, conn="межфланцевое", mass=mass, vtype="затвор", mat="чугун",
                         source="Каталог «Гранвэл»", url="https://www.vtkgroup.ru/wp-content/uploads/katalog-granvel.pdf", date="12.2026"), False)
for dn, L in [(40, 140), (50, 150), (65, 170), (80, 180), (100, 190), (125, 200), (150, 210), (200, 230)]:
    db.put("valve", dict(maker="BENARMO", model=f"30ч39р DN{dn}", name="Задвижка клиновая с обрезиненным клином", dn=dn, pn=16, conn="фланцевое", size=f"L={L} мм", vtype="задвижка", mat="чугун",
                         source="Паспорт 30ч39р (массы в паспорте нет)", url="https://dn.ru/storage/certificates/benarmo/zadvizhka/pa_zadvizhka_chugunnaya_benarmo_30ch39p.pdf", date="12.2026"), False)
for dn, kv, mass, L, art in [(15, 4, .15, 58, "065B8224"), (20, 8, .225, 65, "065B8225"), (25, 10.3, .33, 75, "065B8226"), (32, 18, .545, 80, "065B8227"), (40, 24, .685, 86, "065B8228"), (50, 40, 1.025, 94, "065B8229")]:
    db.put("check", dict(DF, model=f"NRV EF DN{dn}", article=art, name="Клапан обратный пружинный латунный", dn=dn, pn=25, conn="резьбовое", size=f"L={L} мм", mass=mass, kv=kv, p_open=.02), False)
for dn, kv, mass, L, art in [(40, 47, 4.2, 85, "065B7470"), (50, 99, 5.8, 100, "065B7471"), (65, 159, 8.1, 120, "065B7472"), (80, 222, 10.2, 140, "065B7473"), (100, 396, 14.5, 170, "065B7474"), (125, 619, 24, 200, "065B7475"),
                             (150, 890, 32, 230, "065B7476")]:
    db.put("check", dict(DF, model=f"NVD 402 DN{dn}", article=art, name="Клапан обратный фланцевый", dn=dn, pn=16, conn="фланцевое", size=f"L={L} мм", mass=mass, kv=kv), False)
for dn, kv, mass, L, art in [(50, 39.4, 1.2, 54, "065B7505"), (65, 83, 1.8, 54, "065B7506"), (80, 138, 2.9, 57, "065B7507"), (100, 250, 3.9, 64, "065B7508"), (125, 505, 5.8, 70, "065B7509"), (150, 891, 8, 76, "065B7510"),
                             (200, 1510, 14, 95, "065B7511")]:
    db.put("check", dict(DF, model=f"NVD 805 DN{dn}", article=art, name="Клапан обратный межфланцевый двустворчатый", dn=dn, pn=16, conn="межфланцевое", size=f"L={L} мм", mass=mass, kv=kv), False)
for dn, kv, mass, L, cell, art in [(15, 5.3, 2.2, 130, .54, "065B7740"), (20, 9.5, 3.3, 150, .54, "065B7741"), (25, 16.5, 3.8, 160, .87, "065B7742"), (32, 20, 5, 180, .87, "065B7743"), (40, 33, 6.5, 200, .87, "065B7744"),
                                   (50, 54, 8.5, 230, .87, "065B7745"), (65, 95, 12, 290, .87, "065B7746"), (80, 140, 16.6, 310, 1.18, "065B7747"), (100, 201, 25, 350, 1.18, "065B7748"), (125, 340, 39, 400, 1.18, "065B7749"),
                                   (150, 526, 61, 480, 1.18, "065B7750"), (200, 870, 109, 600, 1.18, "065B7751")]:
    db.put("filter", dict(DF, model=f"FVF DN{dn}", article=art, name="Фильтр сетчатый чугунный", dn=dn, pn=16, conn="фланцевое", size=f"L={L} мм", mass=mass, ftype="сетчатый", cell=cell, kv=kv), False)
for dn, kv, mass, L, art in [(15, 4.5, .18, 39, "065B8235"), (20, 7.9, .29, 49, "065B8236"), (25, 11.2, .46, 57, "065B8237"), (32, 17, .66, 66, "065B8238"), (40, 24.5, 1.02, 74, "065B8239"), (50, 36, 1.61, 94, "065B8240")]:
    db.put("filter", dict(DF, model=f"FVR DN{dn}", article=art, name="Фильтр сетчатый латунный", dn=dn, pn=25, conn="резьбовое", size=f"L={L} мм", mass=mass, ftype="сетчатый", cell=.5, kv=kv), False)
for dn, kv, mass, art in [(15, 3, 1.25, "149B7004"), (20, 4.5, 1.75, "149B7005"), (25, 8.9, 2.7, "149B7006"), (32, 14, 4.3, "149B7007"), (40, 20, 5.6, "149B7008"), (50, 27, 9.8, "149B7009"), (65, 45, 13.5, "149B7011"),
                          (80, 49, 17.9, "149B7012"), (100, 80, 33.6, "149B7225")]:
    db.put("prv", dict(DF, model=f"10BIS DN{dn}", article=art, name="Регулятор давления «после себя»", dn=dn, mass=mass, kv=kv, pmin=.5, pmax=6), False)
for dn, L, art in [(32, 95, "082X9030"), (40, 95, "082X9031"), (50, 105, "082X9032"), (65, 115, "082X9033"), (80, 135, "082X9034"), (100, 150, "082X9035"), (200, 210, "082X9046")]:
    db.put("flex", dict(DF, model=f"ZKV DN{dn}", article=art, name="Вставка гибкая фланцевая", dn=dn, pn=16, conn="фланцевое", size=f"L={L} мм", t_max=100), False)
for dn, L, mass in [(32, 95, 3.1), (40, 95, 3.5), (50, 105, 4), (65, 115, 5.1), (80, 130, 6.4), (100, 135, 7.3), (125, 170, 9.7), (150, 180, 11.8), (200, 205, 16.9)]:
    db.put("flex", dict(maker="АДЛ", model=f"FC10 DN{dn}", name="Вставка гибкая фланцевая", dn=dn, pn=10, conn="фланцевое", size=f"L={L} мм", mass=mass, t_max=95, source="Каталог гибких вставок",
                        url="https://www.vtkgroup.ru/wp-content/uploads/katalog-vstavki.pdf", date="12.2026"), False)
for v, mass, d, h, g in [(8, 1.55, 200, 311, "3/4"), (12, 2.1, 280, 307, "3/4"), (18, 2.8, 280, 402, "3/4"), (24, 4.25, 280, 504, "3/4"), (35, 5.95, 365, 453, "3/4"), (50, 9.2, 365, 691, "1"), (80, 11.6, 410, 807, "1"),
                         (100, 15.1, 495, 787, "1"), (150, 18.4, 495, 1059, "1"), (200, 32.4, 580, 1120, "1 1/4"), (300, 40.3, 660, 1170, "1 1/4"), (500, 55.5, 780, 1390, "1 1/4"), (750, 130, 800, 1850, "2"), (1000, 165, 800, 2180, "2"),
                         (1500, 240, 960, 2380, "2"), (2000, 375, 1100, 2520, "2")]:
    db.put("tank", dict(maker="Wester", model=f"WAV-{v}", name=f"Бак мембранный для водоснабжения, {v} л", pn=10, conn=f'G {g}"', size=f"D={d}, H={h} мм", mass=mass, v=v, p0=4 if v >= 750 else 1.5,
                        source="Каталог баков Wester, 2015", url="https://podolsk.dn.ru/storage/certificates/wester/baki/baki-wester-2015-katalog.pdf", date="2015"), False)
db.mark_since(old, 2)
db.con.commit()
old = db.con.execute("SELECT MAX(id) FROM equipment").fetchone()[0]

# ---------------------------------------------------------------- выпуск 3: приборы, дренажные насосы, вторые изготовители
fill(db)
db.con.commit()
db.mark_since(old, 3)

# ---------------------------------------------------------------- выпуск 4: двигатели к записям прежних выпусков
motors.fill(db)
db.con.execute(f"PRAGMA user_version = {CATALOG}")
db.con.commit()
print({k: len(db.items(k)) for k in KINDS})
db.con.execute("VACUUM")
