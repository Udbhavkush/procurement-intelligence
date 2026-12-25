"""Read reports that the World Bank offers only as a PDF."""

from pathlib import Path

from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.types.doc import DocItemLabel, DoclingDocument, TableItem

from .split import MARKED_HEADING

HEADINGS = {DocItemLabel.SECTION_HEADER, DocItemLabel.TITLE}
SKIPPED = {DocItemLabel.PAGE_HEADER, DocItemLabel.PAGE_FOOTER, DocItemLabel.PICTURE}


def make_converter() -> DocumentConverter:
    # These PDFs contain real text, so optical character recognition would only slow this down.
    options = PdfPipelineOptions(do_ocr=False)
    return DocumentConverter(
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)}
    )


def to_text(document: DoclingDocument) -> str:
    """Write one block per paragraph and a form feed per page, like the World Bank's text files."""
    pages: dict[int, list[str]] = {number: [] for number in range(1, len(document.pages) + 1)}
    for item, _ in document.iterate_items():
        if item.label in SKIPPED or not item.prov:
            continue
        if isinstance(item, TableItem):
            grid = item.data.grid
            rows = ["   ".join(" ".join(cell.text.split()) for cell in row) for row in grid]
            block = "\n".join(rows)
        else:
            block = " ".join(getattr(item, "text", "").split())
            if item.label in HEADINGS:
                block = MARKED_HEADING + block
        if block.strip():
            pages.setdefault(item.prov[0].page_no, []).append(block)
    return "\f".join("\n\n".join(pages[number]) for number in sorted(pages))


def convert(converter: DocumentConverter, source: Path, target: Path) -> None:
    text = to_text(converter.convert(source).document)
    partial = target.with_suffix(".part")
    partial.write_text(text, encoding="utf-8")
    partial.replace(target)
