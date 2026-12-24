"""Расчёт объекта: один проход от исходных данных до журнала проверок и модели схемы.

Чистая функция compute(project, norms, db, rules): одинаковые данные дают одинаковый результат.
"""
from __future__ import annotations

from typing import Any

from . import flows as FL
from . import hydraulics as HY
from . import pumps as P
from .equipdb import EquipDB
from .norms import Norms, interp
from .project import ASSUMED, Project
from .result import ERROR, INFO, WARN, Check, FireZone, Option, Position, PumpGroup, Result, Step, Val, ZoneRes
from .rules import RuleError, Rules
from .schema import CONS, FIELDS, FIRE_ZONE, READY_ZONE, SEG, ZONE, fire_by_zones, visible
from .select import ZONE as REC_ZONE
from .select import meter_option, pump_curve, pump_option, statuses
from .units import LS, M3H, M_PER_MPA, elev, fmt, sig

P_ATM = 101325.0
SYS = {"c": "В1", "h": "Т3"}


class Calc:
    def __init__(self, p: Project, norms: Norms, db: EquipDB, rules: Rules):
        self.p, self.d, self.n, self.db, self.rules = p, p.data, norms, db, rules
        self.r = Result()
        norms.used.clear()
        rules.applied.clear()

    # ---------------------------------------------------------------- служебное
    def step(self, *a: Any, **k: Any) -> None:
        self.r.steps.append(Step(*a, **k))

    def check(self, level: str, code: str, title: str, actual: str = "", limit: str = "", ref: str = "", hint: str = "",
              page: str = "") -> None:
        page = "fire" if page == "aupt" else page            # АУПТ — на странице «Пожаротушение»
        self.r.journal.append(Check(level, code, title, actual, limit, ref, hint, page))

    def val(self, key: str, section: str, title: str, fam: str, value: float | None, nd: int = 2) -> float:
        """Рассчитанная величина, которую инженер может заменить вручную."""
        manual = key in self.p.over
        v = self.p.over[key] if manual else value
        self.r.vals.append(Val(key, section, title, fam, v, value, manual, nd))
        return v if v is not None else 0.0

    # ---------------------------------------------------------------- проверка ввода
    def validate(self) -> bool:
        d, bad = self.d, 0

        def miss(code: str, title: str, page: str, hint: str = "Заполните поле.") -> None:
            nonlocal bad
            bad += 1
            self.check(ERROR, code, title, "пусто", "обязательное поле", "ТЗ, раздел 3", hint, page)
        for f in FIELDS.values():
            if not visible(f, d):
                continue
            g, k = f.key.split(".")
            v = d[g][k]
            if v in (None, ""):
                if f.required:
                    miss("in:" + f.key, f"Не заполнено: {f.title}", g)
                continue
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                if (f.lo is not None and v < f.lo) or (f.hi is not None and v > f.hi):
                    bad += 1
                    self.check(ERROR, "in:" + f.key, f"Неверное значение: {f.title}", fmt(v), f"{f.lo} … {f.hi if f.hi is not None else ''}",
                               "", "Проверьте число и единицу.", g)
        ready = d["cons"]["mode"] == "ready"
        if not ready and not d["consumers"]:
            miss("in:consumers", "Не заданы потребители", "cons", "Добавьте строку или переключите на готовые расходы.")
        if not 1 <= len(d["zones"]) <= 4:
            miss("in:zones", "Зон должно быть от 1 до 4", "zones")
        numbers = [z.get("n") for z in d["zones"]]
        if len(set(numbers)) != len(numbers):
            miss("in:zones:dup", "Номера зон повторяются", "zones", "Дайте зонам разные номера.")
        by_zones = fire_by_zones(d)
        if d["fire"]["on"] and d["fire"]["system"] == "aupt" and not d["aupt"]["on"]:
            miss("in:fire.system", "Система совмещена с АУПТ, а АУПТ не задано", "fire", "Включите АУПТ и задайте его расход и напор или выберите другую систему.")
        for i, z in enumerate(d["zones"]):
            has_h = d["gvs"]["scheme"] == "closed"
            for f in ZONE:
                req = f.required or (f.key == "h_h" and has_h and not z.get("segments")) or (f.key == "q_s" and ready)
                if f.key == "h_c" and any(s["sys"] == "c" for s in z.get("segments", [])):
                    req = False
                if f.key in READY_ZONE and not ready or f.key in FIRE_ZONE and not by_zones:
                    continue
                req = req or (f.key in ("z_pk", "h_pk_net") and by_zones)
                if req and z.get(f.key) in (None, ""):
                    miss(f"in:zone{i}:{f.key}", f"Зона {z.get('n') or i + 1}: не заполнено «{f.title}»", "zones")
            for j, s in enumerate(z.get("segments", [])):
                if any(s.get(f.key) in (None, "") for f in SEG if f.required):
                    miss(f"in:zone{i}:seg{j}", f"Зона {z.get('n')}: участок {j + 1} заполнен не полностью", "zones")
        if not ready:
            for i, c in enumerate(d["consumers"]):
                if any(c.get(f.key) in (None, "") for f in CONS if f.required):
                    miss(f"in:cons{i}", f"Потребители, строка {i + 1}: заполнено не всё", "cons")
                elif c["zone"] not in numbers:
                    miss(f"in:cons{i}:zone", f"Потребители, строка {i + 1}: зоны {c['zone']} нет", "cons", "Исправьте номер зоны.")
        for key, m in self.p.meta.items():
            f = FIELDS.get(key)
            if f and m.get("status") == ASSUMED and visible(f, d) and f.kind != "text":
                self.r.x.setdefault("assumptions", []).append(key)
        return bad == 0

    # ---------------------------------------------------------------- 4.1 расходы
    def groups(self, zone: int | None, water: str) -> list[FL.Group]:
        norms = {c["name"]: c for c in self.n.v("consumers")}
        out = []
        for c in self.d["consumers"]:
            if zone is not None and c["zone"] != zone:
                continue
            t = {**norms.get(c["type"], {}), **{k: v for k, v in (c.get("norm") or {}).items() if v is not None}}
            if "qu" not in t:
                self.check(ERROR, f"cons:{c['type']}", f"Нет норм для «{c['type']}»", "", "", "", "Выберите тип из справочника или задайте нормы.", "cons")
                continue
            if water == "tot":
                a = (t["qu"], t["qhr"], t["q0"], t["q0hr"])
            elif water == "hot":
                a = (t["qu_h"], t["qhr_h"], t["q0p"], t["q0hrp"])
            else:
                a = (t["qu"] - t["qu_h"], t["qhr"] - t["qhr_h"], t["q0p"], t["q0hrp"])
            out.append(FL.Group(c["type"], c["u"], c["n"], *a, t["T"]))
        return out

    def flow_set(self, zone: int | None, name: str, detail: bool) -> tuple[FL.Flow, FL.Flow, FL.Flow]:
        tbl = self.n.v("alpha")
        no_hot = self.d["gvs"]["scheme"] == "none"
        res = []
        for water, title in (("tot", "общий"), ("cold", "В1"), ("hot", "Т3")):
            if no_hot and water != "tot":
                res.append(res[0] if water == "cold" else FL.Flow())
                continue
            f = FL.calc(self.groups(zone, water), tbl)
            res.append(f)
            if f.q_s <= 0:
                continue
            ref = self.n.ref("alpha")
            self.step("Расчётные расходы воды", f"{name}: секундный расход, {title}", "q = 5·q₀·α(NP), P = q_hr,u·U / (3600·q₀·N)",
                      f"NP = {sig(f.np_, 4)}; P = {sig(f.p, 3)}; α = {fmt(f.alpha, 3)}; q = 5·{sig(f.q0)}·{fmt(f.alpha, 3)}",
                      f"{fmt(f.q_s / LS, 3)} л/с", ref)
            if detail or water == "tot":
                self.step("Расчётные расходы воды", f"{name}: часовой расход, {title}", "q_hr = 0,005·q₀,hr·α_hr(NP_hr), P_hr = 3600·P·q₀ / q₀,hr",
                          f"NP_hr = {sig(f.np_hr, 4)}; P_hr = {sig(f.p_hr, 3)}; α_hr = {fmt(f.alpha_hr, 3)}; q_hr = 0,005·{sig(f.q0hr, 4)}·{fmt(f.alpha_hr, 3)}",
                          f"{fmt(f.q_hr / M3H)} м³/ч", ref)
            if f.table_b1:
                self.check(WARN, f"b1:{name}:{water}", f"{name}, {title}: P > 0,1 при N ≤ 200", f"P = {sig(max(f.p, f.p_hr))}, N = {fmt(f.n, 0)}", "табл. Б.1",
                           "СП 30.13330.2020, прил. Б", "Табл. Б.1 в справочнике нет. Взято α по табл. Б.2 — расход с запасом. При необходимости замените расход вручную.", "calc")
        return res[0], res[1], res[2]

    def flows(self) -> None:
        d, r = self.d, self.r
        if d["cons"]["mode"] == "ready":
            c = d["cons"]

            def mk(s: float | None, h: float | None, day: float | None) -> FL.Flow:
                return FL.Flow(q_s=s or 0, q_hr=h or 0, q_day=day or 0, q_t=day or 0)
            tot = mk(c["q_s"], c["q_hr"], c["q_day"])
            hot = mk(c["q_s_h"], c["q_hr_h"], c["q_day_h"])
            cold = mk(c["q_s_c"] or c["q_s"], c["q_hr_c"] or c["q_hr"], c["q_day"] - (c["q_day_h"] or 0))
            self.step("Расчётные расходы воды", "Расходы заданы готовыми", "—", "исходные данные", f"{fmt(tot.q_s / LS, 3)} л/с; {fmt(tot.q_hr / M3H)} м³/ч")
        else:
            tot, cold, hot = self.flow_set(None, "Здание", True)
            if tot.q_s <= 0:
                raise Stop
        for f, w, t in ((tot, "tot", "общий"), (cold, "c", "В1"), (hot, "h", "Т3")):
            if w == "h" and d["gvs"]["scheme"] == "none":
                continue
            sec = "Расходы здания"
            f.q_day = self.val(f"q_day_{w}", sec, f"Сутки, {t}", "flow_d", f.q_day)
            f.q_hr = self.val(f"q_hr_{w}", sec, f"Час, {t}", "flow_h", f.q_hr)
            f.q_s = self.val(f"q_s_{w}", sec, f"Секунда, {t}", "flow_s", f.q_s, 3)
        r.flows = {"tot": tot, "cold": cold, "hot": hot}
        closed = d["gvs"]["scheme"] != "open"
        x = r.x
        x["q_in"] = tot.q_s if closed else cold.q_s                 # через ввод холодной воды
        x["q_in_hr"] = tot.q_hr if closed else cold.q_hr
        x["q_in_t"] = tot.q_t if closed else cold.q_t
        base = tot if closed else cold
        qmin = d["cons"]["q_hr_min"]
        if qmin is None:
            qmin, kmax, k = FL.min_hour(base, self.n.v("kmin"))
            self.step("Расчётные расходы воды", "Минимальный часовой расход", "q_hr,min = q_T·K_min, K_max = q_hr / q_T",
                      f"K_max = {fmt(kmax)}; K_min = {fmt(k, 3)}; q_T = {fmt(base.q_t / M3H, 3)} м³/ч", f"{fmt(qmin / M3H, 3)} м³/ч", self.n.ref("kmin"))
        x["q_min"] = self.val("q_min", "Расходы здания", "Минимальный часовой", "flow_h", qmin, 3)
        if d["tu"]["q_day"] and tot.q_day > d["tu"]["q_day"] * 1.0001:
            self.check(ERROR, "tu:day", "Суточный расход превышает разрешённый по ТУ", fmt(tot.q_day * 86400) + " м³/сут", fmt(d["tu"]["q_day"] * 86400) + " м³/сут",
                       f"ТУ № {d['tu']['number']}", "Проверьте число потребителей или запросите изменение ТУ.", "cons")
        if d["tu"]["q_hr"] and tot.q_hr > d["tu"]["q_hr"] * 1.0001:
            self.check(ERROR, "tu:hr", "Часовой расход превышает разрешённый по ТУ", fmt(tot.q_hr / M3H) + " м³/ч", fmt(d["tu"]["q_hr"] / M3H) + " м³/ч",
                       f"ТУ № {d['tu']['number']}", "Проверьте число потребителей или запросите изменение ТУ.", "cons")
        for i, z in enumerate(d["zones"]):
            nm = f"Зона {z['n']}"
            if d["cons"]["mode"] == "ready":
                t = FL.Flow(q_s=z["q_s"] or 0, q_hr=z["q_hr"] or 0)
                c_, h_ = FL.Flow(q_s=z["q_s_c"] or z["q_s"] or 0), FL.Flow(q_s=z["q_s_h"] or 0)
            else:
                t, c_, h_ = self.flow_set(z["n"], nm, False) if len(d["zones"]) > 1 else (tot, cold, hot)
                if t.q_s <= 0:
                    self.check(ERROR, f"zone{i}:noflow", f"{nm}: нет потребителей", "0 л/с", "> 0", "", "Укажите потребителей этой зоны.", "cons")
            zr = ZoneRes(i, z["n"], z["floors"], t, c_, h_, com=z.get("use") == "com")
            zr.q = self.val(f"zone{i}:q", nm, "Расчётный расход питания", "flow_s", t.q_s if closed else c_.q_s, 3)
            zr.q_hr = t.q_hr if closed else c_.q_hr
            r.zones.append(zr)

    # ---------------------------------------------------------------- пожар
    def fire_flow(self) -> None:
        d, x, f = self.d, self.r.x, self.d["fire"]
        x["q_pk"] = x["q_fire"] = 0.0
        floors, h = d["bld"]["floors"], d["bld"]["height"] or d["bld"]["floors"] * d["bld"]["floor_h"]
        x["jets_norm"] = jets_by_norm(self.n.v("jets"), d["bld"]["fclass"], floors, d["bld"]["area"], bool(d["bld"]["corridor"]))
        qn = self.n.v("jet_flow") * LS
        if f["on"]:
            tbl = self.n.v("pk_table").get(f"{f['dn']}/{f['nozzle']}", [])
            row = next((t for t in tbl if t[0] >= f["jet_h"] - 1e-9), None)
            if row is None:
                self.check(ERROR, "fire:table", "Нет строки табл. 7.3 для такого ПК", f"DN {f['dn']}, ствол {f['nozzle']} мм, струя {fmt(f['jet_h'], 0)} м", "", self.n.ref("pk_table"),
                           "Измените наконечник, DN или высоту струи.", "fire")
                x["h_pk"] = 0.0
            else:
                p_mpa = row[2 + (10, 15, 20).index(f["hose"])]
                x["h_pk"] = self.val("h_pk", "Пожаротушение", "Напор у диктующего ПК", "head", p_mpa * M_PER_MPA)
                x["q_jet_table"] = row[1] * LS
                self.step("Внутренний противопожарный водопровод", "Напор у пожарного крана", "по таблице: DN, наконечник, рукав, высота струи",
                          f"DN {f['dn']}; {f['nozzle']} мм; {f['hose']} м; {fmt(row[0], 0)} м → {fmt(p_mpa, 3)} МПа, {fmt(row[1], 1)} л/с", f"{fmt(x['h_pk'])} м", self.n.ref("pk_table"))
                if f["q_jet"] < row[1] * LS - 1e-9:
                    self.check(ERROR, "fire:qjet", "Расход струи меньше табличного для выбранного ПК", fmt(f["q_jet"] / LS) + " л/с", fmt(row[1], 1) + " л/с", self.n.ref("pk_table"), "Увеличьте расход струи.", "fire")
            x["q_pk"] = f["jets"] * f["q_jet"]
            self.step("Внутренний противопожарный водопровод", "Расход на ВПВ", "q = n·q_стр", f"{f['jets']}·{fmt(f['q_jet'] / LS, 1)}", f"{fmt(x['q_pk'] / LS, 1)} л/с", self.n.ref("jets"))
            need = x["jets_norm"]
            if need and f["jets"] < need:
                self.check(ERROR, "fire:jets", "Число струй меньше нормы", str(f["jets"]), str(need), self.n.ref("jets"), "Исправьте число струй или класс здания.", "fire")
            if f["q_jet"] < qn - 1e-9:
                self.check(ERROR, "fire:qmin", "Расход струи меньше минимального", fmt(f["q_jet"] / LS) + " л/с", fmt(qn / LS, 1) + " л/с", self.n.ref("jet_flow"), "", "fire")
            if not f["confirmed"]:
                self.check(WARN, "fire:confirm", "Число струй и расход ВПВ не подтверждены", f"{f['jets']} × {fmt(f['q_jet'] / LS, 1)} л/с",
                           f"по табл. 7.1: {need} × {fmt(qn / LS, 1)}" if need else "по табл. 7.1 ВПВ не требуется или строки нет", self.n.ref("jets"), "Проверьте и поставьте отметку «подтверждены инженером».", "fire")
        elif x["jets_norm"]:
            self.check(WARN, "fire:absent", "По табл. 7.1 требуется ВПВ, в проекте его нет", "нет", f"{x['jets_norm']} струи", self.n.ref("jets"), "Включите ВПВ или поясните решение.", "fire")
        x["h_fire_tech"] = h
        x["q_fire"] = x["q_pk"] + ((d["aupt"]["q"] or 0) if d["aupt"]["on"] else 0)

    # ---------------------------------------------------------------- ввод, счётчик, водоподготовка
    def pipes(self, mat: str) -> list[HY.Pipe]:
        return [HY.pipe_from(r) for r in self.db.items("pipe") if r["mat"] == mat]

    def pick(self, mat: str, q: float, v: float, where: str, dn_min: float = 0) -> HY.Pipe:
        ps = self.pipes(mat)
        if not ps:
            self.check(ERROR, "pipe:none:" + mat, f"В базе нет сортамента «{mat}»", "", "", "", "Добавьте трубы в базу.", "db")
            raise Stop
        got = HY.choose(ps, q, v, dn_min)
        if got is None:
            got = max(ps, key=lambda a: a.d)
            self.check(WARN, "pipe:v:" + where, f"{where}: сортамента не хватает по скорости", fmt(HY.velocity(q, got.d)) + " м/с", fmt(v) + " м/с", "", "Выберите другой материал.", "ps")
        return got

    def node(self) -> None:
        d, x, i = self.d, self.r.x, self.d["inlet"]
        tc = d["gvs"]["t_cold"] or 5.0
        q, qf = x["q_in"], x["q_fire"]
        n_in = int(i["count"])
        v1, vf = self.n.v("v_inlet"), self.n.v("v_fire")
        if i["dn"]:
            pp = [a for a in self.pipes(i["mat"]) if a.dn == i["dn"]]
            if not pp:
                self.check(ERROR, "inlet:dn", f"Нет DN {i['dn']} в сортаменте «{i['mat']}»", "", "", "", "Выберите другой DN или материал.", "inlet")
                raise Stop
            pipe = pp[-1]
        else:
            a = self.pick(i["mat"], q, v1, "Ввод", 50)
            b = self.pick(i["mat"], q + qf, vf, "Ввод при пожаре", 50)
            pipe = max(a, b, key=lambda t: t.d)
        x["inlet_pipe"] = pipe
        self.speed_check("Ввод", pipe, q, v1)
        if qf:
            self.speed_check("Ввод при пожаре", pipe, q + qf, vf)
        dh = HY.loss(pipe, q, i["length"], share=i["local"] or 0, t=tc)
        dhf = HY.loss(pipe, q + qf, i["length"], share=i["local"] or 0, t=tc)
        for t, qq, res in (("", q, dh), (" при пожаре", q + qf, dhf)):
            if t and not qf:
                continue
            self.step("Ввод и водомерный узел", f"Потери во вводе{t}", "Δh = λ·L/d·v²/2g·(1 + k_м)",
                      f"{pipe.title}; q = {fmt(qq / LS, 3)} л/с; v = {fmt(HY.velocity(qq, pipe.d))} м/с; λ = {fmt(HY.friction(pipe, qq, tc), 4)}; L = {fmt(i['length'], 1)} м; k_м = {fmt(i['local'] or 0)}",
                      f"{fmt(res)} м", "СП 40-102-2000" if pipe.method == "polymer" else "формула Альтшуля",
                      "При двух вводах каждый рассчитан на 100 % расхода (СП 30, п. 8.23)." if n_in == 2 else "")
        x["dh_in"] = self.val("dh_in", "Ввод и водомерный узел", "Потери во вводе", "head", dh)
        x["dh_in_f"] = self.val("dh_in_f", "Ввод и водомерный узел", "Потери во вводе при пожаре", "head", dhf) if qf else 0.0
        # счётчик
        lim = {"vane": self.n.v("meter_loss_vane"), "turbine": self.n.v("meter_loss_turbine"), "vane_fire": self.n.v("meter_fire_vane"), "turbine_fire": self.n.v("meter_fire_turbine")}
        pos = Position("meter", "meter", "Счётчик воды на вводе", {"q_avg": x["q_in_t"], "q_max": q, "q_fire": q + qf, "q_min": x["q_min"]})
        pref = d["pref"]["meter"]
        opts = [meter_option(rec, x["q_in_t"], q, qf, x["q_min"], lim) for rec in self.db.items("meter")]
        chosen = self.finish(pos, opts, lambda rec: meter_option(rec, x["q_in_t"], q, qf, x["q_min"], lim), pref)
        if chosen is None:
            self.check(ERROR, "meter:none", "В базе нет подходящего счётчика", f"q = {fmt(q / LS, 2)} л/с", "", "ТЗ, п. 4.3", "Добавьте счётчики в базу или посмотрите причины отклонения.", "select")
            raise Stop
        m = chosen.metrics
        ref = self.n.ref("meter_loss_vane" if chosen.rec["mtype"] == "vane" else "meter_loss_turbine")
        reff = self.n.ref("meter_fire_vane" if chosen.rec["mtype"] == "vane" else "meter_fire_turbine")
        self.step("Ввод и водомерный узел", f"Потери в счётчике {chosen.rec['model']}", "Δh_сч = S·q²", f"{sig(chosen.rec['s'])}·{fmt(q / LS, 3)}²", f"{fmt(m['dh'])} м (предел {fmt(m['lim'], 1)} м)", ref, f"S: {chosen.rec.get('s_note', '')}")
        if qf:
            self.step("Ввод и водомерный узел", "Потери в счётчике при пожаре", "Δh_сч = S·q²", f"{sig(chosen.rec['s'])}·{fmt((q + qf) / LS, 3)}²", f"{fmt(m['dh_fire'])} м (предел {fmt(m['lim_fire'], 1)} м)", reff)
        if not chosen.ok:
            self.check(WARN, "meter:bad", "Выбранный счётчик не проходит по расчёту", "; ".join(chosen.reasons), "", ref, "Выберите другой счётчик.", "select")
        if m["blind"]:
            self.check(WARN, "meter:thr", "Минимальный расход ниже порога чувствительности счётчика", fmt(x["q_min"] / M3H, 3) + " м³/ч", fmt(m["thr"], 3) + " м³/ч", "ТЗ, п. 4.3", "Возьмите меньший DN или комбинированный счётчик.", "select")
        elif m["low"]:
            self.check(WARN, "meter:qmin", "Минимальный расход ниже Qmin счётчика", fmt(x["q_min"] / M3H, 3) + " м³/ч", fmt(chosen.rec["qmin"], 3) + " м³/ч", "СП 30.13330.2020, п. 12.16 в", "Возьмите меньший DN или комбинированный счётчик (п. 12.17).", "select")
        x["meter"] = chosen.rec
        # правила обводной линии: при пожаре поток идёт мимо счётчика
        names = {"n_inlets": n_in, "q_fire": qf, "meter_fire_loss": m["dh_fire"] if m["fire_ok"] else max(m["dh_fire"], m["lim_fire"] + 1e-6), "meter_fire_limit": m["lim_fire"],
                 "bypass_one_inlet": self.n.v("bypass_one_inlet"), "fire": bool(d["fire"]["on"]), "aupt": bool(d["aupt"]["on"]), "wt": bool(d["wt"]["on"]), "gvs": d["gvs"]["scheme"], "pit": bool(d["room"]["pit"]),
                 "fire_system": d["fire"]["system"], "n_pk": d["fire"]["n_pk"] or 0, "q_vpv": x["q_pk"] / LS, "pk_two_lines": self.n.v("pk_two_lines") if d["fire"]["on"] else 0, "heads_q": self.n.v("heads_q") if d["fire"]["on"] else 0}
        x["common_meter"] = n_in == 2 and i["node"] == "common"
        x["bypass_electro"] = self.rules.on("bypass_electro", names, "водомерный узел")
        x["bypass"] = self.rules.on("bypass", names, "водомерный узел") or x["bypass_electro"] or x["common_meter"]      # при общем счётчике обводные — сами линии вводов
        x["jumper"] = self.rules.on("jumper", names, "вводы")
        x["names"] = names
        if qf and not m["fire_ok"]:
            if x["bypass_electro"]:
                self.check(INFO, "meter:electro", "Потери в счётчике при пожаре выше предела — поставлена обводная линия с электрозатвором", fmt(m["dh_fire"]) + " м", fmt(m["lim_fire"], 1) + " м", reff)
            else:
                self.check(WARN, "meter:fire", "Потери в счётчике при пожаре выше предела", fmt(m["dh_fire"]) + " м", fmt(m["lim_fire"], 1) + " м", reff, "Включите правило электрозатвора.", "rules")
        x["dh_m"] = self.val("dh_m", "Ввод и водомерный узел", "Потери в счётчике", "head", m["dh"])
        x["dh_m_f"] = self.val("dh_m_f", "Ввод и водомерный узел", "Потери в счётчике при пожаре", "head", 0.0 if x["bypass_electro"] else m["dh_fire"]) if qf else 0.0
        x["dh_node"] = i["h_node"] or 0.0
        x["dh_wt"] = 0.0
        if self.rules.on("wt", names, "водоподготовка"):
            w = d["wt"]
            x["dh_wt"] = w["dh"]
            if w["q"] < x["q_in_hr"]:
                self.check(WARN, "wt:q", "Производительность водоподготовки меньше часового расхода", fmt(w["q"] / M3H) + " м³/ч", fmt(x["q_in_hr"] / M3H) + " м³/ч", "ТЗ, раздел 5", "Увеличьте производительность или предусмотрите ёмкость.", "wt")
        x["wt"] = bool(d["wt"]["on"])
        self.sub_meters(lim)

    def sub_meters(self, lim: dict[str, float]) -> None:
        """Счётчики зон со своим узлом учёта и счётчики на подпитке ГВС, если их марку даёт этот раздел."""
        d = self.d
        for zr, z in zip(self.r.zones, d["zones"], strict=True):
            code = "В1" if len(d["zones"]) == 1 else f"В1.{zr.n}"
            jobs = []
            if z.get("meter"):
                jobs.append(("wm", f"Счётчик узла учёта {code}", zr.tot if d["gvs"]["scheme"] != "open" else zr.cold, zr.q, "dh_own"))
            if d["gvs"]["scheme"] == "closed" and d["gvs"]["meter"] == "pick" and zr.hot.q_s:
                jobs.append(("gm", f"Счётчик на подпитке ГВС {code}", zr.hot, zr.hot.q_s, "dh_gvs"))
            for k, title, fl, q, attr in jobs:
                key = f"zone{zr.idx}.{k}"
                q_t = fl.q_t or fl.q_hr / 2                             # готовые расходы: среднечасового нет, берём половину наибольшего
                q_min = q_t * 0.1
                pos = Position(key, "meter", title, {"q_avg": q_t, "q_max": q, "q_fire": q, "q_min": q_min})
                ch = self.finish(pos, [meter_option(rec, q_t, q, 0.0, q_min, lim) for rec in self.db.items("meter")], lambda rec, a=q_t, b=q, c=q_min: meter_option(rec, a, b, 0.0, c, lim), d["pref"]["meter"])
                if ch is None:
                    self.check(WARN, key + ":none", f"{title}: в базе нет подходящего", f"q = {fmt(q / LS, 2)} л/с", "", "ТЗ, п. 4.3", "Добавьте счётчики в базу.", "select")
                    continue
                dh = self.val(f"{key}:dh", "Ввод и водомерный узел", f"{title}: потери", "head", ch.metrics["dh"])
                setattr(zr, attr, dh)
                self.step("Ввод и водомерный узел", f"{title}: потери, {ch.rec['model']}", "Δh_сч = S·q²", f"{sig(ch.rec['s'])}·{fmt(q / LS, 3)}²", f"{fmt(dh)} м (предел {fmt(ch.metrics['lim'], 1)} м)", self.n.ref("meter_loss_vane"))
                if not ch.ok:
                    self.check(WARN, key + ":bad", f"{title}: выбранный счётчик не проходит", "; ".join(ch.reasons), "", "", "Выберите другой счётчик.", "select")

    def speed_check(self, where: str, pipe: HY.Pipe, q: float, vmax: float) -> None:
        v, lo = HY.velocity(q, pipe.d), self.n.v("v_min")
        if v > vmax * 1.0001 or v < lo:
            self.check(WARN, "v:" + where, f"{where}: скорость вне пределов", fmt(v) + " м/с", f"{fmt(lo)}…{fmt(vmax)} м/с", self.n.ref("v_inlet"), "Измените диаметр.", "inlet")

    def finish(self, pos: Position, opts: list[Option], again: Any, pref: str) -> Option | None:
        """Сортирует варианты, ставит выбранный: сначала выбор инженера, иначе лучший по правилу."""
        opts.sort(key=lambda o: (not o.ok, o.rec["maker"] != pref if pref else False, o.rank))
        pos.options = opts
        mine = self.p.selection.get(pos.key)
        if mine:
            pos.chosen, pos.by_user = again(mine), True
        else:
            pos.chosen = next((o for o in opts if o.ok and not o.rank[0]), None) or next((o for o in opts if o.ok), None)
        self.r.positions[pos.key] = pos
        ch = pos.chosen
        if ch and not ch.rec.get("verified"):
            self.r.x.setdefault("unverified_equipment", []).append(f"{ch.rec['maker']} {ch.rec['model']}")
        return ch

    # ---------------------------------------------------------------- 4.4 напоры зон
    def net_loss(self, z: dict, s: str) -> float:
        segs = [a for a in z.get("segments", []) if a["sys"] == s]
        if not segs:
            return float(z["h_c" if s == "c" else "h_h"] or 0)
        total = 0.0
        t = (self.d["gvs"]["t_hot"] if s == "h" else self.d["gvs"]["t_cold"]) or 5.0
        for k, a in enumerate(segs, 1):
            pp = [q for q in self.pipes(a["mat"]) if q.dn == a["dn"]]
            if not pp:
                self.check(ERROR, f"seg:{z['n']}:{s}:{k}", f"Зона {z['n']}, участок {k}: нет DN {a['dn']} «{a['mat']}»", "", "", "", "Исправьте DN или добавьте трубу в базу.", "zones")
                continue
            h = HY.loss(pp[-1], a["q"], a["l"], zeta=a["zeta"] or 0, t=t)
            total += h
            self.step("Требуемые напоры", f"Зона {z['n']}, {SYS[s]}, участок {k}", "Δh = (λ·L/d + Σζ)·v²/2g",
                      f"{pp[-1].title}; q = {fmt(a['q'] / LS, 3)} л/с; v = {fmt(HY.velocity(a['q'], pp[-1].d))} м/с; L = {fmt(a['l'], 1)} м; Σζ = {fmt(a['zeta'] or 0, 1)}", f"{fmt(h, 3)} м")
            self.speed_check(f"Зона {z['n']}, участок {k}", pp[-1], a["q"], self.n.v("v_pressure"))
        return total

    def heads(self) -> None:
        d, x, r = self.d, self.r.x, self.r
        tu, ps = d["tu"], d["ps"]
        z_axis = d["bld"]["z_pump"] + (ps["axis"] or 0)
        x["z_axis"] = z_axis
        up = x["dh_in"] + x["dh_m"] + x["dh_node"] + x["dh_wt"]
        x["h_in_min"] = tu["h_gar"] - (z_axis - tu["z_ref"]) - up
        hmax = tu["h_max"] if tu["h_max"] is not None else tu["h_gar"]
        x["h_net_max"] = hmax
        x["h_in_max"] = hmax - (z_axis - tu["z_ref"])
        if tu["h_max"] is None:
            self.check(INFO, "tu:hmax", "Максимальный напор в сети не задан — принят равным гарантированному", fmt(tu["h_gar"], 1) + " м", "", "", "Запросите максимальный напор у водоканала.", "tu")
        if tu["h_gar_fire"] > tu["h_gar"]:
            self.check(WARN, "tu:hfire", "Напор при пожаре больше хозяйственно-питьевого", fmt(tu["h_gar_fire"], 1) + " м", fmt(tu["h_gar"], 1) + " м", "", "Проверьте ТУ.", "tu")
        closed = d["gvs"]["scheme"] == "closed"
        # первый проход: какие зоны требуют насосов
        for zr, z in zip(r.zones, d["zones"], strict=True):
            zr.z_dev, zr.h_free, zr.reserve = z["z"], z["h_free"], z["reserve"]
            nm = f"Зона {z['n']}"
            zr.h_net = self.net_loss(z, "c")
            hint = ps["h_int"] or 0
            common = up + hint + zr.dh_own
            zr.dh_common = common
            geo = z["z"] - tu["z_ref"]
            txt = f"({elev(z['z'])} − ({elev(tu['z_ref'])})) + {fmt(x['dh_in'])} + {fmt(x['dh_m'] + zr.dh_own)} + {fmt(x['dh_wt'])} + {{to}} + {fmt(hint + x['dh_node'])} + {{net}} + {fmt(z['h_free'], 1)}"
            f = "H_тр = (z_пр − z_ТУ) + Δh_ввод + Δh_сч + Δh_вп + Δh_то + Δh_обв + Δh_сеть + H_св"
            zr.h_c = self.val(f"zone{zr.idx}:h_c", nm, "Требуемый напор, В1", "head", geo + common + zr.h_net + z["h_free"])
            self.step("Требуемые напоры", f"{nm}: требуемый напор, В1", f, txt.format(to="0", net=fmt(zr.h_net)), f"{fmt(zr.h_c)} м", self.n.ref("h_free"))
            zr.h_req, zr.lead = zr.h_c, "В1"
            if closed:
                net = self.net_loss(z, "h")
                zr.h_t = self.val(f"zone{zr.idx}:h_t", nm, "Требуемый напор, Т3", "head", geo + common + d["gvs"]["dh_hx"] + zr.dh_gvs + net + z["h_free"])
                self.step("Требуемые напоры", f"{nm}: требуемый напор, Т3", f, txt.format(to=fmt(d["gvs"]["dh_hx"] + zr.dh_gvs), net=fmt(net)), f"{fmt(zr.h_t)} м", self.n.ref("h_free"))
                if zr.h_t > zr.h_c:
                    zr.h_req, zr.lead, zr.h_net = zr.h_t, "Т3", net + d["gvs"]["dh_hx"] + zr.dh_gvs
            if z["h_free"] < self.n.v("h_free") - 1e-9:
                self.check(WARN, f"zone{zr.idx}:hfree", f"{nm}: свободный напор меньше нормы", fmt(z["h_free"], 1) + " м", fmt(self.n.v("h_free"), 1) + " м", self.n.ref("h_free"), "Обоснуйте паспортами приборов.", "zones")
            zn = {**x["names"], "supply": z["supply"], "h_req": zr.h_req, "h_gar": tu["h_gar"]}
            zr.pumped = self.rules.on("zone_pumps", zn, nm.lower())
        # напор при пожаре
        self.fire_heads()
        any_pumps = any(z.pumped for z in r.zones)
        nn = {**x["names"], "pumps": any_pumps, "direct_ban": bool(tu["direct_ban"]), "h_in_min": x["h_in_min"], "h_reservoir": self.n.v("h_reservoir"), "h_in_max": x["h_in_max"], "h_max_device": self.n.v("h_max_device")}
        x["reservoir"] = self.rules.on("reservoir", nn, "насосная")
        x["prv_main"] = not x["reservoir"] and self.rules.on("prv_main", nn, "после водомерного узла")
        if x["prv_main"]:
            x["h_in_max"] = min(x["h_in_max"], self.n.v("h_max_device"))
            x["h_net_max"] = x["h_in_max"] + (z_axis - tu["z_ref"])
        if any_pumps and not x["reservoir"]:
            lim = self.n.v("h_net_min")
            if x["h_in_min"] < lim:
                self.check(WARN, "net:rest", "Остаточный напор перед насосами ниже предела", fmt(x["h_in_min"], 1) + " м", fmt(lim, 1) + " м", self.n.ref("h_net_min"), "Согласуйте с водоканалом или предусмотрите резервуар.", "tu")
        if tu["h_max"] is not None and any_pumps and tu["h_max"] - tu["h_gar"] > self.n.v("h_vfd") and ps["control"] != "vfd":
            self.check(WARN, "ps:vfd", "Колебания напора в сети требуют частотного регулирования", fmt(tu["h_max"] - tu["h_gar"], 1) + " м", fmt(self.n.v("h_vfd"), 0) + " м", self.n.ref("h_vfd"), "Выберите частотное регулирование.", "ps")
        for zr in r.zones:
            if not zr.pumped:
                self.step("Насосные установки", f"Зона {zr.n}: насосы не нужны", "H_нас = H_тр − H_гар", f"{fmt(zr.h_req)} − {fmt(tu['h_gar'], 1)}", f"{fmt(zr.h_req - tu['h_gar'])} м")
                lvl = ERROR if zr.h_req > tu["h_gar"] else INFO
                self.check(lvl, f"zone{zr.idx}:nopump", f"Зона {zr.n}: насосы не нужны" if lvl == INFO else f"Зона {zr.n}: напора сети не хватает, а насосы отключены", f"H_тр = {fmt(zr.h_req, 1)} м", f"H_гар = {fmt(tu['h_gar'], 1)} м", "ТЗ, п. 4.4",
                           "" if lvl == INFO else "Поставьте питание «по расчёту» или «насосы».", "zones")
                continue
            self.pump_zone(zr)
        self.fire_pumps()

    def fire_heads(self) -> None:
        """Требуемый напор ВПВ: для здания или для каждой зоны, если у зон свои пожарные насосы."""
        d, x, tu, ps = self.d, self.r.x, self.d["tu"], self.d["ps"]
        x.update(fire_pumped=False, fire_zones=[], fire_lines=1, fire_heads=0, fire_test=False)
        fr = d["fire"]
        if not fr["on"]:
            return
        if fire_by_zones(d):
            fz = [FireZone(f"fire{i}", f"В2.{z['n']}", f"зона {z['n']}", z["z_pk"], z["z_pk_low"], z["h_pk_net"]) for i, z in enumerate(d["zones"])]
        else:
            fz = [FireZone("fire", "В2", "", fr["z_pk"], fr["z_low"], fr["h_net"])]
        x["fire_zones"] = fz
        lost = x["dh_in_f"] + x["dh_m_f"] + x["dh_node"] + (ps["h_int"] or 0)
        for f in fz:
            sfx = "" if f.key == "fire" else ":" + f.key
            f.h_req = self.val("h_fire" + sfx, "Пожаротушение", f"Требуемый напор {f.code}", "head", (f.z_pk - tu["z_ref"]) + lost + f.h_net + x["h_pk"])
            self.step("Требуемые напоры", f"{f.code}: требуемый напор при пожаре", "H_тр = (z_ПК − z_ТУ) + Δh_ввод + Δh_сч + Δh_обв + Δh_сеть + H_ПК",
                      f"({elev(f.z_pk)} − ({elev(tu['z_ref'])})) + {fmt(x['dh_in_f'])} + {fmt(x['dh_m_f'])} + {fmt(x['dh_node'] + (ps['h_int'] or 0))} + {fmt(f.h_net)} + {fmt(x['h_pk'])}",
                      f"{fmt(f.h_req)} м", self.n.ref("pk_table"), "Водоподготовка при пожаре не учтена: поток идёт по её обводной линии." if x["wt"] else "")
            if fr["system"] == "aupt":
                ha = d["aupt"]["h"] + (x["z_axis"] - tu["z_ref"]) + lost
                self.step("Требуемые напоры", f"{f.code}: напор для АУПТ", "H = H_АУПТ + (z_нас − z_ТУ) + Δh_ввод + Δh_сч + Δh_обв", f"{fmt(d['aupt']['h'], 1)} + ({elev(x['z_axis'])} − ({elev(tu['z_ref'])})) + {fmt(lost)}", f"{fmt(ha)} м", "СП 10.13130.2020, п. 6.1.22",
                          "Для совмещённой системы берётся больший из двух напоров.")
                f.h_req = max(f.h_req, ha)
            f.pumped = f.h_req > tu["h_gar_fire"]
        x["h_fire"] = max(f.h_req for f in fz)
        x["fire_pumped"] = any(f.pumped for f in fz)
        if x["wt"] and not d["wt"]["bypass"]:
            self.check(ERROR, "fire:wt", "Пожарный расход идёт через водоподготовку без обводной линии", "нет обводной", "обводная линия", "ТЗ, п. 6.2", "Включите обводную линию водоподготовки.", "wt")
        self.fire_equipment()

    def fire_equipment(self) -> None:
        """Состав пожарной насосной: по норме или как решил инженер. Отступление от нормы — предупреждение."""
        x, fr, nm = self.r.x, self.d["fire"], self.r.x["names"]
        two = self.rules.on("fire_two_lines", nm, "пожарная насосная")
        x["fire_lines"] = (2 if two else 1) if fr["lines"] == "auto" else int(fr["lines"])
        if two and x["fire_lines"] < 2:
            self.check(WARN, "fire:lines", "К пожарным насосам один трубопровод", f"кранов: {fr['n_pk'] or 'не задано'}", f"два при {fmt(self.n.v('pk_two_lines'), 0)} и более", self.n.ref("pk_two_lines"), "Поставьте «по норме» или поясните решение.", "fire")
        if not fr["n_pk"]:
            self.check(INFO, "fire:npk", "Число пожарных кранов не задано — трубопроводы приняты как для 12 и более", "", "", self.n.ref("pk_two_lines"), "Впишите число кранов.", "fire")
        elif fr["n_pk"] >= self.n.v("pk_two_lines") and int(self.d["inlet"]["count"]) < 2:
            self.check(WARN, "fire:inlets", "При таком числе пожарных кранов нужны два ввода и кольцевая сеть", f"кранов {fr['n_pk']}, вводов 1", f"два ввода при {fmt(self.n.v('pk_two_lines'), 0)} и более", self.n.ref("pk_two_lines"), "Поставьте два ввода или поясните решение.", "inlet")
        need = self.rules.on("fire_heads", nm, "пожарная насосная")
        q = x["q_fire"] if fr["system"] == "aupt" else x["q_pk"]
        n = max(2, -int(-q / LS // self.n.v("heads_q_one")))
        x["fire_heads"] = n if fr["heads"] else 0
        if need and not x["fire_heads"]:
            self.check(WARN, "fire:heads", "Нет патрубков для пожарных машин", f"расход {fmt(q / LS, 1)} л/с", f"не менее двух при расходе больше {fmt(self.n.v('heads_q'), 0)} л/с", self.n.ref("heads_q"), "Поставьте галочку «Патрубки ГМ-80» или поясните решение.", "fire")
        x["fire_test"] = self.rules.on("fire_test", nm, "пожарная насосная")

    def base_head(self, h_gar: float) -> tuple[float, float]:
        """(напор источника, отметка его привязки): сеть или резервуар с разрывом струи."""
        x, d = self.r.x, self.d
        if x["reservoir"]:
            return 0.0, x["z_axis"] + (d["ps"]["tank_level"] or 0)
        return h_gar, d["tu"]["z_ref"]

    def pump_zone(self, zr: ZoneRes) -> None:
        d, x, tu = self.d, self.r.x, self.d["tu"]
        nm = f"Зона {zr.n}"
        gar, z0 = self.base_head(tu["h_gar"])
        up = (x["dh_in"] + x["dh_m"] + x["dh_node"] + x["dh_wt"]) if x["reservoir"] else 0.0
        need = zr.h_req - up - (z0 - tu["z_ref"])          # тот же H_тр, но от источника
        h = self.val(f"zone{zr.idx}:h_pump", nm, "Напор насосов", "head", need - gar + zr.reserve)
        zr.h_pump = h
        if x["reservoir"]:
            self.step("Насосные установки", f"{nm}: напор насосов от резервуара", "H_нас = H_тр − Δh_до − (z_ур − z_ТУ) + H_зап",
                      f"{fmt(zr.h_req)} − {fmt(up)} − ({elev(z0)} − ({elev(tu['z_ref'])})) + {fmt(zr.reserve, 1)}", f"{fmt(h)} м", "ТЗ, п. 4.4")
        else:
            self.step("Насосные установки", f"{nm}: напор насосов (ведущая система {zr.lead})", "H_нас = H_тр − H_гар + H_зап", f"{fmt(zr.h_req)} − {fmt(gar, 1)} + {fmt(zr.reserve, 1)}", f"{fmt(h)} м", "ТЗ, п. 4.4")
        if h <= 0:
            self.check(WARN, f"zone{zr.idx}:zero", f"{nm}: расчётный напор насосов не положительный", fmt(h) + " м", "> 0", "", "Поставьте питание «по расчёту».", "zones")
            h = 0.1
        self.reserve_check(f"zone{zr.idx}", nm, zr.reserve, h, "zones")
        code = "В1" if len(d["zones"]) == 1 else f"В1.{zr.n}"
        dyn = zr.h_net + zr.dh_common
        g = PumpGroup(f"zone{zr.idx}", code, f"Насосная установка хоз.-питьевая {code}", zr.q, h, d["ps"]["n_work"], d["ps"]["n_res"], P.System(h - dyn, dyn / zr.q ** 2), d["ps"]["control"] == "vfd", t=d["gvs"]["t_cold"] or 5)
        zr.group, zr.pos = g, self.pump_group(g, h_gar=tu["h_gar"], q_other=x["q_in"])
        if d["ps"]["n_res"] < self.n.v("pump_reserve_hh"):
            self.check(ERROR, f"zone{zr.idx}:res", f"{nm}: нет резервного насоса", str(d["ps"]["n_res"]), str(self.n.v("pump_reserve_hh")), self.n.ref("pump_reserve_hh"), "Добавьте резервный насос.", "ps")
        h_in = x["h_in_min"] if not x["reservoir"] else (d["ps"]["tank_level"] or 0)
        h_in_max = x["h_in_max"] if not x["reservoir"] else (d["ps"]["tank_level"] or 0)
        zr.h_out = h_in + h
        zr.h_dead = h_in_max + (g.dead or h)
        self.tank(zr, g, h_in)

    def reserve_check(self, key: str, nm: str, reserve: float | None, h: float, page: str) -> None:
        lim = self.n.v("reserve_max")
        share = (reserve or 0) / h * 100 if h > 0 else 0
        if not reserve or share > lim:
            self.check(WARN, key + ":reserve", f"{nm}: запас по напору " + ("равен нулю" if not reserve else f"больше {fmt(lim, 0)} %"), f"{fmt(reserve or 0, 1)} м ({fmt(share, 0)} %)", f"0…{fmt(lim, 0)} %", "ТЗ, раздел 9", "Обоснуйте запас или измените его.", page)

    # ---------------------------------------------------------------- 4.5, 4.6 насосная группа
    def pump_group(self, g: PumpGroup, h_gar: float, q_other: float) -> Position:
        d, x = self.d, self.r.x
        mat = d["pref"]["mat"]
        fire = g.fire
        vs, vp = (self.n.v("v_fire"),) * 2 if fire else (self.n.v("v_suction"), self.n.v("v_pressure"))
        g.suction, g.pressure = self.pick(mat, g.q, vs, g.title + ", всас"), self.pick(mat, g.q, vp, g.title + ", напор")
        g.branch = self.pick(mat, g.q / g.n_work, vs, g.title + ", ветвь насоса")
        h_top = x["h_in_max"] if not x["reservoir"] else 0.0
        pos = Position(g.key, "pump", g.title, {"q": g.q, "h": g.h, "n_work": g.n_work, "n_res": g.n_res})
        opts = [pump_option(rec, g, h_top) for rec in self.db.items("pump") if rec.get("series") != "RW"]
        ch = self.finish(pos, opts, lambda rec: pump_option(rec, g, h_top), d["pref"]["pump"])
        self.r.groups.append(g)
        eta = d["ps"]["eta"] or self.n.v("eta_pump")
        if ch is None:
            self.check(ERROR, g.key + ":nopump", f"{g.title}: в базе нет подходящего насоса", f"{fmt(g.q / g.n_work / M3H, 1)} м³/ч; {fmt(g.h, 1)} м", "", "ТЗ, раздел 5", "Измените число насосов или пополните базу.", "select")
            g.dead = g.h
            return pos
        curve = pump_curve(ch.rec)
        g.p_motor, g.point, g.ratio = ch.rec.get("n"), ch.metrics.get("point"), ch.metrics.get("ratio")
        if ch.metrics.get("eta"):
            eta = ch.metrics["eta"]
        q1, h1 = (g.point[0] / g.n_work, g.point[1]) if g.point else (g.q / g.n_work, g.h)
        g.p_shaft = P.shaft_power(q1, h1, eta)
        g.dead = P.shutoff(curve) if curve else (ch.rec.get("h") or g.h) * 1.1
        m = f"{g.n_work} раб. + {g.n_res} рез."
        if ch.ok and curve and g.point:
            s = f"H_ст = {fmt(g.system.h_st)} м; k = {sig(g.system.k * LS * LS)} м/(л/с)²; n = {fmt((g.ratio or 1) * 100, 0)} % оборотов" if g.vfd else f"H_ст = {fmt(g.system.h_st)} м; k = {sig(g.system.k * LS * LS)} м/(л/с)²"
            self.step("Насосные установки", f"{g.title}: рабочая точка {ch.rec['model']}, {m}", "H_сети = H_ст + k·q²; q ~ n, H ~ n²" if g.vfd else "H_сети = H_ст + k·q²", s, f"q = {fmt(g.point[0] / M3H, 1)} м³/ч; H = {fmt(g.point[1], 1)} м", "ТЗ, п. 4.5")
        self.step("Насосные установки", f"{g.title}: мощность на валу одного насоса", "N = ρ·g·q·H / (1000·η)", f"1000·9,81·{sig(q1)}·{fmt(h1, 1)} / (1000·{fmt(eta)})", f"{fmt(g.p_shaft / 1000)} кВт, двигатель {fmt(g.p_motor, 2, True)} кВт", "ТЗ, п. 4.5",
                  "" if ch.metrics.get("eta") else "КПД принят по справочнику: в каталоге его нет.")
        if not ch.ok:
            low = any("ниже требуемого" in t or "подача мала" in t for t in ch.reasons)
            self.check(ERROR if low else WARN, g.key + ":bad", f"{g.title}: выбранный {ch.rec['model']} не подходит", "; ".join(ch.reasons), f"{fmt(g.q / g.n_work / M3H, 1)} м³/ч; {fmt(g.h, 1)} м", "ТЗ, раздел 9", "Выберите другой насос.", "select")
        if curve is None:
            self.check(WARN, g.key + ":curve", f"{g.title}: у {ch.rec['model']} в базе нет кривой Q–H", "только номинальная точка", "≥ 5 точек", "ТЗ, раздел 5", "Внесите кривую из каталога или проверьте по графику изготовителя.", "db")
        elif ch.rec.get("approx"):
            self.check(WARN, g.key + ":approx", f"{g.title}: кривая {ch.rec['model']} приближённая", "построена по диапазону паспорта", "таблица или график изготовителя", "ТЗ, раздел 5", "Проверьте рабочую точку в программе подбора изготовителя и внесите кривую в базу.", "select")
        if curve and ch.metrics["zone"] is not None and not REC_ZONE[0] <= ch.metrics["zone"] <= REC_ZONE[1]:
            self.check(WARN, g.key + ":zone", f"{g.title}: рабочая точка вне рекомендуемой зоны", f"{fmt(ch.metrics['zone'] * 100, 0)} % номинальной подачи", f"{fmt(REC_ZONE[0] * 100, 0)}…{fmt(REC_ZONE[1] * 100, 0)} %", "ТЗ, раздел 9", "Измените число рабочих насосов или марку.", "select")
        if g.p_motor and g.p_shaft / 1000 > g.p_motor:
            self.check(WARN, g.key + ":motor", f"{g.title}: оценка мощности на валу больше двигателя", fmt(g.p_shaft / 1000) + " кВт", fmt(g.p_motor, 2, True) + " кВт", "", "Уточните КПД по каталогу.", "select")
        self.npsh(g, ch.rec, h_gar, q1)
        if not ch.rec.get("pn"):
            x.setdefault("no_pn", []).append((f"{ch.rec['model']} ({g.sysm})", h_top + g.dead))
        pn = (ch.rec.get("pn") or 16) / 10 * M_PER_MPA
        x.setdefault("pn_checks", []).append((g.title, h_top + g.dead, min(pn, float(d["pref"]["pn"]) / 10 * M_PER_MPA, g.pressure.pn / 10 * M_PER_MPA)))
        return pos

    def npsh(self, g: PumpGroup, rec: dict, h_gar: float, q1: float) -> None:
        d, x = self.d, self.r.x
        assert g.branch is not None
        h_in = (d["ps"]["tank_level"] or 0) if x["reservoir"] else (x["h_in_min"] if not g.fire else h_gar - (x["z_axis"] - d["tu"]["z_ref"]) - x["dh_in_f"] - x["dh_m_f"] - x["dh_node"])
        v = HY.velocity(q1, g.branch.d)
        pv = HY.vapor_pressure(g.t)
        g.npsh_a = P.npsh_available(P_ATM, h_in, pv, v)
        self.step("Насосные установки", f"{g.title}: располагаемый кавитационный запас", "NPSH_a = (p_атм + p_вх − p_нп)/(ρg) + v²/2g", f"({fmt(P_ATM / 1000, 1)} − {fmt(pv / 1000, 2)}) кПа/(ρg) + {fmt(h_in)} + {fmt(v)}²/19,61", f"{fmt(g.npsh_a)} м", "ТЗ, п. 4.6")
        if rec.get("qnpsh"):
            g.npsh_r = P.at([[q * M3H, h] for q, h in rec["qnpsh"]], q1)
            mrg = self.n.v("npsh_margin")
            if g.npsh_r is not None and g.npsh_a < g.npsh_r + mrg:
                self.check(ERROR, g.key + ":npsh", f"{g.title}: кавитационный запас мал", fmt(g.npsh_a, 1) + " м", f"{fmt(g.npsh_r, 1)} + {fmt(mrg, 1)} м", "ТЗ, п. 4.6", "Опустите насосы, уменьшите потери на всасе или поставьте резервуар.", "ps")
        else:
            self.check(WARN, g.key + ":npsh0", f"{g.title}: в базе нет кривой NPSH у {rec['model']}", f"NPSH_a = {fmt(g.npsh_a, 1)} м", f"NPSH_r + {fmt(self.n.v('npsh_margin'), 1)} м", "ТЗ, п. 4.6", "Сравните с графиком изготовителя или внесите кривую в базу.", "db")

    def fire_pumps(self) -> None:
        d, x, tu, fr = self.d, self.r.x, self.d["tu"], self.d["fire"]
        for f in x["fire_zones"]:
            if not f.pumped:
                self.step("Насосные установки", f"{f.code}: насосы не нужны", "H_нас = H_тр − H_гар", f"{fmt(f.h_req)} − {fmt(tu['h_gar_fire'], 1)}", f"{fmt(f.h_req - tu['h_gar_fire'])} м")
                self.check(INFO, f.key + ":nopump", f"{f.code}: насосы не нужны", f"H_тр = {fmt(f.h_req, 1)} м", f"H_гар = {fmt(tu['h_gar_fire'], 1)} м", "ТЗ, п. 4.4")
                continue
            self.fire_pump(f)
        if x["fire_pumped"] and d["ps"]["n_res_fire"] < self.n.v("pump_reserve_fire"):
            self.check(ERROR, "fire:res", "В2: нет резервного насоса", str(d["ps"]["n_res_fire"]), str(self.n.v("pump_reserve_fire")), self.n.ref("pump_reserve_fire"), "Добавьте резервный насос.", "ps")
        if fr["on"] and not x["fire_pumped"] and fr["jockey"]:
            self.check(INFO, "fire:jockey", "Жокей-насос не нужен: пожарных насосов нет", "", "", "", "", "fire")

    def fire_pump(self, f: FireZone) -> None:
        d, x, tu, fr = self.d, self.r.x, self.d["tu"], self.d["fire"]
        sfx = "" if f.key == "fire" else ":" + f.key
        gar, z0 = self.base_head(tu["h_gar_fire"])
        up = x["dh_in_f"] + x["dh_m_f"] + x["dh_node"] if x["reservoir"] else 0.0
        h = self.val("h_fire_pump" + sfx, "Пожаротушение", f"Напор насосов {f.code}", "head", f.h_req - up - (z0 - tu["z_ref"]) - gar + (fr["reserve"] or 0))
        more = {"joint": x["q_in"], "aupt": d["aupt"]["q"]}.get(fr["system"], 0)
        q = self.val("q_fire_pump" + sfx, "Пожаротушение", f"Подача насосов {f.code}", "flow_s", x["q_pk"] + more, 2)
        self.step("Насосные установки", f"{f.code}: напор насосов", "H_нас = H_тр − H_гар + H_зап", f"{fmt(f.h_req)} − {fmt(up + (z0 - tu['z_ref']) + gar)} + {fmt(fr['reserve'] or 0, 1)}", f"{fmt(h)} м", "ТЗ, п. 4.4",
                  {"joint": "Объединённая система: подача равна сумме хозяйственно-питьевого и пожарного расходов.", "aupt": "Совмещённая система: подача равна сумме расходов ВПВ и АУПТ."}.get(fr["system"], ""))
        self.reserve_check(f.key, f.code, fr["reserve"], h, "fire")
        dyn = f.h_net + x["dh_in_f"] + x["dh_m_f"] + x["dh_node"] + (d["ps"]["h_int"] or 0)
        g = PumpGroup(f.key, f.code, f"Насосная установка {'АПТ и ВПВ' if fr['system'] == 'aupt' else 'ВПВ'} {f.code}", q, max(h, 0.1), 1, d["ps"]["n_res_fire"], P.System(max(h, 0.1) - dyn, dyn / q ** 2), False, t=d["gvs"]["t_cold"] or 5)
        f.group = g
        x.setdefault("fire_group", g)
        self.pump_group(g, h_gar=tu["h_gar_fire"], q_other=x["q_in"])
        if fr["jockey"]:
            f.jockey = self.jockey(f, g)

    def jockey(self, f: FireZone, main: PumpGroup) -> PumpGroup:
        """Жокей-насос держит давление, пока основные стоят (СП 10.13130.2020, п. 6.1.11)."""
        q = min(self.n.v("jockey_q") * LS, self.d["fire"]["q_jet"])
        top = main.point[1] if main.point else main.h
        h = top + self.n.v("jockey_dh")
        key = "jockey" + f.key[4:]
        self.step("Насосные установки", f"{f.code}: жокей-насос", "H_ж = H_осн + ΔH", f"{fmt(top)} + {fmt(self.n.v('jockey_dh'), 0)}", f"q = {fmt(q / LS, 1)} л/с; H ≥ {fmt(h)} м", self.n.ref("jockey_dh"), f"Мембранная ёмкость не менее {fmt(self.n.v('jockey_v'), 0)} л.")
        g = PumpGroup(key, f.code, f"Жокей-насос {f.code}", q, h, 1, 0, P.System(h, 0.0), False, t=main.t, tank_v=self.n.v("jockey_v") / 1000)
        pos = Position(key, "pump", g.title, {"q": q, "h": h, "n_work": 1, "n_res": 0})
        top_in = self.r.x["h_in_max"] if not self.r.x["reservoir"] else 0.0
        ch = self.finish(pos, [pump_option(a, g, top_in) for a in self.db.items("pump") if a.get("series") != "RW"], lambda a: pump_option(a, g, top_in), self.d["pref"]["pump"])
        if ch is None:
            self.check(WARN, key + ":nopump", f"{g.title}: в базе нет подходящего", f"{fmt(q / M3H, 1)} м³/ч; {fmt(h, 1)} м", "", "", "Запросите подбор или пополните базу.", "select")
        else:
            g.p_motor, g.point = ch.rec.get("n"), ch.metrics.get("point")
            g.dead = P.shutoff(pump_curve(ch.rec) or [[0, h]])
            if not ch.ok:
                self.check(WARN, key + ":bad", f"{g.title}: {ch.rec['model']} не подходит", "; ".join(ch.reasons), "", "", "Выберите другой насос.", "select")
        g.branch = g.suction = g.pressure = self.pick(self.d["pref"]["mat"], q, self.n.v("v_pressure"), g.title)
        self.r.groups.append(g)
        return g

    def tank(self, zr: ZoneRes, g: PumpGroup, h_in: float) -> None:
        d = self.d["ps"]
        nm = f"Зона {zr.n}"
        if g.vfd:
            g.tank_v = d["tank_v"]
            if not g.tank_v:
                self.check(INFO, f"zone{zr.idx}:tank", f"{nm}: объём бака не задан", "пусто", "данные изготовителя установки", "ТЗ, п. 4.9", "При частотном регулировании объём берут по рекомендации изготовителя.", "ps")
            return
        p_min, p_max = h_in + g.h + 10.33, h_in + g.h + (d["p_low"] or 10) + 10.33
        n, b = self.n.v("starts"), self.n.v("tank_b")
        g.tank_w, v = P.tank_volume(g.q / g.n_work, n, p_min / p_max, b)
        g.tank_v = self.val(f"zone{zr.idx}:tank", nm, "Объём бака", "volume_l", v, 0)
        self.step("Мембранный бак", f"{nm}: объём бака", "W = q_sp/(4n); V = W·B/(1 − A)", f"q_sp = {fmt(g.q / g.n_work / M3H, 1)} м³/ч; n = {fmt(n, 0)}; A = {fmt(p_min, 1)}/{fmt(p_max, 1)} = {fmt(p_min / p_max, 3)}; B = {fmt(b, 1)}",
                  f"W = {fmt(g.tank_w * 1000, 0)} л; V = {fmt(v * 1000, 0)} л", self.n.ref("tank_b"))

    # ---------------------------------------------------------------- 4.10 давления, 4.7 ПК, 4.8 циркуляция
    def pressures(self) -> None:
        d, x, r = self.d, self.r.x, self.r
        lim = self.n.v("h_max_device")
        za, zref = x["z_axis"], d["tu"]["z_ref"]
        for zr, z in zip(r.zones, d["zones"], strict=True):
            if z["z_low"] is None:
                self.check(INFO, f"zone{zr.idx}:zlow", f"Зона {zr.n}: отметка нижнего прибора не задана — давление не проверено", "", "", "ТЗ, п. 4.10", "Заполните отметку нижнего прибора.", "zones")
                zr.prv = False
                continue
            if zr.pumped and zr.group:
                g = zr.group
                full = zr.h_dead + za - z["z_low"]
                # с ЧРП установка держит заданный напор на выходе и при нулевой подаче; без него — напор закрытой задвижки
                top = max(zr.h_out, x["h_in_max"] if not x["reservoir"] else 0.0) if g.vfd else zr.h_dead
                low = top + za - z["z_low"]
                self.step("Наибольшее давление", f"Зона {zr.n}: напор у нижнего прибора", "H = H_вых + z_нас − z_ниж", f"{fmt(top)} + ({elev(za)}) − ({elev(z['z_low'])})", f"{fmt(low)} м (предел {fmt(lim, 0)} м)", self.n.ref("h_max_device"),
                          f"Частотное регулирование поддерживает напор на выходе и без расхода. На полных оборотах без расхода было бы {fmt(full, 1)} м." if g.vfd else "Насосы на полных оборотах, расход равен нулю.")
            else:
                low = x["h_net_max"] + zref - z["z_low"]
                self.step("Наибольшее давление", f"Зона {zr.n}: напор у нижнего прибора", "H = H_max + z_ТУ − z_ниж", f"{fmt(x['h_net_max'])} + ({elev(zref)}) − ({elev(z['z_low'])})", f"{fmt(low)} м (предел {fmt(lim, 0)} м)", self.n.ref("h_max_device"))
            zr.h_low = low
            # напор у нижнего прибора, если на выходе держать ровно столько, сколько нужно верхнему
            need = (zr.h_out - zr.reserve + za if zr.pumped else zr.h_req + zref) - z["z_low"]
            zr.prv = self.rules.on("zone_prv", {**x["names"], "h_low": low, "h_low_need": need, "h_max_device": lim}, f"зона {zr.n}")
            if low > lim:
                self.check(WARN, f"zone{zr.idx}:low", f"Зона {zr.n}: давление у нижнего прибора выше предела", fmt(low, 1) + " м", fmt(lim, 0) + " м", self.n.ref("h_max_device"),
                           "На выходе зоны поставлен регулятор давления." if zr.prv else f"Общий регулятор не поможет: верхнему прибору нужен напор, при котором у нижнего {fmt(need, 1)} м. Поставьте регуляторы по этажам или измените границу зон.", "zones")
        x["ps_bypass"] = bool(d["ps"]["bypass"]) and any(z.pumped for z in r.zones)
        if x["ps_bypass"] and x["reservoir"]:
            x["ps_bypass"] = False
            self.check(WARN, "ps:bypass", "Обводная линия насосов не поставлена: перед ними резервуар с разрывом струи", "", "", "", "Вода из сети в обход резервуара — это прямой отбор. Выключите обводную линию.", "ps")
        for title, h, pn in x.get("pn_checks", []):
            if h > pn:
                self.check(ERROR, "pn:" + title, f"{title}: давление выше PN оборудования или труб", fmt(h / M_PER_MPA, 2) + " МПа", fmt(pn / M_PER_MPA, 2) + " МПа", "ТЗ, п. 4.10", "Повысьте класс давления или измените зонирование.", "pref")
        pipe = x["inlet_pipe"]
        h_net = (d["tu"]["h_max"] if d["tu"]["h_max"] is not None else d["tu"]["h_gar"]) + zref - d["inlet"]["z"]
        if h_net > pipe.pn / 10 * M_PER_MPA:
            self.check(ERROR, "pn:inlet", "Давление во вводе выше PN трубы", fmt(h_net / M_PER_MPA, 2) + " МПа", fmt(pipe.pn / 10, 2) + " МПа", "ТЗ, п. 4.10", "Выберите другую трубу.", "inlet")
        self.hydrants()

    def hydrants(self) -> None:
        """Избыточный напор у ПК по этажам и гидростатика ВПВ."""
        d, x, fr = self.d, self.r.x, self.d["fire"]
        lim = self.n.v("pk_h_max") * M_PER_MPA if fr["on"] else 0.0
        base = None
        for f in x["fire_zones"]:
            if f.z_low is None:
                continue
            base = f.z_low if base is None else base
            g = f.group
            src = d["tu"]["h_gar_fire"] + d["tu"]["z_ref"] - x["dh_in_f"] - x["dh_m_f"] - x["dh_node"] - (d["ps"]["h_int"] or 0)
            if x["reservoir"] and g:
                src = x["z_axis"] + (d["ps"]["tank_level"] or 0)
            line = src + (g.point[1] if g and g.point else g.h if g else 0.0)     # напорная линия после насосов, отметка
            rows, z, fh = [], f.z_low, d["bld"]["floor_h"]
            while z <= f.z_pk + 1e-6 and len(rows) < 120:
                h = line - z - f.h_net * max(0.0, (z - f.z_low) / max(f.z_pk - f.z_low, 1e-9))
                rows.append({"floor": round((z - base) / fh) + 1, "z": z, "h": h, "excess": max(0.0, h - x["h_pk"]), "over": h > lim, "code": f.code})
                z += fh
            x.setdefault("pk_rows", []).extend(rows)
            over = [a for a in rows if a["over"]]
            self.step("Внутренний противопожарный водопровод", f"Напор у нижнего ПК при работе насосов{'' if f.key == 'fire' else ', ' + f.code}", "H = H_линии − z_ПК", f"{fmt(line)} − ({elev(f.z_low)})", f"{fmt(rows[0]['h'] if rows else 0)} м (предел {fmt(lim, 1)} м)", self.n.ref("pk_h_max"))
            if over:
                self.check(WARN, f.key + ":diaphragm", f"{'Давление' if f.key == 'fire' else f.code + ': давление'} у ПК выше предела на {len(over)} этажах — нужны диафрагмы", f"до {fmt(over[0]['h'] / M_PER_MPA, 2)} МПа", fmt(self.n.v("pk_h_max"), 2) + " МПа", self.n.ref("pk_h_max"), "Гасимый напор по этажам — в отчёте. Методику подбора отверстий передаёт заказчик (ТЗ, п. 4.7).", "fire")
            if g:
                key = "fire_static_joint" if fr["system"] == "joint" else "fire_static_sep"
                stat = (x["h_in_max"] if not x["reservoir"] else (d["ps"]["tank_level"] or 0)) + max(g.dead, f.jockey.dead if f.jockey else 0.0) + x["z_axis"] - f.z_low
                if stat > self.n.v(key) * M_PER_MPA:
                    self.check(WARN, f.key + ":static", f"Наибольшее давление в сети {f.code} выше предела", fmt(stat / M_PER_MPA, 2) + " МПа", fmt(self.n.v(key), 2) + " МПа", self.n.ref(key), "Подберите насос с меньшим напором или разделите сеть на зоны.", "fire")

    def circulation(self) -> None:
        x, r, gv = self.r.x, self.r, self.d["gvs"]
        x["circ"] = None
        if gv["scheme"] == "none":
            return
        qht = gv["q_ht"]
        hot = r.flows["hot"]
        dt = gv["dt"] or self.n.v("circ_dt")
        if hot.q_hr > 0 and gv["scheme"] == "closed":
            q = 1.16 * hot.q_hr / M3H * (gv["t_hot"] - gv["t_cold"]) + (qht or 0) / 1000
            x["q_heat"] = self.val("q_heat", "ГВС и циркуляция", "Теплота на ГВС, наибольший час", "power", q * 1000, 1)
            self.step("ГВС и циркуляция", "Теплота на ГВС в наибольший час", "Q_h^hr = 1,16·q_hr^h·(t^h − t^c) + Q^ht", f"1,16·{fmt(hot.q_hr / M3H)}·({fmt(gv['t_hot'], 0)} − {fmt(gv['t_cold'], 0)}) + {fmt((qht or 0) / 1000, 1)}", f"{fmt(q, 1)} кВт", "СП 30.13330.2020, п. 5.12")
        if qht is None:
            self.check(INFO, "circ:none", "Теплопотери сети ГВС не заданы — циркуляция не рассчитана", "пусто", "", "ТЗ, п. 4.8", "Введите теплопотери, если есть циркуляция.", "gvs")
            return
        b = self.n.v("circ_beta")
        q = b * qht / 1000 / (4.2 * dt) * LS
        q = self.val("q_circ", "ГВС и циркуляция", "Циркуляционный расход", "flow_s", q, 3)
        self.step("ГВС и циркуляция", "Циркуляционный расход", "q_cir = β·ΣQ^ht / (4,2·Δt)", f"{fmt(b, 1)}·{fmt(qht / 1000, 1)} / (4,2·{fmt(dt, 1)})", f"{fmt(q / LS, 3)} л/с", self.n.ref("circ_beta"))
        x["circ"] = {"q": q, "h": None}
        if gv["scheme"] == "open":
            return
        if gv["h_sup"] is None or gv["h_circ"] is None:
            self.check(WARN, "circ:h", "Потери при циркуляции не заданы — напор циркуляционного насоса не рассчитан", "пусто", "", "ТЗ, п. 4.8", "Введите потери в подающих и циркуляционных трубах.", "gvs")
            return
        h = gv["h_sup"] + gv["h_circ"] + (gv["h_hx_circ"] or 0)
        h = self.val("h_circ", "ГВС и циркуляция", "Напор циркуляционного насоса", "head", h)
        self.step("ГВС и циркуляция", "Напор циркуляционного насоса", "H = Δh_под + Δh_цир + Δh_то", f"{fmt(gv['h_sup'])} + {fmt(gv['h_circ'])} + {fmt(gv['h_hx_circ'] or 0)}", f"{fmt(h)} м", "ТЗ, п. 4.8")
        x["circ"]["h"] = h
        g = PumpGroup("circ", "Т4", "Циркуляционный насос ГВС", q, h, 1, 1, P.System(0.0, h / q ** 2), False, t=gv["t_hot"])
        pos = Position("circ", "pump", g.title, {"q": q, "h": h, "n_work": 1, "n_res": 1})
        opts = [pump_option(rec, g, 0.0) for rec in self.db.items("pump")]
        ch = self.finish(pos, opts, lambda rec: pump_option(rec, g, 0.0), "")
        if ch is None:
            self.check(WARN, "circ:nopump", "Циркуляционный насос: в базе нет подходящего", f"{fmt(q / M3H, 1)} м³/ч; {fmt(h, 1)} м", "", "", "Запросите подбор по опросному листу или пополните базу.", "select")
        else:
            g.p_motor, g.point = ch.rec.get("n"), ch.metrics.get("point")
            if not ch.ok:
                self.check(WARN, "circ:bad", f"Циркуляционный насос {ch.rec['model']} не подходит", "; ".join(ch.reasons), "", "", "Выберите другой насос.", "select")
        g.branch = g.suction = g.pressure = self.pick("Сталь нержавеющая", q, 0.8, "Циркуляция Т4")
        x["circ_group"] = g
        self.r.groups.append(g)

    def misc(self) -> None:
        d, x = self.d, self.r.x
        if d["aupt"]["on"] and not (d["fire"]["on"] and d["fire"]["system"] == "aupt"):
            self.rules.on("aupt", x["names"], "АУПТ")
            have = d["tu"]["h_gar_fire"] - (d["bld"]["z_meter"] - d["tu"]["z_ref"]) - x["dh_in_f"] - x["dh_m_f"] - x["dh_node"]
            x["h_aupt"] = have
            if have < d["aupt"]["h"]:
                self.check(WARN, "aupt:h", "Напора на вводе в узел АУПТ не хватает", fmt(have, 1) + " м", fmt(d["aupt"]["h"], 1) + " м", "ТЗ, раздел 3", "Нужны насосы АУПТ по отдельному разделу. Место подключения подтверждает инженер.", "fire")
            else:
                self.check(INFO, "aupt:ok", "АУПТ: место подключения подтверждает инженер", fmt(have, 1) + " м", fmt(d["aupt"]["h"], 1) + " м", "ТЗ, п. 6.2")
        if d["bld"]["near_living"] and any(z.pumped for z in self.r.zones):
            self.check(WARN, "ps:living", "Хоз.-питьевая насосная рядом с жилыми помещениями", "рядом", "не допускается", "СП 30.13330.2020, п. 13.6", "Перенесите насосную.", "bld")
        if d["gvs"]["scheme"] == "open":
            self.check(INFO, "gvs:open", "Открытая схема: напор Т3 обеспечивает тепловая сеть, здесь не рассчитан", "", "", "ТЗ, п. 6.2")
        if d["wt"]["on"] and not d["wt"]["q_wash"]:
            self.check(INFO, "wt:wash", "Расход промывки водоподготовки не задан", "пусто", "", "", "Нужен для задания НК.", "wt")
        if x["prv_main"] or any(z.prv for z in self.r.zones):
            self.check(WARN, "prv:loss", "Потери в регуляторе давления в напоры не включены", "не учтены", "по Kv регулятора", "ТЗ, раздел 5", "Подберите регулятор по расходу и перепаду и добавьте его потери в «Потери в обвязке насосной».", "ps")
        if x["reservoir"]:
            self.check(WARN, "res:volume", "Объём резервуара программа не считает", "не рассчитан", "", "СП 30.13330.2020, раздел 14", "Определите регулирующий и пожарный объём отдельным расчётом.", "tu")
        if x.get("no_pn"):
            self.check(WARN, "pump:pn0", "В базе не указано рабочее давление насосов", "; ".join(f"{t}: до {fmt(h / M_PER_MPA, 2)} МПа" for t, h in x["no_pn"]), "PN корпуса и фланцев", "ТЗ, п. 4.10", "Уточните у изготовителя исполнение по давлению. Расчёт принял PN16.", "select")
        un = self.r.x.get("unverified_equipment", [])
        if un:
            self.check(WARN, "db:unverified", f"Использованы непроверенные записи базы: {len(un)}", ", ".join(sorted(set(un))), "«проверено»", "ТЗ, раздел 5", "Сверьте с каталогом и отметьте запись в базе.", "db")
        bad = self.n.unverified()
        if bad:
            self.check(WARN, "norms:unverified", f"Использованы не сверенные нормы: {len(bad)}", "; ".join(self.n.data[k]["title"] for k in bad[:4]) + (" и др." if len(bad) > 4 else ""), "«проверено»", "ТЗ, раздел 4", "Сверьте значения с действующей редакцией и отметьте в справочнике.", "norms")
        for key in x.get("assumptions", []):
            self.check(INFO, "as:" + key, f"Допущение: {FIELDS[key].title}", self.show(key), "", "", "Подтвердите значение или впишите своё.", key.split(".")[0])
        for v in self.r.vals:
            if v.manual:
                self.check(INFO, "man:" + v.key, f"Введено вручную: {v.section}, {v.title}", self.disp(v.fam, v.value, v.nd), "расчёт: " + self.disp(v.fam, v.computed, v.nd), "", "", "calc")

    @staticmethod
    def disp(fam: str, v: float | None, nd: int = 2) -> str:
        from .units import UNITS
        u, k = next(iter(UNITS[fam].items()))
        return "—" if v is None else f"{fmt(v / k, nd)} {u}".strip()

    def show(self, key: str) -> str:
        f, (g, k) = FIELDS[key], key.split(".")
        v = self.d[g][k]
        if f.kind == "choice":
            return next((t for o, t in f.options if o == v), str(v))
        if f.kind == "bool":
            return "да" if v else "нет"
        if f.kind == "text" or f.kind == "date":
            return str(v or "")
        return self.disp(f.unit, v, 0 if f.kind == "int" else f.nd)


class Stop(Exception):
    """Дальше считать нечего: причина уже в журнале."""


def jets_by_norm(table: list[dict], cls: str, floors: int, area: float | None, corridor: bool) -> int:
    """Число струй по табл. 7.1; 0 — не требуется или строки нет."""
    for t in table:
        if cls in t["cls"]:
            v = floors if t["by"] == "floors" else area
            if v is None:
                return 0
            for lo, hi, cond, a, b in t["rows"]:
                if lo <= v <= hi:
                    return b if cond == "corr" and corridor else a
    return 0


def compute(p: Project, norms: Norms, db: EquipDB, rules: Rules) -> Result:
    c = Calc(p, norms, db, rules)
    try:
        if c.validate():
            c.flows()
            c.fire_flow()
            c.node()
            c.heads()
            c.pressures()
            c.circulation()
            c.misc()
            c.r.ok = True
    except Stop:
        pass
    except RuleError as e:
        c.check(ERROR, "rules", "Ошибка в таблице правил", str(e), "", "ТЗ, п. 6.2", "Исправьте условие в справочнике правил.", "rules")
    if c.r.ok:
        from .scheme import build, overlaps
        c.r.x["db_pipes_all"] = db.items("pipe")
        c.r.x["db_pipes"] = [a for a in c.r.x["db_pipes_all"] if a["mat"] == p.data["pref"]["mat"]]
        # арматура и баки базы: по ним видно, проверена ли запись, и находится та же серия другого диаметра
        rows = db.con.execute("SELECT maker, model, mass, article, verified FROM equipment WHERE kind NOT IN ('pump', 'meter', 'pipe')")
        base = c.r.x["base"] = {(a or "", b): {"model": b, "mass": m, "code": s or "", "verified": bool(v)} for a, b, m, s, v in rows}
        c.r.scheme = build(p, c.r, rules)
        c.r.x["status"] = statuses(c.r, base)
        if p.shifts:
            bad = overlaps(c.r.scheme)
            if bad:
                c.check(WARN, "layout:overlap", f"После сдвига мышью на схеме есть наложения: {len(bad)}", "; ".join(f"{a} ↔ {b}" for a, b in bad[:2]), "", "", "Отодвиньте подписи или верните их на место двойным щелчком в режиме «Двигать».", "scheme")
        old = [q for q, t in c.r.x["status"].items() if t == "old"]
        if old:
            c.check(WARN, "spec:old", f"Подбор арматуры устарел: изменился диаметр, позиций {len(old)}", "поз. " + ", ".join(old), "", "", "Выберите марку заново на странице «Подбор оборудования».", "select")
    c.r.rules = list({(a["title"], a["result"], a["where"]): a for a in rules.applied}.values())
    order = {ERROR: 0, WARN: 1, INFO: 2}
    c.r.journal.sort(key=lambda a: order[a.level])
    p.norms = norms.snapshot()
    return c.r


__all__ = ["compute", "jets_by_norm", "interp"]
