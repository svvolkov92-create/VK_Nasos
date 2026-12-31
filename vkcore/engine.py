"""Расчёт объекта: один проход от исходных данных до журнала проверок и модели схемы.

Чистая функция compute(project, norms, db, rules): одинаковые данные дают одинаковый результат.
"""
from __future__ import annotations

from itertools import combinations
from typing import Any

from . import flows as FL
from . import house, reserve, water
from . import hydraulics as HY
from . import pumps as P
from .equipdb import MOTOR, EquipDB
from .gaps import Gap, complete, fix_for, page_of, shown
from .norms import Norms, fire_height, interp, jet_height, jets_by_norm
from .project import ASSUMED, Project
from .result import ERROR, INFO, WARN, Check, FireZone, Option, Position, PumpGroup, Result, Step, Val, ZoneRes
from .rules import Rules
from .schema import FIELDS, FLOOR_PRV, active, fire_by_zones, visible
from .select import ZONE as REC_ZONE
from .select import meter_option, off_zone, pump_curve, pump_option, statuses
from .units import LS, M3H, M_PER_MPA, elev, fmt, ranges, sig

P_ATM = 101325.0
SYS = {"c": "В1", "h": "Т3"}


class Calc:
    def __init__(self, p: Project, norms: Norms, db: EquipDB, rules: Rules, hints: dict[str, float] | None = None):
        self.hints = hints or {}                       # потери в обвязке по плану помещения: группа или зона → м
        self.p, self.d, self.n, self.db, self.rules = p, p.data, norms, db, rules
        self.r = Result(data=p.data)
        norms.used.clear()
        rules.applied.clear()
        rules.broken.clear()

    # ---------------------------------------------------------------- служебное
    def step(self, *a: Any, **k: Any) -> None:
        self.r.steps.append(Step(*a, **k))

    def check(self, level: str, code: str, title: str, actual: str = "", limit: str = "", ref: str = "", hint: str = "",
              page: str = "") -> None:
        page = "fire" if page == "aupt" else page            # АУПТ — на странице «Пожаротушение»
        self.r.journal.append(Check(level, code, title, actual, limit, ref, hint, page, fix_for(code)))

    def val(self, key: str, section: str, title: str, fam: str, value: float | None, nd: int = 2) -> float:
        """Рассчитанная величина, которую инженер может заменить вручную."""
        manual = key in self.p.over
        v = self.p.over[key] if manual else value
        self.r.vals.append(Val(key, section, title, fam, v, value, manual, nd))
        return v if v is not None else 0.0

    def hint(self, key: str) -> float:
        """Потери в обвязке насосной: своё число, иначе по плану помещения, без плана — допущение."""
        own = self.d["ps"]["h_int"]
        v = own if own is not None else self.hints.get(key, self.n.v("h_int_default"))
        self.r.x.setdefault("hint", {})[key] = v
        return v

    # ---------------------------------------------------------------- проверка ввода
    def validate(self, gaps: list[Gap]) -> None:
        """Пустые и неверные поля. Расчёт не останавливается: вместо них уже стоят значения из gaps.complete()."""
        d, r = self.d, self.r
        r.gaps = gaps
        for g in gaps:
            r.journal.append(Check(ERROR if g.hard else WARN, "in:" + g.key, ("Не хватает: " if g.hard else "Не заполнено: ") + g.title, g.used, "", "", g.hint, page_of(g.key), g.key, soft=not g.hard))
        for f in FIELDS.values():
            g_, k = f.key.split(".")
            v = d[g_][k]
            if visible(f, d) and isinstance(v, (int, float)) and not isinstance(v, bool) and ((f.lo is not None and v < f.lo) or (f.hi is not None and v > f.hi)):
                d[g_][k] = took = type(v)(min(max(v, f.lo if f.lo is not None else v), f.hi if f.hi is not None else v))
                side = "не меньше" if took > v else "не больше"
                r.wrong.append(Gap(f.key, f.title, f"{side} {shown(f, took)}", True, f"Введено {shown(f, v)}. Схема и расчёт — по значению {shown(f, took)}."))
                self.check(ERROR, "in:" + f.key, f"Неверное значение: {f.title}", shown(f, v), f"{shown(f, f.lo) if f.lo is not None else ''} … {shown(f, f.hi) if f.hi is not None else ''}", "", "Расчёт идёт по ближайшему допустимому. Проверьте число и единицу.", g_)
        numbers = [z["n"] for z in d["zones"]]
        if len(set(numbers)) != len(numbers):
            i = next(i for i, n in enumerate(numbers) if n in numbers[:i])
            self.check(ERROR, f"in:zone{i}.n", "Номера зон повторяются", str(numbers[i]), "", "", "Дайте зонам разные номера.", "zones")
        for key, m in self.p.meta.items():
            f = FIELDS.get(key)
            if f and m.get("status") == ASSUMED and active(f, d) and f.kind != "text":
                r.x.setdefault("assumptions", []).append(key)

    # ---------------------------------------------------------------- 4.1 расходы
    def groups(self, zone: int | None, kind: str) -> list[FL.Group]:
        ref = {c["name"]: c for c in self.n.v("consumers")}
        return [water.group(c, water.norm_of(c, ref), kind) for c in self.d["consumers"] if zone is None or c["zone"] == zone]

    def flow_set(self, zone: int | None, name: str, detail: bool) -> tuple[FL.Flow, FL.Flow, FL.Flow]:
        tbl, b1 = self.n.v("alpha"), self.n.v("alpha1")
        no_hot = self.d["gvs"]["scheme"] == "none"
        res = []
        for kind, title in (("tot", "общий"), ("cold", "В1"), ("hot", "Т3")):
            if no_hot and kind != "tot":
                res.append(res[0] if kind == "cold" else FL.Flow())
                continue
            f = FL.calc(self.groups(zone, kind), tbl, b1)
            res.append(f)
            if f.q_s <= 0:
                continue
            ref, ref_hr = (self.n.ref("alpha1" if on else "alpha") for on in f.b1)
            self.step("Расчётные расходы воды", f"{name}: секундный расход, {title}", "q = 5·q₀·α(NP), P = q_hr,u·U / (3600·q₀·N)",
                      f"NP = {sig(f.np_, 4)}; P = {sig(f.p, 3)}; α = {fmt(f.alpha, 3)}; q = 5·{sig(f.q0)}·{fmt(f.alpha, 3)}",
                      f"{fmt(f.q_s / LS, 3)} л/с", ref)
            if detail or kind == "tot":
                self.step("Расчётные расходы воды", f"{name}: часовой расход, {title}", "q_hr = 0,005·q₀,hr·α_hr(NP_hr), P_hr = 3600·P·q₀ / q₀,hr",
                          f"NP_hr = {sig(f.np_hr, 4)}; P_hr = {sig(f.p_hr, 3)}; α_hr = {fmt(f.alpha_hr, 3)}; q_hr = 0,005·{sig(f.q0hr, 4)}·{fmt(f.alpha_hr, 3)}",
                          f"{fmt(f.q_hr / M3H)} м³/ч", ref_hr)
        return res[0], res[1], res[2]

    def flows(self) -> None:
        d, r = self.d, self.r
        r.x["water"] = None if d["cons"]["mode"] == "ready" else water.table(d, self.n)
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
                self.check(ERROR, "in:cons0.u", "Расход воды нулевой", "0 л/с", "> 0", "", "Проверьте нормы и число потребителей.", "cons")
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
            zr.q = max(zr.q, 0.01 * LS)                          # нулевой расход уже в журнале, а подбор на нём не считается
            zr.q_hr = t.q_hr if closed else c_.q_hr
            r.zones.append(zr)
        self.flow_sets()

    def flow_sets(self) -> None:
        """Расход труб, от которых питаются сразу несколько зон: для каждого набора зон — свой."""
        d, r = self.d, self.r
        every = frozenset(range(len(r.zones)))
        sets = r.x["q_set"] = {frozenset([z.idx]): z.q for z in r.zones} | {every: r.x["q_in"]}
        for n in range(2, len(every)):
            for part in combinations(sorted(every), n):
                q = sum(r.zones[i].q for i in part)
                if d["cons"]["mode"] != "ready":
                    ref = {c["name"]: c for c in self.n.v("consumers")}
                    rows = [c for c in d["consumers"] if c["zone"] in {r.zones[i].n for i in part}]
                    q = FL.calc([water.group(c, water.norm_of(c, ref), "cold" if d["gvs"]["scheme"] == "open" else "tot") for c in rows], self.n.v("alpha"), self.n.v("alpha1")).q_s
                sets[frozenset(part)] = min(max(q, max(r.zones[i].q for i in part)), r.x["q_in"])

    # ---------------------------------------------------------------- пожар
    def fire_flow(self) -> None:
        d, x, f = self.d, self.r.x, self.d["fire"]
        x["q_pk"] = x["q_fire"] = 0.0
        b = d["bld"]
        x["jets_norm"] = jets_by_norm(self.n.v("jets"), b["fclass"], b["floors"], b["area"], bool(b["corridor"]), b["height"], b["seats"])
        qn = self.n.v("jet_flow") * LS
        if f["on"]:
            jh, bh = jet_height(self.n.v("jet_h_min"), b["fclass"], fire_height(b)), fire_height(b)
            if f["jet_h"] < jh - 1e-9:
                self.check(ERROR, "fire:jeth", "Компактная струя ниже нормы", fmt(f["jet_h"], 0) + " м", f"{fmt(jh, 0)} м при высоте здания {fmt(bh, 1)} м", self.n.ref("jet_h_min"), "Увеличьте высоту струи или очистите поле: программа возьмёт норму.", "fire")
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
                    self.check(ERROR, "fire:qjet", "Расход струи меньше табличного для выбранного ПК", fmt(f["q_jet"] / LS) + " л/с", fmt(row[1], 1) + " л/с", self.n.ref("pk_table"), "Увеличьте расход струи или очистите поле: программа возьмёт табличный.", "fire")
            x["q_pk"] = f["jets"] * f["q_jet"]
            self.step("Внутренний противопожарный водопровод", "Расход на ВПВ", "q = n·q_стр", f"{f['jets']}·{fmt(f['q_jet'] / LS, 1)}", f"{fmt(x['q_pk'] / LS, 1)} л/с", self.n.ref("jets"))
            need = x["jets_norm"]
            if need and f["jets"] < need:
                self.check(ERROR, "fire:jets", "Число струй меньше нормы", str(f["jets"]), str(need), self.n.ref("jets"), "Исправьте число струй или класс здания.", "fire")
            if f["q_jet"] < qn - 1e-9:
                self.check(ERROR, "fire:qmin", "Расход струи меньше минимального", fmt(f["q_jet"] / LS) + " л/с", fmt(qn / LS, 1) + " л/с", self.n.ref("jet_flow"), "", "fire")
            if not f["confirmed"]:
                self.check(WARN, "fire:confirm", "Число струй и расход ВПВ не подтверждены", f"{f['jets']} × {fmt(f['q_jet'] / LS, 1)} л/с",
                           f"по табл. 7.1: {need} × {fmt(qn / LS, 1)}" if need else "по табл. 7.1 ВПВ не требуется или строки нет", self.n.ref("jets"), ("Для производств и складов число струй — по табл. 7.2: в программе её нет, задайте вручную. " if b["fclass"].startswith("Ф5") else "") + "Проверьте и поставьте отметку «подтверждены инженером».", "fire")
        elif x["jets_norm"]:
            self.check(WARN, "fire:absent", "По табл. 7.1 требуется ВПВ, в проекте его нет", "нет", f"{x['jets_norm']} струи", self.n.ref("jets"), "Включите ВПВ или поясните решение.", "fire")
        x["q_fire"] = x["q_pk"] + ((d["aupt"]["q"] or 0) if d["aupt"]["on"] else 0)

    # ---------------------------------------------------------------- ввод, счётчик, водоподготовка
    def tubes(self) -> list[dict]:
        """Трубы базы; с учётом зарастания, если его включили."""
        return [HY.aged(a) if self.d["pref"]["aged"] else a for a in self.db.items("pipe")]

    def pipes(self, mat: str) -> list[HY.Pipe]:
        return [HY.pipe_from(r) for r in self.tubes() if r["mat"] == mat]

    def pick(self, mat: str, q: float, v: float, where: str, dn_min: float = 0) -> HY.Pipe:
        ps = self.pipes(mat)
        if not ps:
            ps = [HY.pipe_from(r) for r in self.tubes()]
            if not ps:
                self.check(ERROR, "pipe:none", "В базе нет труб", "", "", "", "Добавьте трубы в базу.", "db")
                raise Stop
            if not any(c.code == "pipe:none:" + mat for c in self.r.journal):
                self.check(ERROR, "pipe:none:" + mat, f"В базе нет сортамента «{mat}»", "взят другой материал", "", "", "Выберите другой материал или добавьте трубы в базу.", "db")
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
        pp = [a for a in self.pipes(i["mat"]) if a.dn == i["dn"]]
        if i["dn"] and not pp:
            self.check(ERROR, "inlet:dn", f"Нет DN {i['dn']} в сортаменте «{i['mat']}»", "диаметр подобран программой", "", "", "Выберите другой DN или материал.", "inlet")
        if pp:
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
                      f"{fmt(res)} м", HY.METHOD[pipe.method],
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
            if not opts:
                raise Stop
            chosen = pos.chosen = max(opts, key=lambda o: o.rec["qmax"])          # схема строится с самым большим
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
            self.check(INFO, "meter:qmin", "Минимальный расход ниже Qmin счётчика", fmt(x["q_min"] / M3H, 3) + " м³/ч", fmt(chosen.rec["qmin"], 3) + " м³/ч", "ТЗ, п. 4.3; паспорт счётчика", "Ночью счётчик будет считать с большей погрешностью. СП 30 это больше не проверяет: п. 12.16 в) исключён изменением № 3.", "select")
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
        if n_in < 2 and (d["bld"]["flats"] or 0) > self.n.v("flats_two"):
            self.check(WARN, "inlet:flats", "При таком числе квартир нужны два ввода", f"квартир {d['bld']['flats']}, ввод один", f"два ввода, если квартир больше {fmt(self.n.v('flats_two'), 0)}", self.n.ref("flats_two"), "Поставьте два ввода или поясните решение.", "inlet")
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
        low = "v_min_pol" if pipe.method == "polymer" else "v_min"
        v, lo = HY.velocity(q, pipe.d), self.n.v(low)
        if v > vmax * 1.0001 or v < lo:
            self.check(WARN, "v:" + where, f"{where}: скорость вне пределов", fmt(v) + " м/с", f"{fmt(lo)}…{fmt(vmax)} м/с", self.n.ref(low if v < lo else "v_inlet"), "Измените диаметр.", "inlet")

    def finish(self, pos: Position, opts: list[Option], again: Any, pref: str) -> Option | None:
        """Сортирует варианты, ставит выбранный: сначала выбор инженера, иначе лучший по правилу."""
        opts.sort(key=lambda o: (not o.ok, o.rec["maker"] != pref if pref else False, o.rank))
        pos.options = opts
        mine = self.p.selection.get(pos.key)
        if mine:
            pos.chosen, pos.by_user = again(self.fresh(mine) if pos.kind == "pump" else mine), True
        else:
            pos.chosen = next((o for o in opts if o.ok and not o.rank[0]), None) or next((o for o in opts if o.ok), None)
        self.r.positions[pos.key] = pos
        ch = pos.chosen
        if ch and not ch.rec.get("verified"):
            self.r.x.setdefault("unverified_equipment", []).append(f"{ch.rec['maker']} {ch.rec['model']}")
        return ch

    def fresh(self, rec: dict) -> dict:
        """Копия насоса в проекте старше данных о двигателе — дописать их из базы, если это тот же насос."""
        now = None if rec.get("msrc") else next((a for a in self.db.items("pump") if (a["maker"], a["model"], a.get("n")) == (rec.get("maker"), rec.get("model"), rec.get("n"))), None)
        return {**rec, **{k: now[k] for k, _ in MOTOR if now.get(k) is not None}} if now else rec

    # ---------------------------------------------------------------- 4.4 напоры зон
    def net_loss(self, z: dict, s: str) -> float:
        segs = [a for a in z.get("segments", []) if a["sys"] == s]
        net = self.r.x["house"].get((self.d["zones"].index(z), SYS[s])) if self.d["net"]["on"] else None
        if not segs and net:
            self.step("Сеть дома", f"Зона {z['n']}, {SYS[s]}: потери до диктующего прибора, эт. {net.f2}", "q = 5·q₀·α(NP_уч); Δh = Σ λ·L/d·(1 + k_м)·v²/2g", house.text(net), f"{fmt(net.total)} м", self.n.ref("k_local_hh"),
                      f"На участке до первого стояка расход увеличен на циркуляцию: K_cir = {fmt(net.k_cir)} ({self.n.ref('kcir')})." if net.k_cir else "")
            self.house_speed(net, f"Зона {z['n']}, {SYS[s]}", self.d["net"]["v"])
            return self.val(f"zone{net.zone}:net_{s}", f"Зона {z['n']}", f"Потери в сети, {SYS[s]}", "head", net.total)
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

    def house_speed(self, net: house.Net, where: str, vmax: float) -> None:
        bad = [s for s in net.segs if s.pipe and s.v > vmax * 1.0001]
        if bad:
            self.check(WARN, f"v:house:{net.zone}:{net.sysm}", f"{where}: скорость в сети выше предела", "; ".join(f"{s.name}: DN {s.pipe.dn:g}, {fmt(s.v)} м/с" for s in bad[:3] if s.pipe), f"{fmt(vmax)} м/с", self.n.ref("v_pressure"), "Увеличьте диаметр в таблице участков.", "zones")

    def build_house(self) -> None:
        """Участки до диктующих приборов. Считаются всегда — на странице «Зоны» видно, что выйдет; в напоры идут, только если это включено."""
        d, r = self.d, self.r
        on = bool(d["net"]["on"])
        r.x["house"] = out = {}

        def v(key: str) -> Any:                              # выключенный расчёт не числит нормы использованными
            return self.n.v(key) if on else self.n.data[key]["value"]
        if not self.db.items("pipe"):
            return
        z0 = d["bld"]["z_pump"] + (d["ps"]["axis"] or 0)
        table, hot = v("alpha"), d["gvs"]["scheme"] == "closed"
        q_cir = v("circ_beta") * d["gvs"]["q_ht"] / 1000 / (4.2 * (d["gvs"]["dt"] or v("circ_dt"))) * LS if hot and d["gvs"]["q_ht"] else 0.0

        def pipes(mat: str) -> list[HY.Pipe]:
            return self.pipes(mat) or [HY.pipe_from(a) for a in self.tubes()]
        every = r.flows["hot"].q_s or 1.0
        for zr in r.zones:
            if zr.cold.q_s > 0:
                out[(zr.idx, "В1")] = house.path(d, zr.idx, "В1", zr.cold, table, pipes, v, z0)
            if hot and zr.hot.q_s > 0:
                k = 0.0
                if q_cir:                                    # доля циркуляции зоны — по её горячей воде
                    share = q_cir * min(zr.hot.q_s / every, 1.0)
                    tbl = v("kcir")
                    k = interp([[0.0, tbl[0][1]], *tbl], zr.hot.q_s / share) if share else 0.0
                out[(zr.idx, "Т3")] = house.path(d, zr.idx, "Т3", zr.hot, table, pipes, v, z0, (k, 0.0))
        if d["fire"]["on"]:
            by = fire_by_zones(d)
            for i, z in enumerate(d["zones"] if by else [None]):
                code = f"В2.{z['n']}" if z else "В2"
                out[(i, code)] = house.fire_path(d, i, code, z["z_pk"] if z else d["fire"]["z_pk"], r.x["q_pk"], pipes, v, z0)

    def heads(self) -> None:
        d, x, r = self.d, self.r.x, self.r
        tu, ps = d["tu"], d["ps"]
        z_axis = d["bld"]["z_pump"] + (ps["axis"] or 0)
        x["z_axis"] = z_axis
        x.update(dh_prv=0.0, dh_prv_f=0.0, cut=0.0, cut_f=0.0, prv_main=False)
        self.lost()
        self.build_house()
        hmax = tu["h_max"] if tu["h_max"] is not None else tu["h_gar"]
        x["h_net_max"] = hmax
        x["h_in_max"] = hmax - (z_axis - tu["z_ref"])
        if tu["h_max"] is None:
            self.check(INFO, "tu:hmax", "Максимальный напор в сети не задан — принят равным гарантированному", fmt(tu["h_gar"], 1) + " м", "", "", "Запросите максимальный напор у водоканала.", "tu")
        if tu["h_gar_fire"] > tu["h_gar"]:
            self.check(WARN, "tu:hfire", "Напор при пожаре больше хозяйственно-питьевого", fmt(tu["h_gar_fire"], 1) + " м", fmt(tu["h_gar"], 1) + " м", "", "Проверьте ТУ.", "tu")
        back = self.mark()
        self.zone_heads()
        any_pumps = any(z.pumped for z in r.zones)
        draw = any_pumps or x["fire_pumped"]                 # запрет отбора касается и пожарных насосов; малый напор проверяется у хоз.-питьевых
        nn = {**x["names"], "pumps": draw, "direct_ban": bool(tu["direct_ban"]), "h_in_min": x["h_in_min"] if any_pumps else self.n.v("h_reservoir"), "h_reservoir": self.n.v("h_reservoir"), "h_in_max": x["h_in_max"], "h_max_device": self.n.v("h_max_device")}
        need = self.rules.on("reservoir", nn, "насосная")
        x["reservoir"] = draw and (need if ps["reservoir"] == "auto" else ps["reservoir"] == "yes")
        if self.main_prv(nn):                              # регулятор меняет напор перед насосами: зоны считаются заново
            res = [a for a in self.rules.applied[back["applied"]:] if a["where"] in ("насосная", "после водомерного узла")]
            self.back(back)
            self.rules.applied += res
            self.main_prv_step()
            self.zone_heads()
            any_pumps = any(z.pumped for z in r.zones)
        x["names"]["reservoir"] = x["reservoir"]
        if d["fire"]["on"]:
            self.fire_equipment()
        if need and not x["reservoir"]:
            self.check(WARN, "ps:reservoir", "Резервуар перед насосами отключён, а по расчёту он нужен", "запрет прямого отбора" if tu["direct_ban"] else fmt(x["h_in_min"], 1) + " м на входе", f"не менее {fmt(self.n.v('h_reservoir'), 0)} м", self.n.ref("h_reservoir"), "Поставьте «по расчёту» или приложите согласование водоканала.", "ps")
        if not x["reservoir"]:
            lim = self.n.v("h_net_min")
            for on, h, code, t in ((any_pumps, x["h_in_min"], "net:rest", ""), (x["fire_pumped"], x["h_in_fire"], "fire:rest", " пожарными")):
                if on and h < lim:
                    self.check(ERROR if h < 0 else WARN, code, f"Перед{t} насосами разрежение: сеть не даст расчётный расход" if h < 0 else f"Остаточный напор перед{t} насосами ниже предела", fmt(h, 1) + " м", fmt(lim, 1) + " м", self.n.ref("h_net_min"), "Поставьте резервуар (страница «Насосная») или уменьшите потери до насосов: больше DN ввода и счётчика." if h < 0 else "Согласуйте с водоканалом или поставьте резервуар (страница «Насосная»).", "ps")
        if tu["h_max"] is not None and any_pumps and tu["h_max"] - tu["h_gar"] > self.n.v("h_vfd") and ps["control"] != "vfd":
            self.check(INFO, "ps:vfd", "Напор в сети колеблется больше 10 м: норма советует частотное регулирование", fmt(tu["h_max"] - tu["h_gar"], 1) + " м", fmt(self.n.v("h_vfd"), 0) + " м", self.n.ref("h_vfd"), "С мембранным баком допускается и без него. Бак программа посчитала.", "ps")
        for zr in r.zones:
            if not zr.pumped:
                self.step("Насосные установки", f"Зона {zr.n}: насосы не нужны", "H_нас = H_тр − H_гар", f"{fmt(zr.h_req)} − {fmt(tu['h_gar'], 1)}", f"{fmt(zr.h_req - tu['h_gar'])} м")
                lvl = ERROR if zr.h_req > tu["h_gar"] else INFO
                self.check(lvl, f"zone{zr.idx}:nopump", f"Зона {zr.n}: насосы не нужны" if lvl == INFO else f"Зона {zr.n}: напора сети не хватает, а насосы отключены", f"H_тр = {fmt(zr.h_req, 1)} м", f"H_гар = {fmt(tu['h_gar'], 1)} м", "ТЗ, п. 4.4",
                           "" if lvl == INFO else "Поставьте питание «по расчёту» или «насосы».", "zones")
                continue
            self.pump_zone(zr)
        self.fire_pumps()

    def lost(self) -> None:
        """Потери от сети до насосов, в том числе в регуляторе и то, что он срезал; напор перед насосами."""
        x, tu = self.r.x, self.d["tu"]
        x["up"] = x["dh_in"] + x["dh_m"] + x["dh_node"] + x["dh_wt"] + x["dh_prv"] + x["cut"]
        x["up_f"] = x["dh_in_f"] + x["dh_m_f"] + x["dh_node"] + x["dh_prv_f"] + x["cut_f"]
        x["h_in_min"] = tu["h_gar"] - (x["z_axis"] - tu["z_ref"]) - x["up"]
        x["h_in_fire"] = tu["h_gar_fire"] - (x["z_axis"] - tu["z_ref"]) - x["up_f"]

    # ---------------------------------------------------------------- регуляторы давления
    def mark(self) -> dict[str, int]:
        """Точка возврата: сколько уже записано шагов, проверок, групп."""
        r, x = self.r, self.r.x
        return {"steps": len(r.steps), "vals": len(r.vals), "journal": len(r.journal), "groups": len(r.groups), "applied": len(self.rules.applied), **{k: len(x.get(k, [])) for k in ("no_pn", "pn_checks", "unverified_equipment")}}

    def back(self, m: dict[str, int]) -> None:
        for k in ("steps", "vals", "journal", "groups"):
            del getattr(self.r, k)[m[k]:]
        del self.rules.applied[m["applied"]:]
        for k in ("no_pn", "pn_checks", "unverified_equipment"):
            if k in self.r.x:
                del self.r.x[k][m[k]:]

    def prv_rec(self, key: str, dn: float) -> dict | None:
        """Запись регулятора: выбранная инженером, иначе из базы на диаметр трубы. По ней берётся Kv."""
        items = [a for a in self.db.items("prv") if a.get("kv")]
        ed = self.p.elements.get(key, {})
        mine = next((a for a in items if a["model"] == ed.get("model") and a["maker"] == ed.get("maker")), None)
        return mine or next((a for a in items if a["dn"] == dn), None)

    @staticmethod
    def prv_loss(rec: dict | None, q: float) -> float | None:
        """Потери в полностью открытом регуляторе: Δh = (Q/Kv)², бар → м."""
        return None if rec is None else (q / M3H / rec["kv"]) ** 2 * 1e5 / (P.RHO * P.G)

    def main_prv(self, nn: dict[str, Any]) -> bool:
        """Нужен ли регулятор после водомерного узла. Сам он не должен отнимать у насосов гарантированный напор."""
        d, x = self.d["inlet"], self.r.x
        lim = self.n.v("h_max_device")
        ps = self.pipes(self.d["pref"]["mat"]) or self.pipes(d["mat"])
        x["main_pipe"] = max(HY.choose(ps, x["q_in"], 1.5) or max(ps, key=lambda t: t.d), HY.choose(ps, x["q_in"] + x["q_fire"], 3.0) or max(ps, key=lambda t: t.d), key=lambda t: t.d)
        if x["reservoir"] or d["prv"] == "no":
            return False
        rec = self.prv_rec("prv_main", x["main_pipe"].dn)
        dh, dhf = self.prv_loss(rec, x["q_in"]), self.prv_loss(rec, x["q_in"] + x["q_fire"])
        top = d["prv_set"] or lim
        if d["prv"] == "auto" and not (x["h_in_min"] - (dh or 0) <= top and self.rules.on("prv_main", nn, "после водомерного узла")):
            return False
        x.update(prv_main=True, prv_set=top, prv_rec=rec, dh_prv=dh or 0.0, dh_prv_f=(dhf or 0.0) if x["q_fire"] else 0.0)
        self.lost()
        x["cut"], x["cut_f"] = max(x["h_in_min"] - top, 0.0), max(x["h_in_fire"] - top, 0.0)
        self.lost()
        x["h_in_max"] = min(x["h_in_max"], top)
        x["h_net_max"] = x["h_in_max"] + (x["z_axis"] - self.d["tu"]["z_ref"])
        return True

    def main_prv_step(self) -> None:
        x = self.r.x
        rec, sec = x["prv_rec"], "Регуляторы давления"
        if rec is None:
            self.no_kv("prv:loss", "Регулятор после водомерного узла", x["main_pipe"].dn)
        else:
            for t, q, dh in (("", x["q_in"], x["dh_prv"]), (" при пожаре", x["q_in"] + x["q_fire"], x["dh_prv_f"])):
                if dh:
                    self.step(sec, f"Потери в регуляторе после водомерного узла{t}", "Δh = (Q/Kv)²", f"({fmt(q / M3H, 1)}/{fmt(rec['kv'], 1, True)})² бар", f"{fmt(dh)} м", "", f"Kv — {rec['maker']} {rec['model']}. Входят в требуемый напор.")
        self.step(sec, "Настройка регулятора после водомерного узла", "H_нас ≤ H_пред", f"до регулятора до {fmt((self.d['tu']['h_max'] if self.d['tu']['h_max'] is not None else self.d['tu']['h_gar']) - (x['z_axis'] - self.d['tu']['z_ref']), 1)} м",
                  f"{fmt(x['prv_set'], 1)} м ({fmt(x['prv_set'] / M_PER_MPA)} МПа)", self.n.ref("h_max_device"), f"Срезает {fmt(x['cut'], 1)} м гарантированного напора: на столько больше напор насосов." if x["cut"] else "")

    def no_kv(self, code: str, title: str, dn: float) -> None:
        self.check(WARN, code, f"{title}: потери не посчитаны", f"DN {dn:g}", "нужен Kv", "", "В базе нет регулятора такого диаметра. Добавьте его или внесите потери в «Потери в обвязке насосной».", "db")

    def zone_heads(self) -> None:
        """Требуемые напоры зон и ВПВ: каким зонам нужны насосы."""
        d, x, r = self.d, self.r.x, self.r
        tu, up = d["tu"], x["up"]
        closed = d["gvs"]["scheme"] == "closed"
        for zr, z in zip(r.zones, d["zones"], strict=True):
            zr.z_dev, zr.h_free, zr.reserve = z["z"], z["h_free"], z["reserve"]
            nm = f"Зона {z['n']}"
            zr.h_net = zr.loss["c"] = self.net_loss(z, "c")
            hint = self.hint(f"zone{zr.idx}")
            common = up + hint + zr.dh_own
            zr.dh_common = common - x["cut"]                 # срезанное регулятором — не потери: с расходом не меняется
            rd = x["dh_prv"] + x["cut"]
            geo = z["z"] - tu["z_ref"]
            txt = f"({elev(z['z'])} − ({elev(tu['z_ref'])})) + {fmt(x['dh_in'])} + {fmt(x['dh_m'] + zr.dh_own)} + {fmt(x['dh_wt'])}{f' + {fmt(rd)}' if rd else ''} + {{to}} + {fmt(hint + x['dh_node'])} + {{net}} + {fmt(z['h_free'], 1)}"
            f = "H_тр = (z_пр − z_ТУ) + Δh_ввод + Δh_сч + Δh_вп" + (" + Δh_рд" if rd else "") + " + Δh_то + Δh_обв + Δh_сеть + H_св"
            zr.h_c = self.val(f"zone{zr.idx}:h_c", nm, "Требуемый напор, В1", "head", geo + common + zr.h_net + z["h_free"])
            self.step("Требуемые напоры", f"{nm}: требуемый напор, В1", f, txt.format(to="0", net=fmt(zr.h_net)), f"{fmt(zr.h_c)} м", self.n.ref("h_free"))
            zr.h_req, zr.lead = zr.h_c, "В1"
            if closed:
                net = zr.loss["h"] = self.net_loss(z, "h")
                zr.h_t = self.val(f"zone{zr.idx}:h_t", nm, "Требуемый напор, Т3", "head", geo + common + d["gvs"]["dh_hx"] + zr.dh_gvs + net + z["h_free"])
                self.step("Требуемые напоры", f"{nm}: требуемый напор, Т3", f, txt.format(to=fmt(d["gvs"]["dh_hx"] + zr.dh_gvs), net=fmt(net)), f"{fmt(zr.h_t)} м", self.n.ref("h_free"))
                if zr.h_t > zr.h_c:
                    zr.h_req, zr.lead, zr.h_net = zr.h_t, "Т3", net + d["gvs"]["dh_hx"] + zr.dh_gvs
            if z["h_free"] < self.n.v("h_free") - 1e-9:
                self.check(WARN, f"zone{zr.idx}:hfree", f"{nm}: свободный напор меньше нормы", fmt(z["h_free"], 1) + " м", fmt(self.n.v("h_free"), 1) + " м", self.n.ref("h_free"), "Обоснуйте паспортами приборов.", "zones")
            zn = {**x["names"], "supply": z["supply"], "h_req": zr.h_req, "h_gar": tu["h_gar"]}
            zr.pumped = self.rules.on("zone_pumps", zn, nm.lower())
        self.fire_heads()

    def fire_heads(self) -> None:
        """Требуемый напор ВПВ: для здания или для каждой зоны, если у зон свои пожарные насосы."""
        d, x, tu = self.d, self.r.x, self.d["tu"]
        x.update(fire_pumped=False, fire_zones=[], fire_lines=1, fire_heads=0, fire_test=False, fire_bypass=False)
        fr = d["fire"]
        if not fr["on"]:
            return
        if fire_by_zones(d):
            fz = [FireZone(f"fire{i}", f"В2.{z['n']}", f"зона {z['n']}", z["z_pk"], z["z_pk_low"], z["h_pk_net"]) for i, z in enumerate(d["zones"])]
        else:
            fz = [FireZone("fire", "В2", "", fr["z_pk"], fr["z_low"], fr["h_net"])]
        x["fire_zones"] = fz
        rd = x["dh_prv_f"] + x["cut_f"]
        for i, f in enumerate(fz):
            net = x["house"].get((i, f.code)) if d["net"]["on"] and d["net"]["fire"] else None
            if net:
                self.step("Сеть дома", f"{f.code}: потери до диктующего ПК, эт. {net.f2}", "Δh = Σ λ·L/d·(1 + k_м)·v²/2g", house.text(net), f"{fmt(net.total)} м", self.n.ref("k_local_fire"), "Весь расход струй пропущен по одному пути — это запас.")
                self.house_speed(net, f.code, self.n.v("v_fire"))
                f.h_net = self.val("h_fire_net" + ("" if f.key == "fire" else ":" + f.key), "Пожаротушение", f"Потери в сети {f.code}", "head", net.total)
        for f in fz:
            hint = self.hint(f.key)
            lost = x["up_f"] + hint
            sfx = "" if f.key == "fire" else ":" + f.key
            f.h_req = self.val("h_fire" + sfx, "Пожаротушение", f"Требуемый напор {f.code}", "head", (f.z_pk - tu["z_ref"]) + lost + f.h_net + x["h_pk"])
            self.step("Требуемые напоры", f"{f.code}: требуемый напор при пожаре", "H_тр = (z_ПК − z_ТУ) + Δh_ввод + Δh_сч" + (" + Δh_рд" if rd else "") + " + Δh_обв + Δh_сеть + H_ПК",
                      f"({elev(f.z_pk)} − ({elev(tu['z_ref'])})) + {fmt(x['dh_in_f'])} + {fmt(x['dh_m_f'])}{f' + {fmt(rd)}' if rd else ''} + {fmt(x['dh_node'] + hint)} + {fmt(f.h_net)} + {fmt(x['h_pk'])}",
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
        x["fire_bypass"] = bool(fr["bypass"]) and x["fire_pumped"] and not x["reservoir"]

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
        up = x["up"] if x["reservoir"] else 0.0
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
        if curve and off_zone(ch.metrics["zone"]):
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
        h_in = (d["ps"]["tank_level"] or 0) if x["reservoir"] else x["h_in_fire" if g.fire else "h_in_min"]
        h_in -= self.hints.get(g.key + ":in", 0.0)           # всасывающая сторона обвязки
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
        """Насосы В2. Если без расхода давление у нижнего ПК выше предела, за насосами ставится регулятор, и насосы подбираются с его потерями."""
        d, x, fr = self.d, self.r.x, self.d["fire"]
        back, had = self.mark(), "fire_group" in x
        g = self.fire_group(f)
        top = self.fire_static(f)
        lim = self.n.v("fire_static_joint" if fr["system"] == "joint" else "fire_static_sep") * M_PER_MPA
        if fr["prv"] == "auto" and f.z_low is not None and top + x["z_axis"] - f.z_low > lim and g.pressure:
            rec = self.prv_rec(f.key + ".prv", g.pressure.dn)
            dh = self.prv_loss(rec, g.q)
            f.prv_set = lim - (x["z_axis"] - f.z_low)
            f.prv_dh = dh or 0.0
            self.back(back)
            if not had:
                x.pop("fire_group", None)
            g = self.fire_group(f)
            h_in = x["h_in_fire"] if not x["reservoir"] else (d["ps"]["tank_level"] or 0)
            work = h_in + g.h - f.prv_dh                    # нужно на выходе при пожаре
            title = f"Регулятор после насосов {f.code}"
            if work > f.prv_set + 1e-6:                     # настройка ниже нужного напора: регулятор оставит верхние ПК без воды
                need = work + x["z_axis"] - f.z_low
                self.back(back)
                f.prv_set, f.prv_dh = None, None
                if not had:
                    x.pop("fire_group", None)
                g = self.fire_group(f)
                self.check(WARN, f.key + ":zones", f"{f.code}: регулятор после насосов не поможет", f"верхнему ПК нужно, чтобы у нижнего было {fmt(need / M_PER_MPA)} МПа", fmt(lim / M_PER_MPA) + " МПа", self.n.ref("fire_static_joint" if fr["system"] == "joint" else "fire_static_sep"), "Разделите пожарный водопровод на зоны." if fr["system"] != "joint" else "Сделайте систему В2 раздельной: у неё предел выше, и её можно делить на зоны.", "fire")
            else:
                if rec is None:
                    self.no_kv(f.key + ":prvloss", title, g.pressure.dn if g.pressure else 0)
                else:
                    self.step("Регуляторы давления", f"{title}: потери", "Δh = (Q/Kv)²", f"({fmt(g.q / M3H, 1)}/{fmt(rec['kv'], 1, True)})² бар", f"{fmt(f.prv_dh)} м", "", f"Kv — {rec['maker']} {rec['model']}. Входят в напор насосов.")
                self.step("Регуляторы давления", f"{title}: настройка", "H = H_пред − (z_нас − z_ПК)", f"{fmt(lim, 1)} − ({elev(x['z_axis'])} − ({elev(f.z_low)}))", f"{fmt(f.prv_set, 1)} м ({fmt(f.prv_set / M_PER_MPA)} МПа)", "СП 10.13130.2020, п. 13.12–13.15")
                self.check(INFO, f.key + ":prv", f"{f.code}: после насосов поставлен регулятор давления", f"{fmt(f.prv_set / M_PER_MPA)} МПа", fmt(lim / M_PER_MPA) + " МПа у нижнего ПК", "СП 10.13130.2020, п. 13.12", "", "fire")
        if fr["jockey"]:
            f.jockey = self.jockey(f, g)

    def fire_static(self, f: FireZone) -> float:
        """Напор за насосами при нулевой подаче, на оси насосов."""
        x = self.r.x
        assert f.group is not None
        top = (x["h_in_max"] if not x["reservoir"] else (self.d["ps"]["tank_level"] or 0)) + max(f.group.dead, f.jockey.dead if f.jockey else 0.0)
        return top if f.prv_set is None else min(top, f.prv_set)

    def fire_group(self, f: FireZone) -> PumpGroup:
        d, x, tu, fr = self.d, self.r.x, self.d["tu"], self.d["fire"]
        sfx = "" if f.key == "fire" else ":" + f.key
        gar, z0 = self.base_head(tu["h_gar_fire"])
        up = x["up_f"] if x["reservoir"] else 0.0
        rd = f.prv_dh or 0.0
        h = self.val("h_fire_pump" + sfx, "Пожаротушение", f"Напор насосов {f.code}", "head", f.h_req + rd - up - (z0 - tu["z_ref"]) - gar + (fr["reserve"] or 0))
        more = {"joint": x["q_in"], "aupt": d["aupt"]["q"]}.get(fr["system"], 0)
        q = self.val("q_fire_pump" + sfx, "Пожаротушение", f"Подача насосов {f.code}", "flow_s", x["q_pk"] + more, 2)
        self.step("Насосные установки", f"{f.code}: напор насосов", "H_нас = H_тр" + (" + Δh_рд" if rd else "") + " − H_гар + H_зап", f"{fmt(f.h_req)}{f' + {fmt(rd)}' if rd else ''} − {fmt(up + (z0 - tu['z_ref']) + gar)} + {fmt(fr['reserve'] or 0, 1)}", f"{fmt(h)} м", "ТЗ, п. 4.4",
                  {"joint": "Объединённая система: подача равна сумме хозяйственно-питьевого и пожарного расходов.", "aupt": "Совмещённая система: подача равна сумме расходов ВПВ и АУПТ."}.get(fr["system"], ""))
        self.reserve_check(f.key, f.code, fr["reserve"], h, "fire")
        dyn = f.h_net + x["up_f"] - x["cut_f"] + rd + self.hint(f.key)
        g = PumpGroup(f.key, f.code, f"Насосная установка {'АПТ и ВПВ' if fr['system'] == 'aupt' else 'ВПВ'} {f.code}", q, max(h, 0.1), 1, d["ps"]["n_res_fire"], P.System(max(h, 0.1) - dyn, dyn / q ** 2), False, t=d["gvs"]["t_cold"] or 5)
        f.group = g
        x.setdefault("fire_group", g)
        self.pump_group(g, h_gar=tu["h_gar_fire"], q_other=x["q_in"])
        return g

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
            self.night(zr, g)
            return
        p_min, p_max = h_in + g.h + 10.33, h_in + g.h + (d["p_low"] or 10) + 10.33
        n, b = self.n.v("starts"), self.n.v("tank_b")
        stop = g.h + (d["p_low"] or 10)
        if g.dead and g.dead < stop - 1e-6:
            self.check(WARN, f"zone{zr.idx}:stop", f"{nm}: насос не дожмёт до давления отключения", f"напор без расхода {fmt(g.dead, 1)} м", f"{fmt(g.h, 1)} + {fmt(d['p_low'] or 10, 1)} м", "", f"Насосы не выключатся по давлению. Уменьшите «Снижение напора до включения» до {fmt(max(int(g.dead - g.h), 1), 0)} м или возьмите насос с большим напором.", "ps")
        g.tank_w, v = P.tank_volume(g.q / g.n_work, n, p_min / p_max, b)
        g.tank_v = self.val(f"zone{zr.idx}:tank", nm, "Объём бака", "volume_l", v, 0)
        self.step("Мембранный бак", f"{nm}: объём бака", "W = q_sp/(4n); V = W·B/(1 − A)", f"q_sp = {fmt(g.q / g.n_work / M3H, 1)} м³/ч; n = {fmt(n, 0)}; A = {fmt(p_min, 1)}/{fmt(p_max, 1)} = {fmt(p_min / p_max, 3)}; B = {fmt(b, 1)}",
                  f"W = {fmt(g.tank_w * 1000, 0)} л; V = {fmt(v * 1000, 0)} л", self.n.ref("tank_b"))

    def night(self, zr: ZoneRes, g: PumpGroup) -> None:
        """Наименьший расход зоны против наименьшей подачи насоса; чем закрыть разницу: сном с баком или малым насосом."""
        d, x, nm = self.d["ps"], self.r.x, f"Зона {zr.n}"
        key, sec = f"zone{zr.idx}", "Работа насосов ночью"
        fl = zr.tot if self.d["gvs"]["scheme"] != "open" else zr.cold
        base = [a.tot if self.d["gvs"]["scheme"] != "open" else a.cold for a in self.r.zones]
        every = sum(a.q_t for a in base)
        q = x["q_min"] * (fl.q_t / every if every else zr.q / sum(a.q for a in self.r.zones))      # доля зоны в наименьшем расходе здания
        q = self.val(f"{key}:q_night", nm, "Минимальный часовой расход", "flow_h", q, 3)
        rec = zr.pos.chosen.rec if zr.pos and zr.pos.chosen else {}
        nom = (rec.get("q") or g.q / g.n_work / M3H) * M3H
        curve = pump_curve(rec) if rec else None
        low = d["q_low"] or (rec["qlow"] * M3H if rec.get("qlow") else None)
        ratio = 1.0
        if curve:                                              # обороты, при которых насос держит напор на ночном расходе
            ratio = min(max(g.h / P.shutoff(curve), 0.0) ** 0.5, 1.0)
        n = zr.night = reserve.Night(q, low if low is not None else self.n.v("pump_qmin") * nom * ratio, max(min((a for a, _ in rec.get("qh") or [] if a > 0), default=nom / M3H / 2) * M3H, 2 * q), ratio, low is not None, d["night"], out=zr.h_out, starts=d["starts"] or self.n.v("starts"), b=self.n.v("tank_b"))
        n.spare = zr.h_net                                     # потери в сети и теплообменнике ночью близки к нулю
        n.drop = d["night_drop"] or min(self.n.v("night_drop"), max(round(n.spare - 0.05, 1), 1.0))
        g.tank_v = d["tank_v"]
        self.step(sec, f"{g.title}: наименьшая подача насоса", "Q_min по паспорту" if n.known else "Q_min = k·Q_ном·n", "задана" if n.known else f"{fmt(self.n.v('pump_qmin') * 100, 0)} %·{fmt(nom / M3H, 1)} м³/ч·{fmt(ratio)}", f"{fmt(n.q_low / M3H)} м³/ч; ночью нужно {fmt(q / M3H, 3)} м³/ч", "" if n.known else self.n.ref("pump_qmin"),
                  "" if n.known else "Доля номинальной подачи — допущение. Наименьшую подачу подтверждает изготовитель насоса.")
        if not n.bad:
            return
        fact, lim = f"{fmt(q / M3H)} м³/ч", f"не меньше {fmt(n.q_low / M3H)} м³/ч" + ("" if n.known else " (допущение)")
        if n.way == "none":
            self.check(WARN, f"{key}:night", f"{nm}: ночью насос работает на недопустимо малой подаче", fact, lim, "", "Выберите режим сна с баком или малый ночной насос, иначе приложите подтверждение изготовителя.", "ps")
            return
        if n.way == "small":
            zr.small = self.small_pump(zr, g, n)
            return
        reserve.tank(n)
        n.v = self.val(f"{key}:tank", nm, "Объём бака для ночного режима, не меньше", "volume_l", n.v, 0)
        self.step(sec, f"{g.title}: бак для режима сна", "W = q·(1 − q/q_нап)/n; V = W·B/(1 − A)", f"q = {fmt(q / M3H, 3)}; q_нап = {fmt(n.q_fill / M3H, 1)} м³/ч; n = {fmt(n.starts, 0)}; A = {fmt(n.on + reserve.ATM, 1)}/{fmt(n.out + reserve.ATM, 1)}; B = {fmt(n.b, 1)}", f"W = {fmt(n.w * 1000, 0)} л; V = {fmt(n.v * 1000, 0)} л", self.n.ref("tank_b"),
                  f"Насос включается при {fmt(n.on / M_PER_MPA)} МПа, отключается при {fmt(n.out / M_PER_MPA)} МПа. Давление падает не больше, чем на потери в сети, которых ночью нет: {fmt(n.spare, 1)} м.")
        if g.tank_v is None:
            g.tank_v, g.tank_w = min((a["v"] / 1000 for a in self.db.items("tank") if a.get("v") and a["v"] / 1000 >= n.v - 1e-9), default=n.v), n.w          # ближайший больший из базы
        elif g.tank_v < n.v - 1e-6:
            self.check(WARN, f"{key}:tank", f"{nm}: бак меньше, чем нужно ночью", f"{fmt(g.tank_v * 1000, 0)} л", f"{fmt(n.v * 1000, 0)} л при {fmt(n.starts, 0)} включениях в час", self.n.ref("tank_b"), "Очистите объём бака: программа возьмёт расчётный. Или разрешите больше включений.", "ps")
        if n.drop > n.spare + 1e-6:
            self.check(WARN, f"{key}:drop", f"{nm}: ночью верхним приборам не хватит напора", f"падение {fmt(n.drop, 1)} м", f"не больше {fmt(n.spare, 1)} м", "", "Уменьшите «Падение давления ночью».", "ps")
        self.check(INFO, f"{key}:sleep", f"{nm}: ночью насосы уходят в сон, воду держит бак {fmt(g.tank_v * 1000, 0)} л", fact, lim, self.n.ref("starts"), "Включение и отключение — в карте настроек.", "ps")

    def small_pump(self, zr: ZoneRes, main: PumpGroup, n: reserve.Night) -> PumpGroup:
        """Малый насос на ночной расход вместо режима сна."""
        key, q = f"night{zr.idx}", max(2 * n.q, 1.0 * M3H)
        g = PumpGroup(key, main.sysm, f"Ночной насос {main.sysm}", q, main.h, 1, 0, P.System(main.h, 0.0), True, t=main.t)
        self.step("Работа насосов ночью", f"{main.sysm}: малый ночной насос", "q = 2·q_мин, не меньше 1 м³/ч; H = H_нас", f"2·{fmt(n.q / M3H, 3)}", f"q = {fmt(q / M3H, 1)} м³/ч; H = {fmt(main.h, 1)} м")
        pos = Position(key, "pump", g.title, {"q": q, "h": g.h, "n_work": 1, "n_res": 0})
        top = self.r.x["h_in_max"] if not self.r.x["reservoir"] else 0.0
        ch = self.finish(pos, [pump_option(a, g, top) for a in self.db.items("pump") if a.get("series") != "RW"], lambda a: pump_option(a, g, top), self.d["pref"]["pump"])
        if ch is None:
            self.check(WARN, key + ":nopump", f"{g.title}: в базе нет подходящего", f"{fmt(q / M3H, 1)} м³/ч; {fmt(g.h, 1)} м", "", "", "Запросите подбор или возьмите режим сна с баком.", "select")
        else:
            g.p_motor, g.point = ch.rec.get("n"), ch.metrics.get("point")
            g.dead = P.shutoff(pump_curve(ch.rec) or [[0, g.h]])
            if not ch.ok:
                self.check(WARN, key + ":bad", f"{g.title}: {ch.rec['model']} не подходит", "; ".join(ch.reasons), "", "", "Выберите другой насос.", "select")
        g.branch = g.suction = g.pressure = self.pick(self.d["pref"]["mat"], q, self.n.v("v_pressure"), g.title)
        self.r.groups.append(g)
        return g

    def tank_room(self) -> None:
        """Объём и размеры приёмного резервуара."""
        d, x, ps, tu = self.d, self.r.x, self.d["ps"], self.d["tu"]
        zs = [z for z in self.r.zones if z.pumped]
        whole = len(zs) == len(self.r.zones)                   # зоны на напоре сети воду из резервуара не берут
        fl = [(z.tot if d["gvs"]["scheme"] != "open" else z.cold) for z in zs]
        q_t = x["q_in_t"] if whole else sum(f.q_t or f.q_hr / 2 for f in fl)
        q_hr = x["q_in_hr"] if whole else sum(z.q_hr for z in zs)
        fill = ps["res_fill"] or tu["q_hr"] or tu["q_day"] or q_t * 1.2
        hours = ps["res_hours"] or self.n.v("fire_hours") * 3600
        t = reserve.Tank(q_t, max(q_hr, q_t), fill, n=ps["res_n"] or 2, level=ps["res_level"] or 1.6, width=ps["res_w"] or 2.0)
        sec, fire = "Резервуар", 0.0
        if x["fire_pumped"]:
            aupt = d["aupt"]["q"] * d["aupt"]["time"] if d["aupt"]["on"] and d["fire"]["system"] == "aupt" else 0.0
            fire = max(x["q_pk"] * hours + aupt - (fill * hours if ps["res_top"] else 0.0), 0.0)
        x["tank"] = reserve.reservoir(t, fire, self.n.v("starts_open"), self.n.v("tank_b_open"))
        if q_t:
            kmax, k = t.q_hr / t.q_t, t.fill / t.q_t
            self.step(sec, "Регулирующий объём", "φ = 1 − K_п + (K − 1)·(K_п/K)^(K/(K−1)); W = φ·24·q_ср" if k < kmax else "W = q/(4n)", f"K = {fmt(kmax)}; K_п = {fmt(max(k, 1.0))}; φ = {fmt(t.phi, 3)}; q_ср = {fmt(t.q_t / M3H)} м³/ч", f"{fmt(t.w, 1)} м³", "СП 30.13330.2020, п. 14.8, 14.9", "Формула сверена с таблицей прил. Д при K = 2; 2,5; 3.")
        if fire:
            self.step(sec, "Пожарный запас", "W₁ = q_ВПВ·t" + (" − q_сети·t" if ps["res_top"] else ""), f"{fmt(x['q_pk'] / LS, 1)} л/с·{fmt(hours / 3600, 1)} ч", f"{fmt(fire, 1)} м³", self.n.ref("fire_hours"))
        self.step(sec, "Объём и размеры", "V = B·W + W₁", f"{fmt(self.n.v('tank_b_open'), 1)}·{fmt(t.w, 1)} + {fmt(fire, 1)}", f"{fmt(t.v, 1)} м³: {t.text}", self.n.ref("tank_b_open"))
        if not t.enough:
            self.check(ERROR, "res:fill", "Сеть не успевает наполнять резервуар", fmt(fill / M3H) + " м³/ч", f"не меньше {fmt(q_t / M3H)} м³/ч", "СП 30.13330.2020, п. 14.9", "Уточните расход, который даёт сеть, или запросите больший по ТУ.", "ps")
        if t.hours > self.n.v("water_age"):
            self.check(WARN, "res:age", "Вода в резервуаре застаивается", f"обмен за {fmt(t.hours, 0)} ч", f"{fmt(self.n.v('water_age'), 0)} ч", self.n.ref("water_age"), "Уменьшите пожарный запас: подтвердите пополнение во время пожара или отделите пожарный резервуар.", "ps")
        self.check(INFO, "res:volume", f"Резервуар: {t.text}", f"всего {fmt(t.v, 1)} м³", "", "СП 30.13330.2020, раздел 14", "На плане помещения он условный. Размеры и массу программа отдаёт в задания АР и КР.", "ps")

    def disks(self) -> None:
        """Отверстия диафрагм у пожарных кранов с избытком давления."""
        d, x, fr = self.d, self.r.x, self.d["fire"]
        rows = x.get("pk_rows", [])
        x["disks"] = []
        if not (fr["on"] and fr["cut"] == "disk" and any(a["over"] for a in rows)):
            return
        one = fr["n_floor"] or (max(-(-fr["n_pk"] // max(d["bld"]["floors"], 1)), 1) if fr["n_pk"] else fr["jets"])
        lim = self.n.v("pk_h_max") * M_PER_MPA
        out = x["disks"] = reserve.disks(rows, x["h_pk"], lim, float(fr["dn"]), fr["q_jet"], fr["disk_n"] or int(self.n.v("disk_floors")), lambda n: n * one)
        x["disk_note"] = "" if fr["n_floor"] else f"принято по {one} ПК на этаже"
        for a in out:
            self.step("Внутренний противопожарный водопровод", f"Диафрагмы {a.code}, эт. {ranges(a.floors)}", "Δh = ζ·v²/2g; ζ = (1 − f + 0,707·√(1 − f))²/f²; f = (d/D)²", f"D = {fmt(fr['dn'], 0)} мм; q = {fmt(fr['q_jet'] / LS, 1)} л/с; гасить не больше {fmt(a.dh + a.left[0] - x['h_pk'], 1)} м", f"d = {fmt(a.d, 1)} мм, гасит {fmt(a.dh, 1)} м, у кранов остаётся {fmt(a.left[0] / M_PER_MPA)}–{fmt(a.left[1] / M_PER_MPA)} МПа", "СП 10.13130.2020, п. 7.5, прил. Б",
                      "Отверстие — по верхнему этажу группы. Формула сверена с номограммой прил. Б в двух точках.")

    def plan(self, pl: Any, text: Any) -> None:
        """Что расчёт взял из плана помещения и что плану мешает."""
        from .room import approved
        d, x = self.d, self.r.x
        known = bool(d["room"]["l"] and d["room"]["w"])
        if known and d["ps"]["h_int"] is None:
            for g in [a.group for a in self.r.zones if a.group] + [f.group for f in x["fire_zones"] if f.group]:
                lo = pl.loss.get(g.key)
                if lo:
                    self.step("Обвязка насосной", f"{g.sysm}: потери по плану помещения", "Δh_обв = Σ(λ·l/d + Σζ)·v²/2g + Σ(Q/Kv)²", text(lo) + f" = {fmt(lo.total)}", f"{fmt(x['hint'][g.key], 1)} м", "", "; ".join(t for t, _ in lo.parts) + ". Округлено вверх до 0,1 м.")
        hard = [a for a in pl.problems if a.level == "clash"]
        if hard:
            self.check(ERROR, "room:clash", f"Коллизии в помещении: {len(hard)}", "; ".join(a.text for a in hard[:3]), "не допускаются", "", "Передвиньте отмеченное на плане или нажмите «Расставить заново».", "room")
        bad = [a for a in pl.problems if a.level == "norm"]
        if bad and (known or d["room"]["sheet"]):
            self.check(WARN, "room:pass", f"План размещения: нарушено проходов — {len(bad)}", bad[0].text, "", bad[0].ref, "Передвиньте агрегаты на плане или измените размеры помещения.", "room")
        if known and d["room"]["bom"] and pl.bom and not approved(self.p, pl):
            self.check(INFO, "room:draft", "План не утверждён: трубы, фитинги и крепления в спецификации — предварительные", "", "", "", "Посмотрите план на странице «Помещение» и утвердите его.", "room")
        if known and d["room"]["bom"] and self.p.pipes:
            self.check(WARN, "room:pipes", "Трубы посчитаны по плану и ещё вписаны вручную", f"вручную: {len(self.p.pipes)}", "", "", "Удалите ручные строки на странице «Документы» или снимите галочку «Трубы, фитинги и крепления по плану».", "room")

    # ---------------------------------------------------------------- 4.10 давления, 4.7 ПК, 4.8 циркуляция
    def pressures(self) -> None:
        d, x, r = self.d, self.r.x, self.r
        lim = self.n.v("h_max_device")
        za, zref = x["z_axis"], d["tu"]["z_ref"]
        for zr, z in zip(r.zones, d["zones"], strict=True):
            if z["z_low"] is None:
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
            self.zone_regs(zr, z, low, lim)
        x["ps_bypass"] = bool(d["ps"]["bypass"]) and any(z.pumped for z in r.zones)
        if x["ps_bypass"] and x["reservoir"]:
            x["ps_bypass"] = False
            self.check(INFO, "ps:bypass", "Обводной линии вокруг насосов нет: перед ними резервуар с разрывом струи", "", "", "", "Вода из сети в обход резервуара — это прямой отбор.", "ps")
        for title, h, pn in x.get("pn_checks", []):
            if h > pn:
                self.check(ERROR, "pn:" + title, f"{title}: давление выше PN оборудования или труб", fmt(h / M_PER_MPA, 2) + " МПа", fmt(pn / M_PER_MPA, 2) + " МПа", "ТЗ, п. 4.10", "Повысьте класс давления или измените зонирование.", "pref")
        pipe = x["inlet_pipe"]
        h_net = (d["tu"]["h_max"] if d["tu"]["h_max"] is not None else d["tu"]["h_gar"]) + zref - d["inlet"]["z"]
        if h_net > pipe.pn / 10 * M_PER_MPA:
            self.check(ERROR, "pn:inlet", "Давление во вводе выше PN трубы", fmt(h_net / M_PER_MPA, 2) + " МПа", fmt(pipe.pn / 10, 2) + " МПа", "ТЗ, п. 4.10", "Выберите другую трубу.", "inlet")
        self.hydrants()

    def zone_regs(self, zr: ZoneRes, z: dict, low: float, lim: float) -> None:
        """Чем снизить давление у нижних приборов: общим регулятором зоны или регуляторами по этажам."""
        d, x = self.d, self.r.x
        za, sec, g = x["z_axis"], "Регуляторы давления", zr.group if zr.pumped else None
        out = low + z["z_low"] - za                             # напор на выходе без расхода, на оси насосов
        need = (zr.h_out - zr.reserve if g else zr.h_req + d["tu"]["z_ref"] - x["up"] - zr.dh_own - self.hint(f"zone{zr.idx}") - za) + za - z["z_low"]
        code = "В1" if len(d["zones"]) == 1 else f"В1.{zr.n}"
        # с частотным приводом насосы сами держат заданный напор — общий регулятор за ними ничего не даст
        zr.prv = not (g and g.vfd) and self.rules.on("zone_prv", {**x["names"], "h_low": low, "h_low_need": need, "h_max_device": lim}, f"зона {zr.n}")
        if zr.prv:
            zr.prv_set = need - za + z["z_low"]
            dn = g.pressure.dn if g and g.pressure else (HY.choose(self.pipes(d["pref"]["mat"]), zr.q, 1.5) or x["main_pipe"]).dn
            rec = self.prv_rec(f"zone{zr.idx}.prv", dn)
            zr.prv_dh = self.prv_loss(rec, zr.q)
            title = f"Регулятор на зоне {zr.n}"
            self.step(sec, f"{title}: настройка", "H = H_тр на выходе", f"у нижнего прибора было {fmt(low, 1)} м, станет {fmt(need, 1)} м", f"{fmt(zr.prv_set, 1)} м ({fmt(zr.prv_set / M_PER_MPA)} МПа)", "СП 30.13330.2020, п. 8.22, 11.10")
            if zr.prv_dh is None:
                self.no_kv(f"zone{zr.idx}:prvloss", title, dn)
            else:
                have = ((g.point[1] if g.point else g.h) - g.h + zr.reserve) if g else d["tu"]["h_gar"] - zr.h_req
                self.step(sec, f"{title}: потери", "Δh = (Q/Kv)²", f"({fmt(zr.q / M3H, 1)}/{fmt(rec['kv'] if rec else 0, 1, True)})² бар", f"{fmt(zr.prv_dh)} м, запас {fmt(have, 1)} м")
                if zr.prv_dh > have + 1e-6:
                    self.check(WARN, f"zone{zr.idx}:prvloss", f"{title}: на потери в нём не хватает напора", fmt(zr.prv_dh, 1) + " м", fmt(have, 1) + " м", "", "Добавьте недостающее в «Запас по напору» зоны или выберите регулятор с большим Kv.", "zones")
            self.check(INFO, f"zone{zr.idx}:prv", f"Зона {zr.n}: на выходе поставлен регулятор давления", f"{fmt(low, 1)} → {fmt(need, 1)} м", fmt(lim, 0) + " м", self.n.ref("h_max_device"), "", "zones")
            out = zr.prv_set
        # этажи, где и после этого давление выше предела
        zr.h_after = max(out + za - z["z_low"], 0.0)
        if zr.h_after <= lim + 1e-6:
            return
        fh, z_, first = d["bld"]["floor_h"], z["z_low"], floor_of(z["z_low"], d["bld"]["floor_h"])
        rows = []
        while z_ <= z["z"] + 1e-6 and out + za - z_ > lim + 1e-6 and len(rows) < 120:
            rows.append({"floor": first + len(rows), "z": z_, "h": out + za - z_, "code": code})
            z_ += fh
        kind, top = d["ps"]["prv_floor"], d["ps"]["prv_floor_set"] or self.n.v("prv_floor_set")
        fl = ranges([a["floor"] for a in rows])
        if kind == "no":
            self.check(WARN, f"zone{zr.idx}:low", f"Зона {zr.n}: давление у приборов выше предела, эт. {fl}", fmt(zr.h_after, 1) + " м", fmt(lim, 0) + " м", self.n.ref("h_max_device"), "Поставьте регуляторы на этажах (страница «Насосная») или измените границу зон.", "ps")
            return
        zr.regs = rows
        x["prv_floor_set"] = top
        both = " и Т3" if d["gvs"]["scheme"] != "none" else ""
        n = d["ps"]["prv_n"]
        zr.reg_text = f"{code}{both}: эт. {fl}" + (f", {len(rows) * n * (2 if both else 1)} шт." if n else "")
        self.step(sec, f"Зона {zr.n}: регуляторы {FLOOR_PRV[kind]}", "H_эт = H_вых + z_нас − z_эт > H_пред", "; ".join(f"эт. {a['floor']}: {fmt(a['h'], 1)} м" for a in rows), f"эт. {fl}, настройка {fmt(top, 0)} м ({fmt(top / M_PER_MPA)} МПа)", "СП 30.13330.2020, п. 8.22, 10.6, 11.15")
        self.check(INFO, f"zone{zr.idx}:low", f"Зона {zr.n}: давление выше предела, эт. {fl} — предусмотрены регуляторы {FLOOR_PRV[kind]}", f"до {fmt(zr.h_after, 1)} м", fmt(lim, 0) + " м", self.n.ref("h_max_device"), f"Настройка {fmt(top, 0)} м. Число ответвлений на этаже — на странице «Насосная».", "ps")
        if not (z["h_free"] or 0) <= top <= lim:
            self.check(WARN, "ps:prv_set", "Настройка регуляторов на этажах вне допустимого", fmt(top, 1) + " м", f"{fmt(z['h_free'], 0)}…{fmt(lim, 0)} м", self.n.ref("h_max_device"), "Ниже свободного напора — прибору не хватит, выше предела — регулятор не поможет.", "ps")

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
            src = d["tu"]["h_gar_fire"] + d["tu"]["z_ref"] - x["up_f"] - (f.prv_dh or 0) - self.hint(f.key)
            if x["reservoir"] and g:
                src = x["z_axis"] + (d["ps"]["tank_level"] or 0)
            line = src + (g.point[1] if g and g.point else g.h if g else 0.0)     # напорная линия после насосов, отметка
            if f.prv_set is not None:
                line = min(line, x["z_axis"] + f.prv_set)
            rows, z, fh = [], f.z_low, d["bld"]["floor_h"]
            while z <= f.z_pk + 1e-6 and len(rows) < 120:
                h = line - z - f.h_net * max(0.0, (z - f.z_low) / max(f.z_pk - f.z_low, 1e-9))
                rows.append({"floor": round((z - base) / fh) + 1, "z": z, "h": h, "excess": max(0.0, h - x["h_pk"]), "over": h > lim, "code": f.code})
                z += fh
            x.setdefault("pk_rows", []).extend(rows)
            over = [a for a in rows if a["over"]]
            self.step("Внутренний противопожарный водопровод", f"Напор у нижнего ПК при работе насосов{'' if f.key == 'fire' else ', ' + f.code}", "H = H_линии − z_ПК", f"{fmt(line)} − ({elev(f.z_low)})", f"{fmt(rows[0]['h'] if rows else 0)} м (предел {fmt(lim, 1)} м)", self.n.ref("pk_h_max"))
            if over:
                what, who = f"до {fmt(over[0]['h'] / M_PER_MPA, 2)} МПа", "Давление" if f.key == "fire" else f.code + ": давление"
                if fr["cut"] == "prv":
                    self.check(INFO, f.key + ":diaphragm", f"{who} у ПК выше предела — предусмотрены регуляторы, эт. {ranges([a['floor'] for a in over])}", what, fmt(self.n.v("pk_h_max"), 2) + " МПа", self.n.ref("pk_h_max"), "Ставятся между клапаном и головкой.", "fire")
                else:
                    self.disks()
                    mine = [a for a in x["disks"] if a.code == f.code]
                    self.check(INFO, f.key + ":diaphragm", f"{who} у ПК выше предела — предусмотрены диафрагмы: " + "; ".join(f"эт. {ranges(a.floors)} — {fmt(a.d, 1)} мм" for a in mine), what, fmt(self.n.v("pk_h_max"), 2) + " МПа", self.n.ref("pk_h_max"), "Диаметр отверстия — в спецификации и карте настроек. Вместо диафрагм можно выбрать регуляторы давления.", "fire")
                    if any(a.left[1] > lim + 1e-6 for a in mine):
                        self.check(WARN, f.key + ":disk", f"{f.code}: диафрагма не снижает давление до предела", fmt(max(a.left[1] for a in mine) / M_PER_MPA) + " МПа", fmt(self.n.v("pk_h_max"), 2) + " МПа", self.n.ref("pk_h_max"), "Выберите регуляторы давления.", "fire")
            if g:
                key = "fire_static_joint" if fr["system"] == "joint" else "fire_static_sep"
                stat = self.fire_static(f) + x["z_axis"] - f.z_low
                if stat - 1e-6 > self.n.v(key) * M_PER_MPA and not any(c.code == f.key + ":zones" for c in self.r.journal):
                    self.check(WARN, f.key + ":static", f"Наибольшее давление в сети {f.code} выше предела", fmt(stat / M_PER_MPA, 2) + " МПа", fmt(self.n.v(key), 2) + " МПа", self.n.ref(key), "Поставьте регулятор после насосов, подберите насос с меньшим напором или разделите сеть на зоны.", "fire")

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
            a, b = self.n.v("ht_share")
            guess = f" Ориентир — {a}–{b} % теплоты на ГВС: {fmt(x['q_heat'] / 1000 * a / 100, 0)}–{fmt(x['q_heat'] / 1000 * b / 100, 0)} кВт (СП 30.13330.2020, п. 5.12)." if x.get("q_heat") else ""
            self.check(INFO, "circ:none", "Теплопотери сети ГВС не заданы — циркуляция не рассчитана", "пусто", "", "ТЗ, п. 4.8", "Введите теплопотери, если есть циркуляция." + guess, "gvs")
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
        lo, hi = self.n.v("circ_loss")
        ring = gv["h_sup"] + gv["h_circ"]
        if not lo <= ring <= hi:
            self.check(INFO, "circ:ring", "Потери в циркуляционном кольце вне рекомендуемых", fmt(ring, 1) + " м", f"{lo}…{hi} м", self.n.ref("circ_loss"), "Проверьте увязку колец и диаметры.", "gvs")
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
            have = d["tu"]["h_gar_fire"] - (d["bld"]["z_meter"] - d["tu"]["z_ref"]) - x["up_f"]
            x["h_aupt"] = have
            if have < d["aupt"]["h"]:
                self.check(WARN, "aupt:h", "Напора на вводе в узел АУПТ не хватает", fmt(have, 1) + " м", fmt(d["aupt"]["h"], 1) + " м", "ТЗ, раздел 3", "Нужны насосы АУПТ по отдельному разделу. Место подключения подтверждает инженер.", "fire")
            else:
                self.check(INFO, "aupt:ok", "АУПТ: место подключения подтверждает инженер", fmt(have, 1) + " м", fmt(d["aupt"]["h"], 1) + " м", "ТЗ, п. 6.2")
        if d["bld"]["near_living"] and any(z.pumped for z in self.r.zones):
            self.check(WARN, "ps:living", "Хоз.-питьевая насосная рядом с жилыми помещениями", "рядом", "не допускается", "СП 30.13330.2020, п. 13.6; СанПиН 2.1.3684-21, п. 137", "Перенесите насосную.", "bld")
        if d["gvs"]["scheme"] == "open":
            self.check(INFO, "gvs:open", "Открытая схема: напор Т3 обеспечивает тепловая сеть, здесь не рассчитан", "", "", "ТЗ, п. 6.2")
        if d["wt"]["on"] and not d["wt"]["q_wash"]:
            self.check(INFO, "wt:wash", "Расход промывки водоподготовки не задан", "пусто", "", "", "Нужен для задания НК.", "wt")
        if x["reservoir"]:
            self.tank_room()
        if x.get("no_pn"):
            self.check(WARN, "pump:pn0", "В базе не указано рабочее давление насосов", "; ".join(f"{t}: до {fmt(h / M_PER_MPA, 2)} МПа" for t, h in x["no_pn"]), "PN корпуса и фланцев", "ТЗ, п. 4.10", "Уточните у изготовителя исполнение по давлению. Расчёт принял PN16.", "select")
        un = self.r.x.get("unverified_equipment", [])
        if un:
            self.check(WARN, "db:unverified", f"Использованы непроверенные записи базы: {len(un)}", ", ".join(sorted(set(un))), "«проверено»", "ТЗ, раздел 5", "Сверьте с каталогом и отметьте запись в базе.", "db")
        for key in x.get("assumptions", []):
            self.r.x.setdefault("show", {})[key] = self.show(key)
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


def floor_of(z: float, fh: float) -> int:
    """Этаж по отметке прибора: прибор стоит не выше этажа над полом."""
    return max(int((z + 1e-6) // fh) + 1, 1)


class Stop(Exception):
    """Дальше считать нечего: причина уже в журнале."""


def compute(src: Project, norms: Norms, db: EquipDB, rules: Rules) -> Result:
    """Расчёт и схема строятся при любых данных: пустое заменяется условным, испорченное правило пропускается.

    Потери в обвязке зависят от плана, план — от габаритов насосов, насосы — от потерь. Поэтому, когда помещение задано, расчёт
    повторяется, пока потери (с округлением вверх до 0,1 м) не перестанут меняться; если не сошлось — берётся больший вариант.
    """
    from . import piping, room
    data, gaps = complete(src.data, norms)
    p = src.on(data)
    ro = data["room"]
    known = bool(ro["l"] and ro["w"])
    hints: dict[str, float] = {}
    for k in range(6):
        c = once(p, gaps, norms, db, rules, hints)
        pl = room.make(p, c.r, norms, db.items) if c.r.scheme and (known or ro["sheet"]) else None
        if pl is None or data["ps"]["h_int"] is not None or not known or not c.r.ok:
            break
        new = {key: piping.up(v) for key, lo in pl.loss.items() for key, v in ((key, lo.total), (key + ":in", lo.suction))}
        if new == hints:
            break
        hints = new if k < 3 else {key: max(new.get(key, 0.0), hints.get(key, 0.0)) for key in {*new, *hints}}
    if pl is not None:
        c.r.x["room"] = pl
        c.plan(pl, piping.text)
    if c.r.ok and not known and data["ps"]["h_int"] is None and c.r.groups:
        c.check(INFO, "room:size", "Потери в обвязке насосной приняты условно: размеры помещения не заданы", fmt(norms.data["h_int_default"]["value"], 1) + " м", "", "", "Задайте длину и ширину помещения: программа посчитает потери, трубы и фитинги по плану.", "room")
    return finish(c, src, norms, rules)


def rough(src: Project, norms: Norms, db: EquipDB, rules: Rules, base: Result) -> Result:
    """Быстрая проба «а что если»: потери в обвязке — с готового плана base, помещение заново не раскладывается."""
    from . import piping
    data, gaps = complete(src.data, norms)
    pl = base.x.get("room")
    hints = {key: piping.up(v) for key, lo in pl.loss.items() for key, v in ((key, lo.total), (key + ":in", lo.suction))} if pl and data["room"]["l"] and data["room"]["w"] else {}
    return once(src.on(data), gaps, norms, db, rules, hints, False).r


def once(p: Project, gaps: list[Gap], norms: Norms, db: EquipDB, rules: Rules, hints: dict[str, float], draw: bool = True) -> Calc:
    c = Calc(p, norms, db, rules, hints)
    try:
        c.validate(gaps)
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
    if c.r.ok and draw:
        from .scheme import build, overlaps
        c.r.x["db_pipes_all"] = c.tubes()
        c.r.x["db_pipes"] = [a for a in c.r.x["db_pipes_all"] if a["mat"] == p.data["pref"]["mat"]] or c.r.x["db_pipes_all"]
        # арматура и баки базы: по ним видно, проверена ли запись, и находится та же серия другого диаметра
        rows = db.con.execute("SELECT maker, model, mass, article, verified, url, source, dn FROM equipment WHERE kind NOT IN ('pump', 'meter', 'pipe')")
        base = c.r.x["base"] = {(a or "", b): {"model": b, "mass": m, "code": s or "", "verified": bool(v), "url": u, "source": o, "dn": d} for a, b, m, s, v, u, o, d in rows}
        c.r.scheme = build(p, c.r, rules)
        c.r.x["status"] = statuses(c.r, base)
        c.r.x["power"] = {e.kind: a for e in c.r.scheme.els if e.kind in ("drain", "evalve") and e.model for a in db.items(e.kind) if (a["maker"] or "", a["model"]) == (e.maker or "", e.model)}
        if p.shifts:
            bad = overlaps(c.r.scheme)
            if bad:
                c.check(WARN, "layout:overlap", f"После сдвига мышью на схеме есть наложения: {len(bad)}", "; ".join(f"{a} ↔ {b}" for a, b in bad[:2]), "", "", "Отодвиньте подписи или верните их на место двойным щелчком в режиме «Двигать».", "scheme")
        old = [q for q, t in c.r.x["status"].items() if t == "old"]
        if old:
            c.check(WARN, "spec:old", f"Подбор арматуры устарел: изменился диаметр, позиций {len(old)}", "поз. " + ", ".join(old), "", "", "Выберите марку заново на странице «Подбор оборудования».", "select")
    return c


def auto(r: Result, norms: Norms) -> dict[str, str]:
    """Что расчёт взял вместо пустых полей, о которых нет замечаний: для подсказки в самом поле."""
    d, x = r.data, r.x
    assert d is not None
    out = {"net.ff": fmt(d["net"]["ff"], 0), "net.nr": fmt(d["net"]["nr"], 0), "ps.starts": fmt(norms.data["starts"]["value"], 0), "fire.disk_n": fmt(norms.data["disk_floors"]["value"], 0)}
    ns = [(z.night, z.group) for z in r.zones if z.night and z.group]
    if ns:
        out["ps.q_low"] = " и ".join(dict.fromkeys(fmt(n.q_low / M3H) for n, _ in ns)) + " м³/ч"
        out["ps.night_drop"] = " и ".join(dict.fromkeys(fmt(n.drop, 1) for n, _ in ns)) + " м"
        tanks = [fmt(g.tank_v * 1000, 0) for _, g in ns if g.tank_v]
        if tanks:
            out["ps.tank_v"] = " и ".join(dict.fromkeys(tanks))
    t = x.get("tank")
    if t:
        out |= {"ps.res_fill": f"{fmt(t.fill / M3H)} м³/ч", "ps.res_hours": f"{fmt(norms.data['fire_hours']['value'], 0)} ч", "ps.res_n": str(t.n), "ps.res_level": f"{fmt(t.level, 1)} м", "ps.res_w": f"{fmt(t.width, 1)} м"}
    if x.get("disks"):
        out["fire.n_floor"] = fmt(x["disks"][0].n / len(x["disks"][0].floors), 0)
    return out


def finish(c: Calc, src: Project, norms: Norms, rules: Rules) -> Result:
    for title, why in rules.broken.items():
        c.check(ERROR, "rules:" + title, f"Правило «{title}» не прочитано", why, "правило пропущено", "ТЗ, п. 6.2", "Исправьте условие в справочнике правил.", "rules")
    c.r.rules = list({(a["title"], a["result"], a["where"]): a for a in rules.applied}.values())
    order = {ERROR: 0, WARN: 1, INFO: 2}
    c.r.journal.sort(key=lambda a: (order[a.level], a.level == ERROR and not a.code.startswith("in:"), a.soft))
    if c.r.ok:
        c.r.x["auto"] = auto(c.r, norms)
    src.norms = norms.snapshot()
    return c.r


__all__ = ["compute", "jets_by_norm", "interp"]
