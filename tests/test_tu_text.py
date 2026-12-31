"""Текст технических условий: что находится и что программа не выдаёт за найденное."""
import pytest

from vkcore.tu_text import read, source
from vkcore.units import M3H, M_PER_MPA


def got(text, **k):
    return {f.key: f.value for f in read(text, **k)}


LETTER = """ТЕХНИЧЕСКИЕ УСЛОВИЯ № 15/26-В от 01.12.2026
подключения к централизованной системе холодного водоснабжения
На основании заявки № 77 от 10.11.2026 и Постановления № 2130 от 30.11.2021
Гарантируемый свободный напор в точке присоединения 0,40 МПа, при пожаре 0,35 МПа.
Максимальный напор в сети 0,48 МПа.
Разрешённый расход 130,0 м³/сут, 11,4 м³/ч. Водоотведение 125 м3/сут.
Отметка верха трубы в точке присоединения −0,900.
Глубина заложения 2,5 м, диаметр 300 мм."""


def test_letter():
    f = got(LETTER)
    assert f["tu.number"] == "15/26-В" and f["tu.date"] == "01.12.2026"
    assert f["tu.h_gar"] == pytest.approx(0.40 * M_PER_MPA, abs=0.01) and f["tu.h_gar_fire"] == pytest.approx(0.35 * M_PER_MPA, abs=0.01)
    assert f["tu.h_max"] == pytest.approx(0.48 * M_PER_MPA, abs=0.01) and f["tu.z_ref"] == -0.9
    assert f["tu.q_day"] == pytest.approx(130 / 86400) and f["tu.q_hr"] == pytest.approx(11.4 * M3H)
    assert "tu.direct_ban" not in f and source(read(LETTER)) == "ТУ № 15/26-В от 01.12.2026"


@pytest.mark.parametrize("text,key,value", [
    ("Напор 30 м (при пожаре 15 м)", "tu.h_gar", 30), ("Напор 30 м (при пожаре 15 м)", "tu.h_gar_fire", 15), ("Давление 4 кгс/см² в сети", "tu.h_gar", 40), ("Давление 3 бар", "tu.h_gar", 30.59),
    ("Напор в сети 26 м вод. ст.; на пожаротушение - 10 м.в.ст.", "tu.h_gar_fire", 10), ("Давление в сети 2,5-4,0 кгс/см2", "tu.h_max", 40), ("Давление в сети 2,5-4,0 кгс/см2", "tu.h_gar", 25),
    ("Располагаемый напор 28 метров", "tu.h_gar", 28), ("Напор 35 м при пожаротушении", "tu.h_gar_fire", 35), ("Условия N 345\n1 декабря 2026 г.", "tu.date", "01.12.2026"),
    ("Непосредственное присоединение насосов к сети не допускается", "tu.direct_ban", True), ("Лимит 42 куб.м/сут, водоотведение 40 куб.м/сут", "tu.q_day", 42 / 86400)])
def test_phrases(text, key, value):
    assert got(text)[key] == (pytest.approx(value, abs=0.01) if isinstance(value, float | int) and value is not True else value)


@pytest.mark.parametrize("text", ["", "Просто письмо", "Глубина 2,5 м, длина 120 м", "Заявка № 5 от 01.02.2026", "Срок действия до 01.12.2029"])
def test_nothing_invented(text):
    assert not read(text)


def test_doubt_is_not_ticked():
    """Абсолютная отметка и второе число — на усмотрение инженера, если нуль здания неизвестен."""
    f = next(f for f in read("Отметка верха трубы 45,30 м") if f.key == "tu.z_ref")
    assert not f.sure and "абсолют" in f.note
    assert got("Отметка верха трубы 45,30 м", zero=46.2)["tu.z_ref"] == pytest.approx(-0.9)
    f = next(f for f in read("Напор в сети 30 м. Напор на вводе 24 м.") if f.key == "tu.h_gar")
    assert f.value == 30 and not f.sure
