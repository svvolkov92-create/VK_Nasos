"""Скачивание документов изготовителей. Только http и https, только файлы: страница сайта остаётся ссылкой."""
from __future__ import annotations

import logging
import re
import shutil
import urllib.request
from pathlib import Path
from urllib.parse import unquote, urlsplit

from . import VERSION
from .papers import FILE, KINDS, MODEL, Item, Paper, Shelf, ascii_url

LIMIT = 80 * 1024 * 1024
TIMEOUT = 25
KNOWN = {".pdf", ".dwg", ".docx", ".doc", ".xlsx", ".zip", ".rar", ".jpg", ".png", ".stp", ".step", ".rfa"}
log = logging.getLogger("vk")


class FetchError(RuntimeError):
    pass


def kind_of(head: bytes, url: str) -> str:
    """Расширение по началу файла, а не по обещаниям сервера."""
    if head.startswith(b"%PDF"):
        return ".pdf"
    ext = Path(unquote(urlsplit(url).path)).suffix.lower()
    text = head[:400].lstrip().lower()
    if text.startswith((b"<!doctype", b"<html", b"<?xml", b"<head")):
        raise FetchError("это страница, а не файл")
    if ext in KNOWN and ext != ".pdf":
        return ext
    raise FetchError("сайт прислал не документ")


def get(url: str, dst: Path) -> Path:
    """dst — путь без расширения. Недокачанный файл не остаётся."""
    if urlsplit(url).scheme not in ("http", "https"):
        raise FetchError("неподдерживаемая ссылка")
    tmp = dst.with_name(dst.name + ".part")
    try:
        req = urllib.request.Request(ascii_url(url), headers={"User-Agent": f"Mozilla/5.0 (VK-Konstruktor {VERSION})", "Accept": "*/*"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as f, tmp.open("wb") as out:
            head, n = f.read(65536), 0
            ext, part = kind_of(head, url), head
            while part:
                n += len(part)
                if n > LIMIT:
                    raise FetchError("файл больше 80 МБ")
                out.write(part)
                part = f.read(65536)
        path = dst.with_name(dst.name + ext)
        tmp.replace(path)
        return path
    except FetchError:
        raise
    except (OSError, ValueError) as e:                     # URLError и таймаут — это OSError
        log.info("документ %s: %s", url, e)
        raise FetchError("сайт не ответил") from e
    finally:
        tmp.unlink(missing_ok=True)


def plan(items: list[Item]) -> list[tuple[Item, Paper, str]]:
    """Что скачивать: каждый файл один раз, с понятным именем. Просроченные не берём, страницы библиотек BIM остаются ссылками."""
    out, urls, names = [], set(), set()
    for it in items:
        for p in it.papers:
            if not p.url or p.state == "old" or p.url in urls or p.kind == MODEL and not p.url.startswith(FILE) and Path(urlsplit(p.url).path).suffix.lower() not in KNOWN:
                continue
            urls.add(p.url)
            pos = ", ".join(it.pos[:3]) + (" и др" if len(it.pos) > 3 else "")
            base = re.sub(r"\s+", " ", re.sub(r"[^\w ,.\-]", " ", re.sub(r"[/–—]", "-", f"Поз. {pos} {it.title[:60]} {p.kind.lower()}"))).strip()
            name, n = base, 1
            while name.lower() in names:
                n += 1
                name = f"{base} {n}"
            names.add(name.lower())
            out.append((it, p, name))
    return out


def take(p: Paper, name: str, folder: Path, shelf: Shelf) -> Path:
    local = shelf.path(p)
    if local is None:
        return get(p.url, folder / name)
    try:
        return Path(shutil.copyfile(local, folder / local.name))
    except OSError as e:
        raise FetchError("файла нет в папке базы") from e


__all__ = ["FetchError", "get", "plan", "take", "KINDS"]
