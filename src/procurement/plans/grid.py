"""Read the tables in a procurement plan PDF from the lines drawn around their cells.

STEP, the World Bank's procurement system, writes these PDFs. Their columns are far too narrow for
text-based table reading, but every cell has a border, so its position says exactly what it holds.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

import pypdfium2 as pdfium
from pypdfium2.raw import FPDF_PAGEOBJ_PATH, FPDFText_GetUnicode

THIN = 1.5
SAME_LINE = 1.5
HEADER = "ActivityReference"
PROJECT = re.compile(r"ProjectID:?(P\d{6})")
# Real plans have under 100 pages. In June 2023 some were published with hundreds of other
# countries' plans merged into them, up to 2,900 pages.
MOST_PAGES = 200


class MergedPlans(ValueError):
    pass


@dataclass
class Row:
    """One table row: the project its plan names, its section, and its cells by column name.

    Section and column names have no spaces.
    """

    project_id: str | None
    section: str | None
    cells: dict[str, str]


# A gap this wide, as a share of the text height, is a space between words.
SPACE = 0.12


@dataclass
class Letter:
    text: str
    left: float
    right: float
    middle: float
    height: float


def read_letters(page: pdfium.PdfPage) -> list[Letter]:
    """Some pages place every letter separately, so only positions show which ones form words."""
    text = page.get_textpage()
    letters = []
    for index in range(text.count_chars()):
        character = chr(FPDFText_GetUnicode(text, index))
        if character == "\x02":
            character = "-"  # how the library reports a hyphen at the end of a line
        if character.isspace() or not character.isprintable():
            continue
        left, bottom, right, top = text.get_charbox(index, loose=True)
        letters.append(Letter(character, left, right, (bottom + top) / 2, top - bottom))
    return letters


def write_lines(letters: list[Letter]) -> str:
    lines: list[list[Letter]] = []
    for letter in sorted(letters, key=lambda item: -item.middle):
        if lines and lines[-1][0].middle - letter.middle < letter.height / 2:
            lines[-1].append(letter)
        else:
            lines.append([letter])
    written = []
    for line in lines:
        line.sort(key=lambda item: item.left)
        text = line[0].text
        for before, after in pairwise(line):
            space = " " if after.left - before.right > SPACE * after.height else ""
            text += space + after.text
        written.append(text)
    return "\n".join(written)


def merge_close(values: list[float]) -> list[float]:
    """Neighbouring cells each draw their own border, a fraction of a point apart."""
    merged: list[float] = []
    for value in sorted(values):
        if not merged or value - merged[-1] > SAME_LINE:
            merged.append(value)
    return merged


class Page:
    def __init__(self, page: pdfium.PdfPage) -> None:
        self.letters = read_letters(page)
        self._band: tuple = (None, None, [])
        boxes = [o.get_bounds() for o in page.get_objects(filter=(FPDF_PAGEOBJ_PATH,), max_depth=3)]
        self.upright = [b for b in boxes if b[2] - b[0] < THIN <= b[3] - b[1]]
        self.level = [b for b in boxes if b[3] - b[1] < THIN <= b[2] - b[0]]

    def columns(self, y: float) -> list[tuple[float, float]]:
        """Left and right edges of the cells crossed at this height."""
        return list(pairwise(merge_close([b[0] for b in self.upright if b[1] <= y <= b[3]])))

    def rows(self) -> list[tuple[float, float]]:
        """Bottom and top edges of each row, from the top of the page down."""
        if not self.upright:
            return []
        left = min(b[0] for b in self.upright)
        lines = merge_close([b[1] for b in self.level if b[0] <= left + SAME_LINE])
        return list(pairwise(lines))[::-1]

    def band(self, bottom: float, top: float) -> list[Letter]:
        """Letters between two heights. A row's cells share this, which saves most of the work."""
        if self._band[:2] != (bottom, top):
            inside = [item for item in self.letters if bottom <= item.middle < top]
            self._band = (bottom, top, inside)
        return self._band[2]

    def read(self, left: float, bottom: float, right: float, top: float) -> str:
        return write_lines(
            [
                item
                for item in self.band(bottom, top)
                if left <= (item.left + item.right) / 2 < right
            ]
        )

    def header(self, bottom: float, top: float) -> list[str]:
        """Column names. Stages have two columns each, named like "Signed Contract|Planned"."""
        inside = merge_close([b[1] for b in self.level if bottom + 2 < b[1] < top - 2])
        split = inside[0] if inside else bottom
        names = []
        for left, right in self.columns((bottom + split) / 2 if inside else (bottom + top) / 2):
            middle = (left + right) / 2
            above = next(
                (c for c in self.columns((split + top) / 2) if c[0] <= middle <= c[1]),
                (left, right),
            )
            name = squeeze(self.read(above[0], split, above[1], top))
            part = squeeze(self.read(left, bottom, right, split)) if inside else ""
            names.append(f"{name}|{part}" if part in ("Planned", "Actual") else name + part)
        return names


def squeeze(value: str) -> str:
    """Drop all spaces: narrow columns break words anywhere, so spaces in them mean nothing."""
    return "".join(value.split())


def read_tables(path: Path) -> Iterator[Row]:
    document = pdfium.PdfDocument(path)
    try:
        if len(document) > MOST_PAGES:
            raise MergedPlans(f"{len(document)} pages")
        project_id: str | None = None
        section: str | None = None
        names: list[str] = []
        for number in range(len(document)):
            page = Page(document[number])
            if named := PROJECT.search(squeeze(write_lines(page.letters))):
                project_id = named[1]
            for bottom, top in page.rows():
                cells = page.columns((bottom + top) / 2)
                if len(cells) == 1:
                    section = squeeze(page.read(cells[0][0], bottom, cells[0][1], top)) or section
                    names = []
                elif cells and HEADER in squeeze(page.read(cells[0][0], bottom, cells[0][1], top)):
                    names = page.header(bottom, top)
                elif len(cells) == len(names):
                    values = {
                        name: page.read(left, bottom, right, top)
                        for name, (left, right) in zip(names, cells, strict=True)
                    }
                    yield Row(project_id, section, values)
    finally:
        document.close()
