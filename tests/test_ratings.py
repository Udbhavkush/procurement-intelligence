from datetime import date

from procurement.reports.ratings import read_ratings

DAY = date(2024, 1, 1)


def values(doc_type, text):
    return {(r.source, r.dimension, r.rated_on): r.value for r in read_ratings(doc_type, text, DAY)}


def test_progress_report_uses_the_current_column_and_archive_date():
    text = """
 FY 2017 | Seq No: 14 | ARCHIVED on 29-Sep-2023 | ISR57429 |
 Progress towards achievement of PDO         Satisfactory       Moderately Satisfactory
 Overall Implementation Progress (IP)        --                 Moderately Unsatisfactory
 Overall Risk Rating                                            High
"""
    day = date(2023, 9, 29)
    assert values("ISR", text) == {
        ("ISR", "objective_progress", day): "Moderately Satisfactory",
        ("ISR", "implementation_progress", day): "Moderately Unsatisfactory",
        ("ISR", "overall_risk", day): "High",
    }


def test_completion_report_gives_its_own_rating_and_the_history():
    text = """KEY RATINGS

Outcome                 Bank Performance            M&E Quality
Satisfactory            Moderately Satisfactory     High

RATINGS OF PROJECT PERFORMANCE IN ISRs
 05          28-Dec-2018        Moderately Satisfactory   Moderately Unsatisfactory     16.83
"""
    assert values("ICR", text) == {
        ("ICR", "outcome", DAY): "Satisfactory",
        ("ICR", "bank_performance", DAY): "Moderately Satisfactory",
        ("ICR", "monitoring_quality", DAY): "High",
        ("ISR", "objective_progress", date(2018, 12, 28)): "Moderately Satisfactory",
        ("ISR", "implementation_progress", date(2018, 12, 28)): "Moderately Unsatisfactory",
    }


def test_older_completion_report_with_letter_ratings():
    text = """C.1 Performance Rating by ICR
Outcomes:                                      MS
  1     06-29-2006            S                   MU          60.98 SDR
"""
    assert values("ICR", text) == {
        ("ICR", "outcome", DAY): "Moderately Satisfactory",
        ("ISR", "objective_progress", date(2006, 6, 29)): "Satisfactory",
        ("ISR", "implementation_progress", date(2006, 6, 29)): "Moderately Unsatisfactory",
    }


def test_review_reads_the_projects_own_column():
    text = """
Ratings                           ICR                     IEG
Outcome                           Satisfactory            Moderately Satisfactory
Quality of M&E                    High                    Substantial
"""
    assert values("ICRR", text) == {
        ("ICR", "outcome", DAY): "Satisfactory",
        ("ICR", "monitoring_quality", DAY): "High",
    }


def test_review_joins_ratings_wrapped_above_and_below_the_label():
    text = """
Ratings                       ICR                         IEG
                              Moderately
Outcome                                                   Unsatisfactory            ---
                              Satisfactory
"""
    assert values("ICRR", text) == {("ICR", "outcome", DAY): "Moderately Satisfactory"}


def test_review_joins_ratings_wrapped_below_the_label():
    text = """
12. Ratings :                              ICR                   IEG Review
                     Outcome : Moderately                   Moderately           The project had
                               Satisfactory                 Unsatisfactory       of objective
"""
    assert values("ICRR", text) == {("ICR", "outcome", DAY): "Moderately Satisfactory"}
