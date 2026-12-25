# SPDX-License-Identifier: AGPL-3.0-or-later
"""Checking an answer's figures against what was actually looked up.

A small model sometimes misremembers a number or does arithmetic in its head. After each answer,
every amount and percentage in it is searched for in the tool results and in what the user wrote.
Any that can't be found are named under the answer.
"""

import re
from dataclasses import dataclass

NUMBER = re.compile(
    r"(?<![\w.,/-])(?P<sign>[-−+]?)\s?(?P<symbol>[$€£]?)\s?(?P<digits>\d{1,3}(?:,\d{3})+|\d+)"
    r"(?P<decimals>\.\d+)?(?P<scale>\s?(?:thousand|million|billion|trillion|[KkMmBbTt](?![\w])))?"
    r"(?P<percent>\s?%|\s?percent\b)?(?![\w/])"
)
SCALES = {"k": 1e3, "t": 1e12, "m": 1e6, "b": 1e9, "thousand": 1e3, "million": 1e6,
          "billion": 1e9, "trillion": 1e12}  # fmt: skip
DATES = re.compile(
    r"\b\d{4}-\d{2}(?:-\d{2})?\b|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b|\b\d{1,2}:\d{2}\b|"
    r"\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? \d{1,2}(?:st|nd|rd|th)?"
    r"(?:, \d{4})?\b"
)
CODE = re.compile(r"```.*?```|`[^`]*`", re.DOTALL)
LIST_MARKS = re.compile(r"^\s*(?:\d+[.)]|#+)\s", re.MULTILINE)


@dataclass(frozen=True)
class Figure:
    text: str
    value: float
    step: float  # the size of its last written digit
    money: bool
    percent: bool


def find(text: str) -> list[Figure]:
    found: list[Figure] = []
    for match in NUMBER.finditer(text):
        decimals = match["decimals"] or ""
        value = float(match["digits"].replace(",", "") + decimals)
        word = (match["scale"] or "").strip().lower()
        scale = SCALES.get(word, 1.0)
        step = 10.0 ** -(len(decimals) - 1 if decimals else 0) * scale
        found.append(
            Figure(match[0].strip(), value * scale, step, bool(match["symbol"]),
                   bool(match["percent"]))
        )  # fmt: skip
    return found


def _matters(figure: Figure) -> bool:
    """Amounts and percentages are checked. A bare small number or a year is ordinary prose."""
    if figure.money or figure.percent:
        return figure.value != 0
    return figure.step < 1 or figure.value >= 1000 and not 1900 <= figure.value <= 2100


def _known(sources: list[str]) -> list[float]:
    values: set[float] = set()
    for text in sources:
        values.update(figure.value for figure in find(DATES.sub(" ", text)))
    return sorted(values)


def _matches(figure: Figure, known: list[float]) -> bool:
    slack = figure.step * 0.5 + 1e-9 + figure.value * 1e-9
    options = [figure.value]
    if figure.percent:
        options.append(figure.value / 100)  # results may hold 0.25 for 25%
    for index, value in enumerate(options):
        room = slack / 100 if index else slack
        if any(abs(value - k) <= room for k in known):
            return True
    return False


def unmatched(answer: str, sources: list[str]) -> list[str]:
    """The figures in the answer that appear in none of the sources, as written."""
    text = LIST_MARKS.sub(" ", DATES.sub(" ", CODE.sub(" ", answer)))
    known = _known(sources)
    missing = [f.text for f in find(text) if _matters(f) and not _matches(f, known)]
    return list(dict.fromkeys(missing))


def count(answer: str) -> int:
    text = LIST_MARKS.sub(" ", DATES.sub(" ", CODE.sub(" ", answer)))
    return sum(1 for f in find(text) if _matters(f))
