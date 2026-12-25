"""Откуда взялось число, ответы на замечания, выпуск без ответов, подтверждение допущений."""
import pytest
from test_net import CASES, made

from vkcore import docs, info
from vkcore.answers import act, answers, question
from vkcore.result import ERROR, WARN
from vkcore.why import lead, why


@pytest.mark.parametrize("name", CASES)
def test_parts_give_the_number(env, name):
    """Слагаемые в сумме дают то самое число; у каждой величины есть либо слагаемые, либо формула, либо страница."""
    _, r = made(env, name)
    for v in r.vals:
        w = why(r, v.key)
        if w.parts:
            assert sum(p[1] for p in w.parts) == pytest.approx(v.computed, abs=1e-6), (name, v.key, w.parts)
            assert all(p[2] for p in w.parts)
        else:
            assert w.step or w.note or w.go, (name, v.key)
    if lead(r):
        assert len(why(r, lead(r)).parts) > 3


def test_why_example(env):
    _, r = made(env, "two")
    w = why(r, lead(r))
    assert w.value == "89,61 м" and w.step.title == "Зона 2: требуемый напор, Т3"
    d = {p[0].split(",")[0]: round(p[1], 2) for p in w.parts}
    assert d["Подъём до верхнего прибора"] == 53 and d["Свободный напор у прибора"] == 20 and d["Сеть горячей воды до прибора"] == 6.5
    assert why(r, "dh_in").step.title == "Потери во вводе" and why(r, "dh_in_f").step.title == "Потери во вводе при пожаре"
    assert why(r, "dh_m").step.title.startswith("Потери в счётчике ВСХ") and why(r, "нет такого") is None


@pytest.mark.parametrize("name", CASES)
def test_every_warning_has_answers(env, name):
    """У каждого предупреждения есть ответ; выполненный ответ снимает его или записывает решение."""
    p, r = made(env, name)
    for c in [c for c in r.journal if c.level == WARN and not c.soft]:
        aa = answers(c, r)
        assert aa and any(a.kind != "go" for a in aa), c.code
        question(c)
        for a in aa:
            q = type(p).from_dict(p.to_dict())
            if act(q, c, a):
                left = [x.code for x in env.run(q).open_warnings(q.comments)]
                assert c.code not in left, (c.code, a.text)


def test_issue_without_answers(env, tmp_path):
    """Предупреждения выпуск не держат: в отчёте они отмечены. Ошибка по-прежнему закрывает выпуск."""
    from docx import Document
    p, r = made(env, "two")
    assert r.open_warnings(p.comments) and not docs.blockers(p, r)
    rec = docs.issue(p, r, env.norms, env.root / "data", tmp_path, {"report"})
    text = [c.text for t in Document(str(next((tmp_path / rec["folder"]).glob("*.docx")))).tables for row in t.rows for c in row.cells]
    assert "не рассмотрено" in text
    p.set("tu.h_gar", None)
    r = env.run(p)
    assert r.count(ERROR) and docs.blockers(p, r)


def test_confirm_all(env):
    p = env.load("two")
    keys = p.assumed()
    assert keys and set(p.assumed({"fire"})) < set(keys)
    p.confirm(p.assumed({"fire"}))
    assert not p.assumed({"fire"}) and p.assumed()
    p.confirm(p.assumed())
    assert not p.assumed() and not any(c.code.startswith("as:") for c in env.run(p).journal)


def test_field_points_to_scheme(env):
    from vkcore.schema import FIELDS
    p, r = made(env, "two")
    s, d = r.scheme, p.data
    assert info.affects(s, "ps.n_work", d) == (["zone0", "zone1"], "число и марку насосов, DN ветвей")
    assert info.affects(s, "zone1.h_c", d)[0] == ["zone1"] and info.affects(s, "cons0.u", d)[0] == ["inlet", "zone0"]
    assert info.affects(s, "fire.jets", d)[0] == ["fire"] and info.affects(s, "obj.code", d) == ([], "")
    mods = {m.key for m in s.mods}
    for k in FIELDS:
        assert set(info.affects(s, k, d)[0]) <= mods
    assert info.page_mod(s, "fire") == "fire" and info.page_mod(s, "ps") == "zone0" and info.page_mod(s, "journal") is None
