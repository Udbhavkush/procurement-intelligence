"""Turn a report's plain text into passages that keep their section and page numbers."""

import re
from collections import Counter
from dataclasses import dataclass

TARGET_CHARS = 1200
MAX_CHARS = 1800
MIN_CHARS = 120
# Increase after changing how reports are split, so stored reports are split again.
SPLIT_VERSION = 1
# The PDF converter marks the headings it recognises.
MARKED_HEADING = "# "

NUMBERED_HEADING = re.compile(
    r"^(?P<mark>annex\s+\w{1,3}[.:]?|\d{1,2}(\.\d{1,2})*\.?|[IVX]{1,5}\.|[A-Ha-h][.)])\s+(?P<title>[A-Z(].*)$",
    re.IGNORECASE,
)
PLAIN_HEADINGS = re.compile(
    r"^(implementation status and key decisions|implementation status overview|key decisions.*|"
    r"key issues.*|risks?|results|overall ratings|recommendations|"
    r"lessons( learned| and recommendations)?:?|executive summary|summary|preface|procurement|"
    r"project development objectives|components table|comments)$",
    re.IGNORECASE,
)
# Titles trusted as headings even when the text starts on the very next line.
KNOWN_TITLES = re.compile(
    r"^(lessons|ratings|(assessment of )?outcomes?\b|efficiency|efficacy|relevance|objectives|"
    r"achievement|risk to|risks|assessment|(quality|design) (at|of)|m&e|monitoring|safeguards|"
    r"fiduciary|procurement|key factors|bank performance|borrower performance|other issues|"
    r"project (data|objectives|context)|comments on)",
    re.IGNORECASE,
)
STAFF_TABLE = re.compile(r"\bNames? \| Title|task team members", re.IGNORECASE)
# These sections list staff names and hold nothing a user would search for.
SKIPPED_SECTIONS = re.compile(
    r"task team|team members|staff time|staff inputs|list of (persons|people)|persons met|"
    r"table of contents|^contents$|abbreviations|acronyms",
    re.IGNORECASE,
)
TOPICS = (
    ("lesson", re.compile(r"lesson|recommendation", re.IGNORECASE)),
    ("procurement", re.compile(r"procurement|fiduciary", re.IGNORECASE)),
    ("risk", re.compile(r"\brisks?\b", re.IGNORECASE)),
    (
        "implementation",
        re.compile(
            r"implementation status|key decisions|key issues|during implementation|"
            r"factors.*affect|affect.*implementation",
            re.IGNORECASE,
        ),
    ),
)


# More text than this on one page means the page breaks are missing.
LONGEST_PAGE = 9000


@dataclass
class Passage:
    section: str | None
    topic: str
    # None when the text arrived without page breaks.
    page_start: int | None
    page_end: int | None
    text: str


def topic_of(section: str | None) -> str:
    for topic, pattern in TOPICS:
        if section and pattern.search(section):
            return topic
    return "other"


def running_lines(pages: list[str]) -> set[str]:
    """Headers and footers: lines that repeat, apart from page numbers, on many pages."""
    if len(pages) < 4:
        return set()
    counts = Counter(
        key for page in pages for key in {mask(line) for line in page.splitlines()} if key
    )
    return {key for key, count in counts.items() if count >= max(3, len(pages) * 0.4)}


def mask(line: str) -> str:
    return re.sub(r"\d+", "#", " ".join(line.split()))


def clean_line(line: str) -> str:
    """Keep column gaps visible so table rows stay readable once whitespace is collapsed."""
    return " ".join(re.sub(r"\s{3,}", " | ", line.strip()).split())


def heading_level(mark: str) -> int:
    mark = mark.rstrip(".:)")
    if mark.lower().startswith("annex") or re.fullmatch(r"[IVX]+", mark):
        return 1
    if mark[0].isdigit():
        return 1 + mark.count(".")
    return 2


def find_heading(line: str, next_line: str) -> tuple[int, str] | None:
    """Return a heading's level and title. Numbered paragraphs look similar but run on."""
    if line.startswith(MARKED_HEADING):
        title = line.removeprefix(MARKED_HEADING)
        match = NUMBERED_HEADING.match(title)
        return (heading_level(match["mark"]), match["title"]) if match else (2, title)
    if len(line) > 110 or " | " in line or re.search(r"\.{4,}|[,;]$", line):
        return None
    if PLAIN_HEADINGS.match(line):
        return 1, line
    match = NUMBERED_HEADING.match(line)
    if not match or not re.search(r"[A-Za-z]{3}", match["title"]):
        return None
    mark, title = match["mark"], match["title"]
    if title.endswith(".") and not title.isupper():
        return None
    runs_on = bool(next_line) and mark[0].isdigit() and not title.isupper()
    if runs_on and not (KNOWN_TITLES.match(title) and len(title) < 70):
        return None
    return heading_level(mark), title


def is_mostly_numbers(text: str) -> bool:
    visible = re.sub(r"\s", "", text)
    return sum(c.isalpha() for c in visible) < 0.65 * len(visible)


def split_long(text: str) -> list[str]:
    if len(text) <= MAX_CHARS:
        return [text]
    pieces, current = [], ""
    for sentence in re.split(r"(?<=[.;:?!])\s+", text):
        while len(sentence) > MAX_CHARS:
            cut = sentence.rfind(" ", 0, MAX_CHARS)
            cut = cut if cut > 0 else MAX_CHARS
            pieces += [p for p in (current, sentence[:cut]) if p]
            current, sentence = "", sentence[cut:].strip()
        if current and len(current) + len(sentence) > TARGET_CHARS:
            pieces.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    return [*pieces, current] if current else pieces


def split_report(raw: str) -> list[Passage]:
    pages = raw.replace("\x00", "").split("\f")
    repeated = running_lines(pages)
    passages: list[Passage] = []
    path: dict[int, str] = {}
    paragraph: list[str] = []
    paragraph_page = 1
    chunk: list[tuple[int, int, str]] = []

    def close_chunk() -> None:
        nonlocal chunk
        if chunk:
            section = " > ".join(path[level] for level in sorted(path)) or None
            text = "\n".join(piece for _, _, piece in chunk)
            keep = (
                len(text) >= MIN_CHARS
                and not is_mostly_numbers(text)
                and not STAFF_TABLE.search(text)
            )
            if keep and not (section and SKIPPED_SECTIONS.search(section)):
                passages.append(
                    Passage(section, topic_of(section), chunk[0][0], chunk[-1][1], text)
                )
        chunk = []

    def close_paragraph(page: int) -> None:
        nonlocal paragraph
        if paragraph:
            for piece in split_long(" ".join(paragraph)):
                size = sum(len(text) for _, _, text in chunk)
                if chunk and size + len(piece) > TARGET_CHARS:
                    close_chunk()
                chunk.append((paragraph_page, page, piece))
        paragraph = []

    last_page = 1
    for number, page in enumerate(pages, start=1):
        lines = [clean_line(li) for li in page.splitlines() if mask(li) not in repeated]
        for index, line in enumerate(lines):
            if not line:
                # A page break in mid-sentence is not the end of a paragraph.
                if paragraph and (index > 0 and paragraph[-1][-1] in ".:;?!"):
                    close_paragraph(last_page)
                elif paragraph and any(lines[:index]):
                    close_paragraph(last_page)
                continue
            if re.search(r"\.{5,}\s*\d*$", line):
                continue
            next_line = lines[index + 1] if index + 1 < len(lines) else ""
            if heading := find_heading(line, next_line):
                close_paragraph(last_page)
                close_chunk()
                level, title = heading
                path = {k: v for k, v in path.items() if k < level}
                path[level] = title
                continue
            if not paragraph:
                paragraph_page = number
            paragraph.append(line)
            last_page = number
    close_paragraph(last_page)
    close_chunk()
    if len(pages) == 1 and sum(len(p.text) for p in passages) > LONGEST_PAGE:
        for passage in passages:
            passage.page_start = passage.page_end = None
    return passages
