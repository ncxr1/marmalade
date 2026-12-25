# SPDX-License-Identifier: AGPL-3.0-or-later
"""A calculator the model can use, so arithmetic is done by code and not by the model.

Expressions are parsed and walked here. Nothing is ever passed to eval.
"""

import ast
import math
import operator
import re
from collections.abc import Callable
from typing import Any

LONGEST = 2000


class CalcError(Exception):
    """The expression can't be worked out. The message says why."""


def _flat(values: tuple[Any, ...]) -> list[float]:
    out: list[float] = []
    for value in values:
        if isinstance(value, list):
            out += _flat(tuple(value))  # pyright: ignore[reportUnknownArgumentType, reportUnknownVariableType]
        else:
            out.append(float(value))
    if not out:
        raise CalcError("Give at least one number.")
    return out


def _average(*values: Any) -> float:
    flat = _flat(values)
    return math.fsum(flat) / len(flat)


def pmt(rate: float, periods: float, present: float, future: float = 0) -> float:
    """Payment each period that pays off `present`. The rate is per period, 0.06/12 for 6%."""
    if rate == 0:
        return (present + future) / periods
    growth = (1 + rate) ** periods
    return (present * growth + future) * rate / (growth - 1)


def fv(rate: float, periods: float, payment: float, present: float = 0) -> float:
    """What a start amount and equal payments at the end of each period grow to."""
    if rate == 0:
        return present + payment * periods
    growth = (1 + rate) ** periods
    return present * growth + payment * (growth - 1) / rate


def pv(rate: float, periods: float, payment: float, future: float = 0) -> float:
    """What equal future payments are worth today."""
    if rate == 0:
        return payment * periods + future
    growth = (1 + rate) ** -periods
    return payment * (1 - growth) / rate + future * growth


def nper(rate: float, payment: float, present: float) -> float:
    """How many payments it takes to pay off `present`."""
    if rate == 0:
        return present / payment
    if payment <= present * rate:
        raise CalcError("That payment never pays it off: it doesn't cover the interest.")
    return -math.log(1 - present * rate / payment) / math.log(1 + rate)


def interest(rate: float, payment: float, present: float) -> float:
    """All the interest paid until `present` is paid off. The last payment is only what is left."""
    whole = math.floor(nper(rate, payment, present) + 1e-9)
    grown = (1 + rate) ** whole
    left = present * grown - payment * ((grown - 1) / rate if rate else whole)
    return payment * whole + left * (1 + rate) - present


def npv(rate: float, flows: list[float]) -> float:
    """Value today of flows at periods 0, 1, 2 and so on."""
    return math.fsum(flow / (1 + rate) ** n for n, flow in enumerate(flows))


def irr(flows: list[float]) -> float:
    """The rate at which npv is zero."""
    low, high = -0.9999, 1.0
    if not (any(f > 0 for f in flows) and any(f < 0 for f in flows)):
        raise CalcError("irr needs at least one payment out and one in.")
    while npv(low, flows) * npv(high, flows) > 0:
        high *= 2
        if high > 1e6:
            raise CalcError("No rate fits those flows.")
    for _ in range(200):
        middle = (low + high) / 2
        if npv(low, flows) * npv(middle, flows) <= 0:
            high = middle
        else:
            low = middle
    return (low + high) / 2


def cagr(start: float, end: float, years: float) -> float:
    """Yearly growth rate between two values."""
    if start <= 0 or end <= 0 or years <= 0:
        raise CalcError("cagr needs positive values and years.")
    return (end / start) ** (1 / years) - 1


FUNCTIONS: dict[str, Callable[..., Any]] = {
    "sum": lambda *v: math.fsum(_flat(v)),
    "min": lambda *v: min(_flat(v)),
    "max": lambda *v: max(_flat(v)),
    "average": _average,
    "avg": _average,
    "mean": _average,
    "abs": abs,
    "round": lambda x, digits=0: round(x, int(digits)),  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
    "sqrt": math.sqrt,
    "ln": math.log,
    "log": math.log,
    "exp": math.exp,
    "pmt": pmt,
    "fv": fv,
    "pv": pv,
    "nper": nper,
    "interest": interest,
    "npv": npv,
    "irr": irr,
    "cagr": cagr,
    "pct_change": lambda old, new: (new - old) / abs(old),  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
}
BINARY: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: lambda a, b: a / b,
    ast.Mod: operator.mod,
    ast.FloorDiv: lambda a, b: a // b,
}


def _power(base: float, exponent: float) -> float:
    if abs(exponent) > 5000 or abs(base) > 1e100:
        raise CalcError("That power is too large.")
    result = float(base) ** exponent
    if isinstance(result, complex):
        raise CalcError("That has no real answer.")
    return result


def _walk(node: ast.AST) -> Any:
    match node:
        case ast.Expression():
            return _walk(node.body)
        case ast.Constant(value=int() | float()) if not isinstance(node.value, bool):
            return node.value
        case ast.UnaryOp(op=ast.USub()):
            return -_walk(node.operand)
        case ast.UnaryOp(op=ast.UAdd()):
            return _walk(node.operand)
        case ast.BinOp(op=ast.Pow()):
            return _power(_walk(node.left), _walk(node.right))
        case ast.BinOp() if type(node.op) in BINARY:
            return BINARY[type(node.op)](_walk(node.left), _walk(node.right))
        case ast.List() | ast.Tuple():
            return [_walk(item) for item in node.elts]
        case ast.Call(func=ast.Name(id=name)) if name in FUNCTIONS and not node.keywords:
            return FUNCTIONS[name](*[_walk(item) for item in node.args])
        case ast.Call(func=ast.Name(id=name)):
            raise CalcError(f"There is no function {name}. There are: {', '.join(FUNCTIONS)}.")
        case _:
            raise CalcError("Only numbers, + - * / ** ( ) and the listed functions work.")


def calculate(expression: str) -> float:
    text = expression.strip().removeprefix("=")
    if len(text) > LONGEST:
        raise CalcError("That is too long.")
    text = text.replace("×", "*").replace("÷", "/").replace("−", "-").replace("^", "**")
    text = re.sub(r"[$€£]", "", text)
    text = re.sub(r"(?<=\d),(?=\d{3}(?!\d))(?![^\[(]*\))", "", text)  # 1,200 but not f(1,200)
    text = re.sub(r"(\d+(?:\.\d+)?)\s*%(?!\s*[\d(])", r"(\1/100)", text)
    try:
        result = _walk(ast.parse(text, mode="eval"))
    except CalcError:
        raise
    except SyntaxError as error:
        raise CalcError("That isn't a valid expression.") from error
    except ZeroDivisionError as error:
        raise CalcError("That divides by zero.") from error
    except (OverflowError, ValueError, TypeError, RecursionError, IndexError) as error:
        raise CalcError(f"That can't be worked out: {error}") from error
    if isinstance(result, list) or not math.isfinite(result):
        raise CalcError("The result is not one number.")
    return float(result)
