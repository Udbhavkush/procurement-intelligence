from procurement.reports.split import MAX_CHARS, split_report

SENTENCE = "The procurement of medical equipment was delayed because bidders misread the rules. "


def test_passages_keep_their_section_topic_and_pages():
    raw = f"IV. BANK PERFORMANCE\n\nB. FIDUCIARY COMPLIANCE\n\n{SENTENCE * 2}\n\f{SENTENCE * 2}\n"
    [passage] = split_report(raw)
    assert passage.section == "BANK PERFORMANCE > FIDUCIARY COMPLIANCE"
    assert passage.topic == "procurement"
    assert (passage.page_start, passage.page_end) == (1, 2)


def test_new_top_level_heading_replaces_the_old_section():
    raw = f"IV. RISKS\n\nA. DETAIL\n\n{SENTENCE * 2}\n\nV. LESSONS\n\n{SENTENCE * 2}"
    assert [p.section for p in split_report(raw)] == ["RISKS > DETAIL", "LESSONS"]


def test_known_title_counts_without_a_blank_line_after_it():
    [passage] = split_report(f"13. Lessons:\n{SENTENCE * 2}")
    assert passage.topic == "lesson"


def test_numbered_paragraphs_are_not_headings():
    raw = f"57. The preparation of the project was informed by lessons\n{SENTENCE * 2}"
    [passage] = split_report(raw)
    assert passage.section is None
    assert passage.text.startswith("57. The preparation")


def test_contents_running_headers_and_number_tables_are_dropped():
    page = f"The World Bank   Page {{}}\n\n{SENTENCE * 2}\n\n"
    raw = "\f".join(page.format(n) for n in range(1, 6))
    raw += "\fV. LESSONS ................ 35\n\n" + "12.5   33.1   90.0   71.0\n" * 20
    text = " ".join(p.text for p in split_report(raw))
    assert "World Bank" not in text
    assert "LESSONS" not in text
    assert "33.1" not in text


def test_staff_lists_are_dropped():
    raw = f"A. TASK TEAM MEMBERS\n\n{'Jane Example, Senior Specialist, Nairobi. ' * 6}"
    assert split_report(raw) == []


def test_long_paragraphs_are_split_without_losing_text():
    raw = SENTENCE * 60
    passages = split_report(raw)
    assert all(len(p.text) <= MAX_CHARS for p in passages)
    assert " ".join(p.text for p in passages).split() == raw.split()


def test_headings_marked_by_the_pdf_converter():
    [passage] = split_report(f"# Lessons and Recommendations\n\n{SENTENCE * 2}")
    assert passage.topic == "lesson"


def test_pages_are_unknown_when_a_long_report_has_no_page_breaks():
    raw = "\n\n".join([SENTENCE * 2] * 200)
    assert {(p.page_start, p.page_end) for p in split_report(raw)} == {(None, None)}
