"""Проверка новой версии на GitHub. Программа сама ничего не скачивает и не ставит: даёт ссылку на установщик."""
from __future__ import annotations

import json
import logging
import re
import threading
import urllib.request

from PySide6.QtCore import QObject, Signal

from vkcore import VERSION

API = "https://api.github.com/repos/svvolkov92-create/VK_Nasos/releases/latest"
log = logging.getLogger("vk")


def number(v: str) -> tuple[int, ...]:
    return tuple(int(a) for a in re.findall(r"\d+", v)[:3])


def newer(raw: dict, now: str = VERSION) -> dict | None:
    """Ответ GitHub → {version, url, notes}, если версия новее установленной."""
    tag = str(raw.get("tag_name", ""))
    if not number(tag) or number(tag) <= number(now):
        return None
    exe = next((a["browser_download_url"] for a in raw.get("assets", []) if str(a.get("name", "")).endswith(".exe")), raw.get("html_url"))
    if not str(exe).startswith("https://github.com/"):
        return None
    return {"version": tag.lstrip("v"), "url": exe, "notes": str(raw.get("body") or "")}


class Checker(QObject):
    done = Signal(object, str)                  # новая версия или None, текст сбоя

    def start(self) -> None:
        threading.Thread(target=self.run, daemon=True).start()

    def run(self) -> None:
        try:
            req = urllib.request.Request(API, headers={"Accept": "application/vnd.github+json", "User-Agent": f"VK-Konstruktor/{VERSION}"})
            with urllib.request.urlopen(req, timeout=8) as f:
                res, err = newer(json.load(f)), ""
        except (OSError, ValueError) as e:
            log.info("проверка обновления: %s", e)
            res, err = None, "Нет связи с GitHub. Проверьте интернет и повторите."
        try:
            self.done.emit(res, err)
        except RuntimeError:                    # программу уже закрыли
            pass
