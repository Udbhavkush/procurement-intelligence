from datetime import date

import pytest
from sqlalchemy import select

from procurement.db import record_run
from procurement.ingest import records
from procurement.models import Contract, IngestRun, Project, Tender


def contract(number="1", supplier="S1", reference="KE-MOH-1-RFB", signed="05/01/2023"):
    return {
        "WB Contract Number": number,
        "Supplier ID": supplier,
        "Supplier": f"Supplier {supplier}",
        "Supplier Country / Economy": "Kenya",
        "Project ID": "P1",
        "Project Name": "Health Project",
        "Project Global Practice": "Health",
        "Borrower Contract Reference Number": reference,
        "Borrower Country / Economy": "Kenya",
        "Borrower Country / Economy Code": "KE",
        "Region": "Eastern and Southern Africa",
        "Contract Description": "Ultrasound machines",
        "Procurement Category": "Goods",
        "Procurement Method": "Request for Bids",
        "Review type": "Post",
        "Contract Signing Date": signed,
        "Fiscal Year": "2023",
        "Supplier Contract Amount (USD)": "1,000.50",
    }


def notice(
    notice_id="N1", reference="KEMOH1RFB", when=date(2023, 1, 1), kind="Invitation for Bids"
):
    return {
        "notice_id": notice_id,
        "project_id": "P1",
        "notice_type": kind,
        "notice_date": when,
        "deadline": date(2023, 2, 1),
        "reference": reference,
        "reference_key": reference,
        "description": "Ultrasound machines",
        "method": "Request for Bids",
        "procurement_group": "GO",
    }


def test_tender_links_to_every_partner_contract(conn):
    records.store_contracts(conn, "DS", [contract(), contract(supplier="S2")])
    records.store_notices(conn, "P1", [notice(), notice("N2", when=date(2023, 1, 10))])
    records.store_tenders(conn)

    tender = conn.execute(select(Tender.__table__)).mappings().one()
    assert tender["first_notice_date"] == date(2023, 1, 1)
    assert (tender["duration_status"], tender["duration_days"]) == ("usable", 120)
    assert set(conn.scalars(select(Contract.tender_id))) == {tender["tender_id"]}


def test_award_notices_do_not_start_a_tender(conn):
    records.store_contracts(conn, "DS", [contract()])
    records.store_notices(conn, "P1", [notice(kind="Contract Award")])
    assert records.store_tenders(conn)["rows"] == 0


def test_rerun_keeps_ids_and_removes_what_the_source_dropped(conn):
    records.store_contracts(conn, "DS", [contract(str(n)) for n in range(40)])
    records.store_notices(conn, "P1", [notice(), notice("N2", "OTHERREF")])
    records.store_tenders(conn)
    before = dict(conn.execute(select(Tender.reference_key, Tender.tender_id)).all())

    result = records.store_contracts(conn, "DS", [contract(str(n)) for n in range(39)])
    records.store_notices(conn, "P1", [notice()])
    records.store_tenders(conn)
    after = dict(conn.execute(select(Tender.reference_key, Tender.tender_id)).all())

    assert result["removed"] == 1
    assert after == {"KEMOH1RFB": before["KEMOH1RFB"]}


def test_contract_loses_its_link_when_the_tender_disappears(conn):
    records.store_contracts(conn, "DS", [contract()])
    records.store_notices(conn, "P1", [notice()])
    records.store_tenders(conn)
    records.store_notices(conn, "P1", [])
    records.store_tenders(conn)
    assert conn.scalar(select(Contract.tender_id)) is None


def test_shrunken_snapshot_is_refused(conn):
    records.store_contracts(conn, "DS", [contract(str(n)) for n in range(40)])
    with pytest.raises(records.SuspiciousSnapshot):
        records.store_contracts(conn, "DS", [contract()])


def test_contracts_do_not_overwrite_official_project_details(conn):
    conn.execute(Project.__table__.insert().values(project_id="P1", name="Official name"))
    records.store_contracts(conn, "DS", [contract()])
    assert conn.execute(select(Project.name, Project.global_practice)).one() == (
        "Official name",
        "Health",
    )


def test_failed_step_is_recorded(engine):
    with pytest.raises(RuntimeError), record_run(engine, "test"):
        raise RuntimeError("source is down")
    with engine.connect() as conn:
        status, details = conn.execute(select(IngestRun.status, IngestRun.details)).one()
    assert status == "failed"
    assert "source is down" in details["error"]


def test_contracts_fill_in_empty_project_records(conn):
    conn.execute(Project.__table__.insert().values(project_id="P1", name="P1"))
    records.store_contracts(conn, "DS", [contract()])
    assert conn.execute(select(Project.name, Project.country, Project.country_code)).one() == (
        "Health Project",
        "Kenya",
        "KE",
    )
