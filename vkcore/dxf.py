"""Запись листов в DXF R2013 (AutoCAD, nanoCAD): слои по системам, блоки с атрибутами, вкладки листов 1:1."""
from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from . import font
from .scheme import Txt
from .sheet import Page
from .ugo import ATTRS, SYMS, tags

if TYPE_CHECKING:
    import ezdxf  # сама библиотека загружается при записи: окну она не нужна, а запуск задерживает

STYLE = "VK_GOST"
ALIGN = {"BL": "BOTTOM_LEFT", "BC": "BOTTOM_CENTER", "BR": "BOTTOM_RIGHT", "ML": "MIDDLE_LEFT", "MC": "MIDDLE_CENTER", "MR": "MIDDLE_RIGHT", "TL": "TOP_LEFT", "TC": "TOP_CENTER", "TR": "TOP_RIGHT"}
# слой: цвет ACI, вес 0,01 мм, назначение. Имена и толщины можно заменить файлом layers.json рядом с базой
LAYERS = {"VK_V0": (5, 70, "Водопровод до насосов В0"), "VK_V1": (150, 70, "Трубопровод В1, зона 1"), "VK_V1_2": (164, 70, "Трубопровод В1, зона 2"), "VK_V1_3": (140, 70, "Трубопровод В1, зона 3"), "VK_V1_4": (132, 70, "Трубопровод В1, зона 4"),
          "VK_V2": (6, 70, "Трубопровод В2, зона 1"), "VK_V2_2": (222, 70, "Трубопровод В2, зона 2"), "VK_V2_3": (210, 70, "Трубопровод В2, зона 3"), "VK_V2_4": (202, 70, "Трубопровод В2, зона 4"), "VK_T3": (1, 70, "Трубопровод Т3"), "VK_T4": (3, 70, "Трубопровод Т4"), "VK_DRENAZH": (8, 50, "Дренаж и сброс"),
          "VK_UGO": (7, 50, "Арматура и оборудование"), "VK_KIP": (7, 35, "Приборы"), "VK_TEXT": (7, 18, "Надписи"), "VK_VYNOSKA": (7, 18, "Выноски позиций"), "VK_GRANITSA": (8, 25, "Границы установок"), "VK_RAMKA": (7, 50, "Рамка, таблицы"), "VK_RAMKA_TONK": (7, 25, "Тонкие линии рамки и таблиц")}
SYS_LAYER = {"В0": "VK_V0", "В1": "VK_V1", "В2": "VK_V2", "Т3": "VK_T3", "Т4": "VK_T4", "К": "VK_DRENAZH"}


def sys_layer(code: str) -> str:
    """Слой по обозначению системы; у зон В1.2, В2.3 — свои слои и цвета."""
    base = next((v for k, v in SYS_LAYER.items() if code.startswith(k)), "VK_V1")
    n = int(code[3:]) % 4 or 4 if code[2:3] == "." and code[3:].isdigit() else 1
    return base + (f"_{n}" if n > 1 else "")


def write(pages: list[Page], path: Path, title: str = "", names: dict[str, dict] | None = None) -> None:
    """names — шаблон слоёв заказчика: {"VK_V1": {"name": …, "color": …, "lw": …}}."""
    import ezdxf
    from ezdxf import units
    names = names or {}
    doc = ezdxf.new("R2013", units=units.MM)
    doc.header["$MEASUREMENT"] = 1
    doc.header["$LWDISPLAY"] = 1
    doc.header["$PROJECTNAME"] = title
    doc.styles.add(STYLE, font="GOST_type_B.ttf")
    doc.linetypes.add("VK_DASH", [3.0, 2.0, -1.0], description="Штриховая __ __")
    lay = {k: names.get(k, {}).get("name", k) for k in LAYERS}
    for k, (color, lw, desc) in LAYERS.items():
        t = names.get(k, {})
        a = doc.layers.add(lay[k], color=t.get("color", color))
        a.dxf.lineweight = t.get("lw", lw)
        a.description = desc
    blocks(doc)
    msp = doc.modelspace()
    dx = 0.0
    for n, pg in enumerate(pages, 1):
        page(msp, pg, dx, lay)
        ps = doc.layouts.new(f"{n} {pg.tab}")
        ps.page_setup(size=(pg.w, pg.h), margins=(0, 0, 0, 0), units="mm")
        ps.add_viewport(center=(pg.w / 2, pg.h / 2), size=(pg.w, pg.h), view_center_point=(dx + pg.w / 2, pg.h / 2), view_height=pg.h)
        dx += pg.w + 50
    doc.layouts.delete("Layout1")
    doc.saveas(path)


def blocks(doc: ezdxf.document.Drawing) -> None:
    from ezdxf.enums import TextEntityAlignment
    for s in SYMS.values():
        b = doc.blocks.new(s.name, dxfattribs={"description": s.title})
        z = {"layer": "0"}
        for p in s.prims:
            if p[0] == "poly":
                b.add_lwpolyline(p[1], close=p[2], dxfattribs={**z, **({"linetype": "VK_DASH"} if p[3] else {})})
            elif p[0] == "fill":
                h = b.add_hatch(color=256, dxfattribs=z)
                h.paths.add_polyline_path(p[1], is_closed=True)
                b.add_lwpolyline(p[1], close=True, dxfattribs=z)
            elif p[0] == "circle":
                b.add_circle(p[1:3], p[3], dxfattribs=z)
            elif p[0] == "disc":
                h = b.add_hatch(color=256, dxfattribs=z)
                h.paths.add_edge_path().add_arc(p[1:3], p[3], 0, 360)
                b.add_circle(p[1:3], p[3], dxfattribs=z)
            elif p[0] == "text":
                b.add_text(font.clean(p[1]), height=p[4], dxfattribs={**z, "style": STYLE}).set_placement(p[2:4], align=TextEntityAlignment.MIDDLE_CENTER)
        seen = {t[0] for t in s.tags}
        for tag, x, y, h_ in s.tags:
            b.add_attdef(tag, (x, y), "", height=h_, dxfattribs={**z, "style": STYLE, "prompt": tag}).set_placement((x, y), align=TextEntityAlignment.MIDDLE_CENTER)
        if s.name not in ("VK_UZEL", "VK_STRELKA", "VK_OTMETKA", "VK_VORONKA"):
            for tag, prompt in ATTRS:
                if tag not in seen:
                    a = b.add_attdef(tag, (0, 0), "", height=2.5, dxfattribs={**z, "style": STYLE, "prompt": prompt})
                    a.is_invisible = True


def page(msp: ezdxf.layouts.Modelspace, pg: Page, dx: float, lay: dict[str, str]) -> None:
    def put(name: str, x: float, y: float, rot: float, attrs: dict[str, str], layer: str) -> None:
        ref = msp.add_blockref(name, (x, y), dxfattribs={"layer": layer, "rotation": rot})
        if attrs:
            ref.add_auto_attribs({k: font.clean(v) for k, v in attrs.items()})
            seen = {t: (tx, ty) for t, tx, ty, _ in tags(name.removeprefix("VK_"), int(rot))}
            for a in ref.attribs:
                a.dxf.layer = layer
                a.dxf.rotation = 0
                if rot and a.dxf.tag in seen:              # у повёрнутого прибора надписи — в круге, друг над другом
                    at = ref.matrix44().transform((*seen[a.dxf.tag], 0))
                    a.dxf.insert = a.dxf.align_point = at
    s = pg.scheme
    if s is not None:
        ox, oy = dx + pg.shift[0], pg.shift[1]
        for g in s.segs:
            msp.add_lwpolyline([(x + ox, y + oy) for x, y in g.pts], dxfattribs={"layer": lay[sys_layer(g.sysm)]})
        for e in s.els:
            put(SYMS[e.block].name, e.x + ox, e.y + oy, e.rot, {"POS": e.pos, "TAG": e.tag, "MARKA": e.model, "DN": f"{e.dn:g}" if e.dn else "", "PN": f"{e.pn:g}" if e.pn else ""},
                lay["VK_KIP" if e.kind == "kip" else "VK_UGO"])
        for name, x, y, rot, attrs in s.marks:
            if name == "UZEL_M":
                h = msp.add_hatch(color=256, dxfattribs={"layer": lay["VK_VYNOSKA"]})
                h.paths.add_edge_path().add_arc((x + ox, y + oy), 0.4, 0, 360)
                continue
            put(SYMS[name].name, x + ox, y + oy, rot, attrs, lay["VK_TEXT" if name == "OTMETKA" else "VK_UGO"])
        for ln in s.lines:
            dash = {"linetype": "VK_DASH", "ltscale": 1.5} if ln.layer == "GRANITSA" else {}
            msp.add_lwpolyline([(x + ox, y + oy) for x, y in ln.pts], dxfattribs={"layer": lay["VK_" + ln.layer], **dash})
        for t in s.txts:
            text(msp, t, ox, oy, lay)
    for pts, code in pg.pipes:
        msp.add_lwpolyline([(x + dx, y) for x, y in pts], dxfattribs={"layer": lay[sys_layer(code)]})
    for name, x, y, rot, attrs in pg.syms:
        put(SYMS[name].name, x + dx, y, rot, attrs, lay["VK_UGO"])
    for ln in pg.dashes:
        msp.add_lwpolyline([(x + dx, y) for x, y in ln.pts], dxfattribs={"layer": lay["VK_" + ln.layer], "linetype": "VK_DASH", "ltscale": 1.5})
    for ln in pg.lines:
        msp.add_lwpolyline([(x + dx, y) for x, y in ln.pts], dxfattribs={"layer": lay["VK_" + ln.layer]})
    for t in pg.txts:
        text(msp, t, dx, 0, lay)


def text(msp: ezdxf.layouts.Modelspace, t: Txt, ox: float, oy: float, lay: dict[str, str]) -> None:
    from ezdxf.enums import TextEntityAlignment
    msp.add_text(font.clean(t.s), height=t.h, rotation=t.rot, dxfattribs={"layer": lay["VK_" + t.layer], "style": STYLE}).set_placement((t.x + ox, t.y + oy), align=TextEntityAlignment[ALIGN[t.al]])


def layer_names(folder: Path) -> dict[str, dict]:
    f = folder / "layers.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
