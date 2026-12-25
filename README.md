# ВК-Конструктор

Программа для проектирования водомерных узлов и насосных станций по ТЗ от 24.12.2026. По исходным данным считает
расходы, напоры и рабочие точки, подбирает оборудование и выпускает комплект: схему DXF, спецификацию по ГОСТ 21.110,
расчёт, опросные листы, задания смежникам, текст ПЗ. Заказчик — ООО ПМ «Тандем».

## Устройство

| Папка | Что внутри |
| --- | --- |
| `vkcore/` | Расчётное ядро, без интерфейса: `flows` расходы, `hydraulics` трубы, `pumps` насосы, `engine` расчёт объекта, `select` подбор, `rules` правила схемы, `gaps` чего не хватает и чем заменено, `water` расчёт потребителей, `insert` водомерная вставка, `room` и `room_sheet` компоновка помещения и лист плана, `clash` проверка на коллизии, `route` прокладка труб в обход, `piping` обвязка по плану: фитинги, опоры, материалы, потери, `sizes` габариты, `scheme` единая модель схемы и раскладка, `sheet` лист, `dxf`, `docs`, `excelio`, `equipdb`, `info` карточка элемента, `diff` журнал правок |
| `vkapp/` | Окно на PySide6 (Qt 6): `window`, `nav` этапы, `preview` и `view` живая схема, `pages_*` страницы, `room_view` план и 3D помещения, `dialogs` настройки и поиск |
| `data/` | Нормы, правила, база, шаблоны DOCX, шрифт, руководство. При первом запуске копируются в папку базы |
| `tools/` | Скрипты, из которых собраны нормы, база, примеры, шаблоны и значок |
| `examples/` | Дом с двумя зонами, дом с одной зоной, объект без насосов |
| `tests/` | Автотесты: каждый модуль раздела 4 ТЗ, три объекта, чертёж, документы, окно |

Внутри — СИ; напор хранится в метрах водяного столба. Округление — только при выводе.

## Запуск и проверки

```bash
pip install -e .[dev]
python main.py
pytest -q && ruff check .
python main.py --issue проект.vkproj папка "комментарий"     # комплект без окна
python main.py --selftest отчёт.txt                          # проверка собранной программы
```

## Сборка установщика

На Windows (Python 3.12, NSIS 3):

```bat
pip install -e .[dev]
pyinstaller installer/vk.spec --noconfirm --distpath build/dist --workpath build/work
makensis /DVERSION=0.10.0 /DROOT=%CD% /DDIST=%CD%\build\dist\VK-Konstruktor /DOUT=%CD%\setup.exe installer\setup.nsi
```

Каждый push в `main` собирает установщик в GitHub Actions на Windows и публикует его в [Releases](https://github.com/svvolkov92-create/VK_Nasos/releases/latest). На Linux — `installer/build.sh` (Wine + Windows-Python + NSIS).
Версия меняется в `vkcore/__init__.py`, `pyproject.toml` и `installer/version.txt`.

## База и шаблоны

Описание полей — в `data/guide.html`. Вид оборудования и его поля заданы в `vkcore/equipdb.py` (`COMMON`, `EXTRA`).
Новые записи каталога добавляются в `tools/build_equipment.py` отдельным выпуском (`CATALOG`): у пользователей они допишутся
в базу при первом запуске новой версии, свои записи и правки останутся.
Условия правил — выражения над величинами из `engine.py` (`names`); код в них не исполняется.
