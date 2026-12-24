"""Правила состава схемы (ТЗ 6.2) — таблица data/rules.json, которую меняет инженер.

Условие — простое выражение над именами величин: сравнения, and/or/not, числа, строки, + − * /. Код не исполняется.
"""
from __future__ import annotations

import ast
import json
import operator as op
from pathlib import Path
from typing import Any

from .norms import stamp, superseded
from .paths import data_dir

_CMP = {ast.Lt: op.lt, ast.LtE: op.le, ast.Gt: op.gt, ast.GtE: op.ge, ast.Eq: op.eq, ast.NotEq: op.ne}
_BIN = {ast.Add: op.add, ast.Sub: op.sub, ast.Mult: op.mul, ast.Div: op.truediv}


class RuleError(ValueError):
    pass


def evaluate(expr: str, names: dict[str, Any]) -> Any:
    def ev(n: ast.AST) -> Any:
        if isinstance(n, ast.Expression):
            return ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float, str, bool)):
            return n.value
        if isinstance(n, ast.Name):
            if n.id not in names:
                raise RuleError(f"неизвестная величина «{n.id}». Есть: {', '.join(sorted(names))}")
            return names[n.id]
        if isinstance(n, ast.BoolOp):
            vals = (bool(ev(v)) for v in n.values)
            return all(vals) if isinstance(n.op, ast.And) else any(vals)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.Not):
            return not ev(n.operand)
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -ev(n.operand)
        if isinstance(n, ast.BinOp) and type(n.op) in _BIN:
            return _BIN[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.Compare):
            left = ev(n.left)
            for o, c in zip(n.ops, n.comparators, strict=True):
                right = ev(c)
                if type(o) not in _CMP or left is None or right is None or not _CMP[type(o)](left, right):
                    return False
                left = right
            return True
        raise RuleError(f"в условии «{expr}» недопустимая запись")
    try:
        return ev(ast.parse(expr, mode="eval"))
    except SyntaxError as e:
        raise RuleError(f"условие «{expr}» записано с ошибкой: {e.msg}") from e


class Rules:
    def __init__(self, rows: list[dict]):
        self.rows = rows
        self.applied: list[dict] = []
        self.broken: dict[str, str] = {}        # правила с ошибкой в условии: название → причина

    @classmethod
    def load(cls, path: Path) -> Rules:
        """Правила, появившиеся в новой версии, добавляются к своим, исправленные — заменяются; правила пользователя не меняются."""
        rows = json.loads(path.read_text(encoding="utf-8"))
        ship = json.loads((data_dir() / "rules.json").read_text(encoding="utf-8"))
        old, now = superseded()["rules"], {r["title"]: r for r in ship}
        rows = [{**now[old[s]], "enabled": r.get("enabled", True)} if (s := stamp(r)) in old else r for r in rows]
        have = {r["action"] for r in rows}
        return cls(rows + [r for r in ship if r["action"] not in have])

    def on(self, action: str, names: dict[str, Any], where: str = "") -> bool:
        """Срабатывает ли действие; сработавшие правила запоминаются для отчёта."""
        hit = False
        for r in self.rows:
            if r["action"] != action or not r.get("enabled", True):
                continue
            try:
                on = evaluate(r["when"], names)
            except RuleError as e:                          # одно испорченное условие не должно убирать схему
                self.broken[r["title"]] = str(e)
                continue
            if on:
                self.applied.append({"title": r["title"], "result": r["result"], "where": where})
                hit = True
        return hit
