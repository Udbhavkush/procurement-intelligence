from collections import Counter
from datetime import date

import pytest
from sqlalchemy import insert, text

from procurement.models import PlanEntry, ProcurementPlan, Project, Tender
from procurement.plans.check import check_canceled, check_estimate, check_tender, check_window
from procurement.plans.entries import join_lines, read_amount, read_entry, split_reference
from procurement.plans.grid import Row, read_tables
from procurement.plans.load import own_rows
from procurement.plans.warnings import find_warnings, same_reference, similarity

COLUMNS = [20, 120, 180, 240, 300, 360, 420]


def write_pdf(path, lines, words):
    """A one-page PDF with thin filled lines and text, like the ones STEP produces."""
    drawing = "".join(f"{x} {y} {w} {h} re f\n" for x, y, w, h in lines)
    drawing += "".join(f"BT /F1 6 Tf {x} {y} Td ({word}) Tj ET\n" for x, y, word in words)
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 500 300] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(drawing)} >>\nstream\n{drawing}endstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
    ]
    body, offsets = "%PDF-1.4\n", []
    for number, item in enumerate(objects, start=1):
        offsets.append(len(body))
        body += f"{number} 0 obj\n{item}\nendobj\n"
    table = "".join(f"{offset:010d} 00000 n \n" for offset in offsets)
    path.write_text(
        f"{body}xref\n0 6\n0000000000 65535 f \n{table}"
        f"trailer << /Size 6 /Root 1 0 R >>\nstartxref\n{len(body)}\n%%EOF"
    )


def test_plans_of_other_projects_in_the_same_file_are_left_out():
    mine, other = Row("P1", None, {}), Row("P2", None, {})
    assert own_rows([mine, other], "P1") == [mine]
    assert own_rows([other], "P1") == [other]  # additional financing names its parent project


def spaced(x, y, phrase):
    """Place every letter separately, as some plans do. Courier is 3.6 wide at this size."""
    return [(x + i * 3.6, y, letter) for i, letter in enumerate(phrase) if letter != " "]


def test_tables_are_read_from_their_lines(tmp_path):
    tops = [280, 260, 220, 180]  # section title, header, one purchase
    lines = [(20, y, 400, 0.5) for y in tops]
    lines += [(x, 180, 0.5, 80) for x in COLUMNS]
    lines += [(20, 260, 0.5, 20), (420, 260, 0.5, 20)]
    lines += [(300, 240, 120, 0.5)]  # splits the last heading into planned and actual
    words = [
        (24, 290, "Project ID:"),
        (124, 290, "P173820"),
        (24, 268, "GOODS"),
        (24, 240, "Activity Reference No."),
        (124, 240, "Method"),
        (184, 240, "Estimated"),
        (184, 232, "Amount"),
        (244, 240, "Status"),
        (304, 250, "Signed Contract"),
        (304, 228, "Planned"),
        (364, 228, "Actual"),
        *spaced(24, 206, "KE-MOH-1-GO-RFB / Supp"),
        *spaced(24, 198, "ly of beds"),
        (124, 200, "Request for Bids"),
        (184, 200, "1,200.00"),
        (244, 200, "Signed"),
        (304, 200, "2024-01-05"),
    ]
    # The merged heading has no line between its two halves above the split.
    lines = [item for item in lines if item[:2] != (360, 180)] + [(360, 180, 0.5, 60)]
    write_pdf(tmp_path / "plan.pdf", lines, words)
    [row] = read_tables(tmp_path / "plan.pdf")
    assert (row.project_id, row.section) == ("P173820", "GOODS")
    assert row.cells == {
        "ActivityReferenceNo.": "KE-MOH-1-GO-RFB / Supp\nly of beds",
        "Method": "Request for Bids",
        "EstimatedAmount": "1,200.00",
        "Status": "Signed",
        "SignedContract|Planned": "2024-01-05",
        "SignedContract|Actual": "",
    }


@pytest.mark.parametrize(
    ("broken", "expected"),
    [
        ("Supp\nly of beds", "Supply of beds"),
        ("regional level\nambulance", "regional level ambulance"),
        ("1,200.0\n0 units", "1,200.00 units"),
        ("Post-\nReview", "Post-Review"),
    ],
)
def test_words_broken_by_narrow_columns_are_rejoined(broken, expected):
    words = Counter(supply=9, regional=3, level=5, ambulance=4)
    assert join_lines(broken, words) == expected


def test_reference_and_description_are_separated():
    assert split_reference("KE-MOH-27\n5-GO-RFQ / Beds and/or cots") == (
        "KE-MOH-275-GO-RFQ",
        "Beds and/or cots",
    )
    assert split_reference("RW-1-GO-RF\nB/Supply") == ("RW-1-GO-RFB", "Supply")


def cells(**changes):
    return {
        "ActivityReferenceNo./Description": "KE-1-GO-RFB / Beds, contact a.b@moh.go.ke",
        "EstimatedAmount(US$)": "1,200.0\n0",
        "ActualAmount(US$)": "0.00",
        "ProcessStatus": "Pending Im\nplementation",
        "SignedContract|Planned": "2024-01-0\n5",
        **changes,
    }


def test_entry_is_cleaned():
    entry = read_entry("GOODS", cells(), Counter())
    assert (entry.reference_key, entry.category, entry.status) == (
        "KE1GORFB",
        "GO",
        "Pending Implementation",
    )
    assert (entry.estimated_usd, entry.actual_usd) == (1200, None)
    assert entry.planned_signing == date(2024, 1, 5)
    assert entry.stages == {"Signed Contract": {"planned": "2024-01-05"}}
    assert "moh.go.ke" not in entry.description


def test_rows_without_a_reference_or_known_status_are_skipped():
    assert read_entry("GOODS", cells(ProcessStatus=""), Counter()) is None
    blank = {"ActivityReferenceNo./Description": ""}
    assert read_entry("GOODS", cells(**blank), Counter()) is None
    assert read_amount("n/a") is None


def add_plan(conn, document_id, published, items):
    conn.execute(
        insert(ProcurementPlan).values(
            document_id=document_id, project_id="W1", published_on=published, status="read"
        )
    )
    for reference, values in items.items():
        conn.execute(
            insert(PlanEntry).values(
                **{
                    "document_id": document_id,
                    "project_id": "W1",
                    "reference": reference,
                    "reference_key": reference,
                    "category": "GO",
                    "method": "Request for Bids",
                    "status": "Pending Implementation",
                    "stages": {},
                    **values,
                }
            )
        )


@pytest.fixture
def plans(conn):
    conn.execute(insert(Project).values(project_id="W1", name="Watched", country_code="KE"))
    planned = {"planned_signing": date(2023, 1, 1)}
    # Twenty purchases that show a delay of up to 20 days is usual.
    usual = {
        f"U{i}": {**planned, "status": "Signed", "actual_signing": date(2023, 1, 1 + i)}
        for i in range(20)
    }
    beds = "Supply of hospital beds for Nairobi"
    add_plan(
        conn,
        "A",
        date(2022, 6, 1),
        {**usual, "LATE": planned, "OLD": {"planned_signing": date(2020, 1, 1)}},
    )
    add_plan(
        conn,
        "B",
        date(2023, 6, 1),
        {
            # The newer plan moved the date, which must not hide the delay.
            "LATE": {"planned_signing": date(2023, 9, 1)},
            "OLD": {"planned_signing": date(2020, 1, 1)},
            "FIRST": {"status": "Canceled", "description": beds, "estimated_usd": 5000},
            "SECOND": {"description": beds + " County"},
            "OVER": {"status": "Signed", "estimated_usd": 100, "actual_usd": 150},
        },
    )
    conn.execute(text("REFRESH MATERIALIZED VIEW plan_item"))
    return conn


def test_warnings_measure_against_the_original_plan(plans):
    result = find_warnings(plans, "W1")
    found = {w.kind: [c.reference for c in w.cases] for w in result["warnings"]}
    assert found["unsigned"] == ["LATE"]
    assert found["forgotten"] == ["OLD"]
    assert found["planned_again"] == ["FIRST"]
    assert found["over_estimate"] == ["OVER"]
    assert result["plan_date"] == date(2023, 6, 1)
    assert result["warnings"][0].serious


def test_project_without_plans_has_no_warnings(conn):
    assert find_warnings(conn, "NONE")["warnings"] == []


def test_similarity_needs_most_words_in_common():
    assert similarity("Supply of beds, Nairobi", "supply of beds (Nairobi)") == 1
    assert similarity("Construction of classrooms", "Construction of a hospital wing") < 0.5


def test_stray_letter_does_not_make_a_new_reference():
    assert same_reference("SETCSA156233CSQCBS", "ETCSA156233CSQCBS")
    assert not same_reference("ETCSA156233CSQCBS", "ETCSA156234CSQCBS")
    assert not same_reference("KEMOH12GORFB", "KEMOH12GORFBR")
    assert not same_reference("15", "5")


def test_checks_flag_only_what_is_unusual():
    assert check_window(10, 50, [20, 30]).result == "look"
    assert check_window(25, 50, [20, 30]).result == "ok"
    assert check_window(None, 50, [20, 30]).result == "unknown"
    assert check_window(10, 5, [20, 30]).result == "unknown"
    assert check_estimate(1e6, 50, [1e3, 1e4, 1e5]).result == "look"
    assert check_estimate(10, 50, [1e3, 1e4, 1e5]).result == "look"
    assert check_canceled(100, 0.2, 40, 0.35).result == "look"
    assert check_canceled(100, 0.2, 5, 0.9).result == "info"


def test_check_reads_similar_tenders(plans):
    for i in range(20):
        plans.execute(
            insert(Tender).values(
                project_id="W1",
                reference_key=f"T{i}",
                method="Request for Bids",
                procurement_group="GO",
                first_notice_date=date(2023, 1, 1),
                deadline=date(2023, 2, 1),
                duration_status="usable",
            )
        )
    # Purchases already signed when first listed, like the fixture's, say nothing about the risk.
    planned = {f"P{i}": {} for i in range(20)}
    add_plan(plans, "C", date(2022, 1, 1), planned)
    decided = {ref: {"status": "Canceled" if i < 5 else "Signed"} for i, ref in enumerate(planned)}
    add_plan(plans, "D", date(2023, 1, 1), decided)
    plans.execute(text("REFRESH MATERIALIZED VIEW plan_item"))
    window, estimate, canceled = check_tender(plans, "Request for Bids", "GO", 10, None)
    assert window.result == "look"
    assert "31 days" in window.message
    assert estimate.result == "unknown"
    assert "25% of 20 purchases" in canceled.message
