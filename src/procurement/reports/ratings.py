"""Read the ratings printed inside progress reports, completion reports and their reviews."""

import re
from dataclasses import dataclass
from datetime import date

from ..ingest.parse import parse_date

QUALITY = r"(?:Highly |Moderately )?(?:Satisfactory|Unsatisfactory)"
VALUE = re.compile(rf"{QUALITY}|High|Substantial|Moderate|Modest|Low|Negligible")
MODIFIER = re.compile(r"Highly|Moderately")
# Older completion reports abbreviate their ratings.
LETTERS = {
    "HS": "Highly Satisfactory",
    "S": "Satisfactory",
    "MS": "Moderately Satisfactory",
    "MU": "Moderately Unsatisfactory",
    "U": "Unsatisfactory",
    "HU": "Highly Unsatisfactory",
}
CODE = rf"{QUALITY}|HS|MS|MU|HU|S|U"
DAY = r"\d{2}-[A-Z][a-z]{2}-\d{4}|\d{2}/\d{2}/\d{4}|\d{2}-\d{2}-\d{4}"

ISR_LABELS = {
    "Progress towards achievement of PDO": "objective_progress",
    "Overall Implementation Progress": "implementation_progress",
    "Overall Risk Rating": "overall_risk",
}
REVIEW_LABELS = {
    "Outcome": "outcome",
    "Bank Performance": "bank_performance",
    "Quality of M&E": "monitoring_quality",
}
KEY_RATINGS = re.compile(
    r"KEY RATINGS\s+Outcome\s+Bank Performance\s+M&E Quality\s+"
    rf"({QUALITY})\s+({QUALITY})\s+(\w+)"
)
OLDER_OUTCOME = re.compile(rf"^\s*Outcomes?:\s+({CODE})\s*$", re.MULTILINE)
HISTORY_ROW = re.compile(rf"^\s*\d{{1,2}}\s+({DAY})\s+({CODE})\s+({CODE})(?=\s|$)", re.MULTILINE)


@dataclass(frozen=True)
class ReportRating:
    source: str
    dimension: str
    rated_on: date
    value: str


def history_date(value: str) -> date:
    return parse_date(value.replace("-", "/") if value[3].isdigit() else value)


def progress_report(text: str, published: date) -> list[ReportRating]:
    archived = re.search(r"ARCHIVED on (\d{2}-[A-Z][a-z]{2}-\d{4})", text)
    rated_on = parse_date(archived[1]) if archived else published
    found = []
    for label, dimension in ISR_LABELS.items():
        row = re.search(rf"^\W*{re.escape(label)}(.*)$", text, re.MULTILINE)
        # Columns are "previous, current", so the current rating is the last one.
        if row and (values := VALUE.findall(row[1])):
            found.append(ReportRating("ISR", dimension, rated_on, values[-1]))
    return found


def completion_report(text: str, published: date) -> list[ReportRating]:
    found = []
    if modern := KEY_RATINGS.search(text):
        for dimension, value in zip(REVIEW_LABELS.values(), modern.groups(), strict=True):
            if VALUE.fullmatch(value):
                found.append(ReportRating("ICR", dimension, published, value))
    elif older := OLDER_OUTCOME.search(text):
        value = LETTERS.get(older[1], older[1])
        found.append(ReportRating("ICR", "outcome", published, value))
    for day, objective, implementation in HISTORY_ROW.findall(text):
        rated_on = history_date(day)
        for dimension, value in (
            ("objective_progress", objective),
            ("implementation_progress", implementation),
        ):
            found.append(ReportRating("ISR", dimension, rated_on, LETTERS.get(value, value)))
    return found


def cells(line: str, start: int = 0) -> list[tuple[int, str]]:
    """Table cells and the column each begins in; two or more spaces separate cells."""
    return [(start + m.start(), m[0]) for m in re.finditer(r"\S+(?: \S+)*", line[start:])]


def first_rating(lines: list[str], row: int, start: int) -> str | None:
    """Read the first rating column of a row, joining a rating wrapped over two lines."""

    def continuation(column: int) -> str | None:
        below = lines[row + 1] if row + 1 < len(lines) else ""
        words = [text for at, text in cells(below) if abs(at - column) <= 3]
        return words[0] if words and VALUE.fullmatch(words[0]) else None

    here = cells(lines[row], start)
    # A tall row prints "Moderately" on the line above its label.
    for column, value in cells(lines[row - 1]) if row else []:
        first_column = here[0][0] if here else len(lines[row]) + 200
        if MODIFIER.fullmatch(value) and start <= column < first_column - 5:
            rest = continuation(column)
            return f"{value} {rest}" if rest else None
    if not here:
        return None
    column, value = here[0]
    if MODIFIER.fullmatch(value):
        rest = continuation(column)
        return f"{value} {rest}" if rest else None
    match = VALUE.match(value)
    return match[0] if match else None


def completion_review(text: str, published: date) -> list[ReportRating]:
    """Reviews print the project's own rating beside the independent one."""
    lines = text.splitlines()
    header = next(
        (i for i, line in enumerate(lines) if re.search(r"\bRatings\b.*\bICR\b.*\bIEG\b", line)),
        None,
    )
    if header is None:
        return []
    found = []
    for label, dimension in REVIEW_LABELS.items():
        for row in range(header + 1, min(header + 45, len(lines))):
            if match := re.match(rf"\s*{re.escape(label)} ?:?(?=\s|$)", lines[row]):
                if value := first_rating(lines, row, match.end()):
                    found.append(ReportRating("ICR", dimension, published, value))
                break
    return found


READERS = {
    "ISR": progress_report,
    "ICR": completion_report,
    "ICRR": completion_review,
}


def read_ratings(doc_type: str, text: str, published: date) -> list[ReportRating]:
    reader = READERS.get(doc_type)
    return reader(text, published) if reader else []
