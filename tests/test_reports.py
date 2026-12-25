from datetime import date

import pytest
from sqlalchemy import insert, select, update

from procurement.models import (
    Contract,
    DescriptionEmbedding,
    Document,
    EvidenceLink,
    Passage,
    Project,
    Rating,
    Supplier,
)
from procurement.reports import catalog, links, load

LESSON = "V. LESSONS\n\n" + "Bidders need clear technical specifications for equipment. " * 4


def raw_document(**changes):
    return {
        "id": "D1",
        "docty": "Implementation Completion and Results Report",
        "docdt": "2020-01-01T05:00:00Z",
        "projectid": "P1,P2",
        "lang": "English",
        "sectr": {"0": {"sector": "Health"}},
        "display_title": "Health report",
        "pdfurl": "http://documents.worldbank.org/a.pdf",
        **changes,
    }


def add_report(conn, document_id="D1", projects=("P1",), doc_type="ICR", when=date(2020, 1, 1)):
    for project_id in projects:
        if not conn.scalar(select(Project.project_id).where(Project.project_id == project_id)):
            conn.execute(
                insert(Project).values(
                    project_id=project_id,
                    name=project_id,
                    country_code="KE",
                    global_practice="Health",
                )
            )
    row = {
        "document_id": document_id,
        "doc_type": doc_type,
        "title": "Health report",
        "published_on": when,
        "project_ids": list(projects),
    }
    load.store_catalog(conn, [row])


def test_catalog_reads_every_project_and_uses_https():
    row = catalog.document_row(raw_document())
    assert row["project_ids"] == ["P1", "P2"]
    assert row["pdf_url"].startswith("https://")


@pytest.mark.parametrize(
    "changes",
    [
        {"lang": "French"},
        {"docdt": "2005-01-01T05:00:00Z"},
        {"docty": "Procurement Plan"},
        {"projectid": None},
    ],
)
def test_catalog_skips_reports_we_cannot_use(changes):
    assert catalog.document_row(raw_document(**changes)) is None


def test_splitting_again_replaces_passages(conn):
    add_report(conn)
    for _ in range(2):
        load.store_report(conn, "D1", "ICR", date(2020, 1, 1), LESSON)
    [passage] = conn.execute(select(Passage.topic, Passage.position)).all()
    assert tuple(passage) == ("lesson", 0)


def test_rating_from_the_original_progress_report_wins(conn):
    add_report(conn, "ISR1", doc_type="ISR", when=date(2019, 1, 1))
    add_report(conn, "ICR1")
    rating = {"source": "ISR", "dimension": "objective_progress", "rated_on": "2019-01-01"}
    for document_id, value in (("ISR1", "Satisfactory"), ("ICR1", "Unsatisfactory")):
        conn.execute(
            update(Document)
            .where(Document.document_id == document_id)
            .values(ratings=[{**rating, "value": value}])
        )
    load.rebuild_ratings(conn)
    [row] = conn.execute(select(Rating.value, Rating.document_id)).all()
    assert tuple(row) == ("Satisfactory", "ISR1")


def test_ratings_in_reports_on_several_projects_are_not_assigned(conn):
    add_report(conn, projects=("P1", "P2"))
    rating = {"source": "ICR", "dimension": "outcome", "rated_on": "2020-01-01", "value": "High"}
    conn.execute(update(Document).values(ratings=[rating]))
    assert load.rebuild_ratings(conn) == 0


def vector(first, second):
    return [first, second] + [0.0] * 382


def test_links_need_relevance_and_prefer_the_contracts_own_project(conn):
    add_report(conn, "OWN", projects=("P1",))
    add_report(conn, "OTHER", projects=("P2",))
    for document_id in ("OWN", "OTHER"):
        load.store_report(conn, document_id, "ICR", date(2020, 1, 1), LESSON)
    conn.execute(update(Passage).values(embedding=vector(1.0, 0.0)))
    conn.execute(insert(Supplier).values(supplier_id="S", name="S"))
    for number, description, direction in (
        ("1", "Ultrasound machines", vector(0.9, 0.436)),
        ("2", "Unrelated", vector(0.0, 1.0)),
    ):
        conn.execute(
            insert(DescriptionEmbedding).values(description=description, embedding=direction)
        )
        conn.execute(
            insert(Contract).values(
                contract_number=number,
                supplier_id="S",
                project_id="P1",
                source="DS",
                description=description,
                country="Kenya",
                category="Goods",
                method="Request for Bids",
                signing_date=date(2020, 1, 1),
                fiscal_year=2020,
                amount_usd=1,
            )
        )

    def score(pairs):
        return [0.8 if "Ultrasound" in query else 0.01 for query, _ in pairs]

    result = links.store_links(conn, score)
    assert result == {"links": 2, "contracts_linked": 1, "contracts": 2}
    rows = conn.execute(select(EvidenceLink.method, EvidenceLink.confidence)).all()
    by_method = {row.method: row.confidence for row in rows}
    assert by_method["same_project"] == pytest.approx(0.4 + 0.32 + 0.2)
    assert by_method["same_sector"] == pytest.approx(0.1 + 0.32 + 0.2)
