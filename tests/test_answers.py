import sys
from datetime import date

import pytest
from sqlalchemy import create_engine

from procurement.answers import checks, graph
from procurement.answers.conflicts import Opinion, compare
from procurement.answers.search import Evidence, Filters, diversify, place_bonus

TEXT = "A contract worth US$2.4 million was late because letters of credit were delayed."


def evidence(passage_id=1, text=TEXT, relevance=0.9, document_id="D1", codes=("UG",)):
    return Evidence(
        passage_id=passage_id,
        text=text,
        section=None,
        topic="procurement",
        page_start=1,
        page_end=1,
        document_id=document_id,
        doc_type="ICR",
        title="Uganda Health Project",
        country="Uganda",
        country_codes=list(codes),
        published_on=date(2020, 1, 1),
        pdf_url=None,
        project_ids=["P1"],
        relevance=relevance,
        score=relevance,
    )


def claim(text="In Uganda, late letters of credit delayed a contract.", citations=(1,)):
    return graph.Claim(kind="risk", text=text, citations=list(citations))


def always(score):
    return lambda source, text, claim: score


def check(claims, support=1.0):
    return graph.check_claims(graph.Draft(claims=claims), [evidence()], always(support))


def test_supported_claim_is_kept():
    kept, problems = check([claim()])
    assert [c.passage_ids for c in kept] == [[1]]
    assert problems == []


@pytest.mark.parametrize(
    ("bad", "reason"),
    [
        (claim(citations=[7]), "does not exist"),
        (claim(citations=[]), "does not exist"),
        (claim("A Uganda contract worth $3.1 million was late."), "3.1"),
        (claim("In Uganda, STEP delayed a contract."), "STEP"),
        (claim("In Uganda, the firm Siemens was late."), "Siemens"),
    ],
)
def test_claims_the_source_does_not_back_are_removed(bad, reason):
    kept, [problem] = check([bad])
    assert kept == []
    assert reason in problem


def test_unsupported_claim_is_removed():
    kept, [problem] = check([claim()], support=0.1)
    assert kept == []
    assert "not clearly stated" in problem


def test_numbers_match_despite_formatting():
    assert checks.missing_numbers("12 lots and 1,500 beds", ["twelve lots, 1500 beds"]) == set()


def test_claims_are_compared_with_single_sentences_and_groups():
    assert checks.windows("One. Two; three. Four. Five.") == [
        "One.",
        "Two; three.",
        "Four.",
        "Five.",
        "One. Two; three. Four.",
        "Two; three. Four. Five.",
    ]


class Writer:
    """Stands in for the language model and returns prepared replies in order."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.prompts = []

    def __call__(self):
        return self

    def with_structured_output(self, *_, **__):
        return self

    def invoke(self, prompt):
        self.prompts.append(str(prompt))
        return self.replies.pop(0)


def answer(writer, *searches):
    pages = list(searches)
    asked = []

    def search(conn, question, filters, limit):
        asked.append(question)
        return pages.pop(0)

    built = graph.build_graph(create_engine("sqlite://"), writer, search, always(1.0))
    steps = list(graph.run(built, "Why was it late?", Filters()))
    return [name for name, _ in steps], steps[-1][1], asked


def test_weak_evidence_triggers_one_rewrite_then_declines():
    writer = Writer(graph.Rewrite(question="Better question"))
    steps, state, asked = answer(writer, [evidence(relevance=0.05)], [evidence(relevance=0.05)])
    assert steps == ["search", "rewrite", "search", "decline"]
    assert asked == ["Why was it late?", "Better question"]
    assert state["status"] == "not_enough_evidence"
    assert state["claims"] == []


def test_failed_claims_are_explained_to_the_second_draft():
    bad = graph.Draft(claims=[claim("In Uganda, STEP delayed a contract.")])
    writer = Writer(bad, graph.Draft(claims=[claim()]))
    steps, state, _ = answer(writer, [evidence()])
    assert steps == ["search", "write", "check", "write", "check", "finish"]
    assert "STEP" in writer.prompts[1]
    assert [c.text for c in state["claims"]] == [claim().text]


def test_no_claims_left_means_no_answer():
    bad = graph.Draft(claims=[claim(citations=[9])])
    steps, state, _ = answer(Writer(bad, bad), [evidence()])
    assert steps[-1] == "decline"
    assert state["status"] == "not_enough_evidence"


def test_results_avoid_copies_and_one_report_dominating():
    items = [
        evidence(1),
        evidence(2, document_id="D2"),
        *(evidence(n, text=f"point{n} detail{n} fact{n}") for n in range(3, 6)),
    ]
    assert [e.passage_id for e in diversify(items, 8)] == [1, 3]


def test_same_country_counts_more_than_the_focus_region():
    assert place_bonus(evidence(), "UG") > place_bonus(evidence(), "KE") > 0
    assert place_bonus(evidence(codes=("NG",)), "KE") == 0


def opinion(source, value):
    return Opinion(source, source, value, date(2020, 1, 1), None)


def test_independent_review_outranks_the_projects_own_rating():
    found = compare(
        "P1",
        "Project",
        [opinion("ISR", "Satisfactory"), opinion("ICRR", "Moderately Unsatisfactory")],
    )
    assert found.most_trusted.source == "ICRR"
    assert found.serious


def test_small_differences_are_conflicts_but_not_serious():
    found = compare(
        "P1", "P", [opinion("ICR", "Satisfactory"), opinion("ICRR", "Moderately Satisfactory")]
    )
    assert not found.serious
    assert compare("P1", "P", [opinion("ICR", "Satisfactory")]) is None


def test_answering_code_does_not_load_pytorch_until_a_model_is_used():
    # The test run also loads LightGBM, and the two crash when they share a process.
    assert "torch" not in sys.modules
