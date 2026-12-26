# SPDX-License-Identifier: AGPL-3.0-or-later
"""Checking an answer's figures against what was actually looked up.

A small model sometimes misremembers a number or does arithmetic in its head. After each answer,
every amount and percentage in it is searched for in the tool results and in what the user wrote.
One that isn't there is worked out again from the figures around it that are. Any that still can't
be traced are named under the answer.
"""

import re
from dataclasses import dataclass, replace
from itertools import combinations, permutations

NUMBER = re.compile(
    r"(?:(?<![\w.,-])|(?<=\d-)(?=[$€£]))(?P<sign>[-−+]?)\s?(?P<symbol>[$€£]?)\s?"
    r"(?P<digits>\d{1,3}(?:,\d{3})+|\d+|(?=\.\d))"
    r"(?P<decimals>\.\d+)?(?P<scale>\s?(?:thousand|million|billion|trillion|(?:[KkMmBbTt]|[BbMmTt]n|MM)(?!\w)))?"
    r"(?P<percent>\s?%|\s?percent\b)?(?!\w|[.,]\d)"
)
SCALES = {"k": 1e3, "t": 1e12, "m": 1e6, "b": 1e9, "thousand": 1e3, "million": 1e6,
          "billion": 1e9, "trillion": 1e12, "mn": 1e6, "mm": 1e6, "bn": 1e9,
          "tn": 1e12}  # fmt: skip
DATES = re.compile(
    r"\b\d{4}-\d{2}(?:-\d{2})?\b|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b|\b\d{1,2}:\d{2}\b|"
    r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? \d{1,2}(?:st|nd|rd|th)?"
    r"(?:, \d{4})?\b"
)
# Text taken from slides and tables runs together, as in "$361.6$27,199.3Deposits".
GLUED = re.compile(r"(?<=\d)(?=[$€£]|[A-Z][a-z]{2})")
STATED_IN = re.compile(r"\bin (thousands|millions|billions)\b", re.IGNORECASE)
HEADED = re.compile(r"[$€£]\s?(thousand|million|billion|k|mm|mn|m|bn|b)s?\b", re.IGNORECASE)
CHANCE = 0.25  # the most accidental matches expected near a figure for a match to mean much
LINKS = re.compile(r"https?://[^\s)]+")
CODE = re.compile(r"```.*?```|`[^`]*`", re.DOTALL)
LOOSE_SIGN = re.compile(r"^[-−+]\s+")  # a list's dash, or a plus between two figures
LIST_MARKS = re.compile(r"^\s*(?:\d+[.)]|#+)\s", re.MULTILINE)


@dataclass(frozen=True)
class Figure:
    text: str
    value: float
    step: float  # the size of its last written digit
    money: bool
    percent: bool
    unsure: bool = False  # 12m is as likely months as millions


@dataclass(frozen=True)
class Traced:
    figure: Figure
    line: int
    value: float  # exact, where the answer may have rounded it


Said = tuple[str, list[str]]  # an earlier answer and the figures in it that weren't traced


def find(text: str) -> list[Figure]:
    found: list[Figure] = []
    for match in NUMBER.finditer(text):
        decimals = match["decimals"] or ""
        value = float(match["digits"].replace(",", "") + decimals)
        word = (match["scale"] or "").strip().lower()
        scale = SCALES.get(word, 1.0)
        step = 10.0 ** -(len(decimals) - 1 if decimals else 0) * scale
        found.append(
            Figure(LOOSE_SIGN.sub("", match[0].strip()), value * scale, step, bool(match["symbol"]),
                   bool(match["percent"]), (match["scale"] or "") == "m" and not match["symbol"])
        )  # fmt: skip
    return found


def _matters(figure: Figure) -> bool:
    """Amounts and percentages are checked. A bare small number or a year is ordinary prose."""
    if figure.unsure:
        return False
    if figure.money or figure.percent:
        return figure.value != 0
    return figure.step < 1 or figure.value >= 1000 and not 1900 <= figure.value <= 2100


def _prose(answer: str) -> str:
    return LIST_MARKS.sub(" ", DATES.sub(" ", LINKS.sub(" ", CODE.sub(" ", answer))))


def _given(source: str) -> set[float]:
    """The figures in a result. Company statements say that theirs are in thousands or millions."""
    first, *rest = STATED_IN.split(DATES.sub(" ", GLUED.sub(" ", source)))
    values = {f.value for f in find(first)}
    for unit, text in zip(rest[::2], rest[1::2], strict=True):
        for figure in find(text):
            values |= {figure.value, figure.value * SCALES[unit.lower().removesuffix("s")]}
    return values


def _known(sources: list[str], said: list[Said]) -> list[float]:
    values = {value for text in sources for value in _given(text)}
    for text, doubted in said:
        values.update(f.value for f in find(_prose(text)) if f.text not in doubted)
    return sorted(values)


def _looked_up(figure: Figure, known: list[float]) -> float | None:
    """The exact value behind a figure, which the answer may have rounded."""
    slack = figure.step * 0.5 + 1e-9 + figure.value * 1e-9
    if figure.step == 1 and figure.value % 10 == 0 and not figure.percent:
        slack = max(slack, min(5, figure.value * 0.01))  # $550 for 550.87
    near = min(known, key=lambda k: abs(figure.value - k), default=None)
    if near is not None and abs(figure.value - near) <= slack:
        return near
    # Results may hold 0.25 for 25%.
    if figure.percent and any(abs(figure.value / 100 - k) <= slack / 100 for k in known):
        return figure.value
    return None


def _headed(figure: Figure, units: set[float], known: list[float]) -> float | None:
    """The same for a bare figure in an answer with a table in, say, $m."""
    if figure.text[-1].isdigit():
        for unit in units:
            scaled = replace(figure, value=figure.value * unit, step=figure.step * unit)
            if value := _looked_up(scaled, known):
                return value
    return None


def _one_step(figure: Figure, line: int, trusted: list[Traced]) -> float | None:
    """The figure worked out again, if one simple step on trusted figures gives it.

    A long answer has so many figures that some step lands on almost any small number. So a match
    only counts if the results around it are sparse enough that luck is an unlikely reason.
    """
    amounts = [t.value for t in trusted if not t.figure.percent and _matters(t.figure)]
    counts = [t.value for t in trusted if not t.figure.percent and not _matters(t.figure)]
    percents = [t.value for t in trusted if t.figure.percent]
    beside = [t.value for t in trusted if t.line == line and t.value in amounts]
    if figure.percent:
        whole = max(amounts, default=0)
        pairs = [(a, whole) for a in amounts] + list(permutations(beside, 2))
        results = [100 * a / b for a, b in pairs if b]
        results += [100 * abs(a - b) / b for a, b in permutations(beside, 2) if b]
        results += [r for p in percents for r in (p * 12, p / 12)]
    else:
        results = [r for a, b in combinations(amounts, 2) for r in (a + b, abs(a - b))]
        results += [r for a in amounts for n in {*counts, 12.0} if n for r in (a * n, a / n)]
        results += [a * p / 100 for a in amounts for p in percents]
        lines: dict[int, float] = {}
        for t in trusted:
            if t.value in amounts:
                lines[t.line] = lines.get(t.line, 0) + t.value
        results += lines.values()
    slack = figure.step * 0.5 + 1e-6
    around = {round(r, 6) for r in results if figure.value / 2 <= r <= figure.value * 2}
    near = min(around, key=lambda r: abs(figure.value - r), default=None)
    if near is None or abs(figure.value - near) > slack:
        return None
    by_luck = (len(around) - 1) * 2 * slack / (figure.value * 1.5)
    return near if by_luck <= CHANCE else None


def unmatched(answer: str, sources: list[str], said: list[Said] | None = None) -> list[str]:
    """The figures in the answer that can't be traced to the sources, as written.

    `said` holds the assistant's earlier answers, each with the figures doubted at the time, so a
    made-up number doesn't become a known one by being repeated.
    """
    known = _known(sources, said or [])
    units = {SCALES[unit.lower()] for unit in HEADED.findall(answer)}
    found = [(f, n) for n, text in enumerate(_prose(answer).splitlines()) for f in find(text)]
    trusted: list[Traced] = []
    left: list[tuple[Figure, int]] = []
    for figure, line in found:
        value = _looked_up(figure, known) if _matters(figure) else figure.value
        value = _headed(figure, units, known) if value is None else value
        if value is None:
            left.append((figure, line))
        else:
            trusted.append(Traced(figure, line, value))
    while left:
        steps = [(f, n, _one_step(f, n, trusted)) for f, n in left]
        solved = [Traced(f, n, value) for f, n, value in steps if value is not None]
        if not solved:
            break
        trusted += solved
        left = [(f, n) for f, n, value in steps if value is None]
    return list(dict.fromkeys(f.text for f, _ in left))


def count(answer: str) -> int:
    return sum(1 for f in find(_prose(answer)) if _matters(f))
