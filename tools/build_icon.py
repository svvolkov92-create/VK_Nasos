from pathlib import Path

from PIL import Image, ImageDraw

S = 512
im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(im)
d.rounded_rectangle([16, 16, S - 16, S - 16], 96, fill="#e8731a")
d.line([(60, 256), (452, 256)], fill="white", width=30)                              # труба
d.rectangle([136, 166, 376, 346], fill="white")                                       # счётчик по ГОСТ 21.205: прямоугольник с залитой половиной
d.polygon([(160, 322), (352, 322), (352, 190)], fill="#e8731a")
im.save(Path(__file__).resolve().parents[1] / "data/icon.ico", sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])
im.save(Path(__file__).resolve().parents[1] / "data/icon.png")

# значки интерфейса: галочка и стрелка списка
UI = Path(__file__).resolve().parents[1] / "data/ui"
UI.mkdir(exist_ok=True)
for name, pts, color in (("check", [(12, 34), (26, 48), (52, 18)], "white"), ("arrow", [(16, 24), (32, 40), (48, 24)], "#68655f")):
    q = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    ImageDraw.Draw(q).line(pts, fill=color, width=9 if name == "check" else 7, joint="curve")
    q.resize((32, 32), Image.LANCZOS).save(UI / f"{name}.png")
