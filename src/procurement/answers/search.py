"""Find report passages and past contracts that bear on a question or a planned tender."""

from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import Connection, text

from ..config import FOCUS_CODES
from ..embeddings import embed_query, relevance

CANDIDATES = 40
# Standard constant for combining rankings: it stops one list's top result from dominating.
RANK_CONSTANT = 60
MAX_PER_DOCUMENT = 2
# Small enough that a nearby country never outranks clearly better evidence.
SAME_COUNTRY_BONUS = 0.1
FOCUS_BONUS = 0.05


@dataclass
class Evidence:
    passage_id: int
    text: str
    section: str | None
    topic: str
    page_start: int | None
    page_end: int | None
    document_id: str
    doc_type: str
    title: str
    country: str | None
    country_codes: list[str]
    published_on: date
    pdf_url: str | None
    project_ids: list[str]
    relevance: float = 0.0
    score: float = 0.0


@dataclass
class Filters:
    country_code: str | None = None
    topics: list[str] = field(default_factory=list)
    project_id: str | None = None


# Keywords are joined with OR: a question's exact words rarely all appear in one passage.
SEARCH = """
    WITH allowed AS NOT MATERIALIZED (
        SELECT s.* FROM passage s
        WHERE s.embedding IS NOT NULL
          AND (:any_topic OR s.topic = ANY(:topics))
          AND (:any_project OR EXISTS (
              SELECT 1 FROM document_project x
              WHERE x.document_id = s.document_id AND x.project_id = :project_id))
    ),
    keywords AS (
        SELECT to_tsquery('simple', string_agg(quote_literal(word), ' | ')) AS query
        FROM unnest(tsvector_to_array(to_tsvector('english', :question))) word
    ),
    by_meaning AS (
        SELECT passage_id, row_number() OVER (ORDER BY distance) AS place FROM (
            SELECT passage_id, embedding <=> CAST(:vector AS vector) AS distance
            FROM allowed ORDER BY embedding <=> CAST(:vector AS vector) LIMIT :candidates
        ) nearest
    ),
    by_keyword AS (
        SELECT passage_id, row_number() OVER (ORDER BY rank DESC) AS place FROM (
            SELECT passage_id, ts_rank_cd(search, query, 1) AS rank
            FROM allowed, keywords WHERE search @@ query ORDER BY rank DESC LIMIT :candidates
        ) matching
    ),
    combined AS (
        SELECT passage_id, sum(1.0 / (:rank_constant + place)) AS score
        FROM (SELECT * FROM by_meaning UNION ALL SELECT * FROM by_keyword) both_lists
        GROUP BY passage_id ORDER BY score DESC LIMIT :candidates
    )
    SELECT s.passage_id, s.text, s.section, s.topic, s.page_start, s.page_end,
           d.document_id, d.doc_type, d.title, d.country, d.published_on, d.pdf_url,
           p.project_ids, p.country_codes
    FROM combined c
    JOIN passage s USING (passage_id)
    JOIN document d USING (document_id)
    JOIN LATERAL (
        SELECT array_agg(project_id) AS project_ids,
               array_remove(array_agg(DISTINCT country_code), NULL) AS country_codes
        FROM document_project JOIN project USING (project_id)
        WHERE document_id = d.document_id
    ) p ON true
"""


def find_evidence(
    conn: Connection, question: str, filters: Filters, limit: int = 8
) -> list[Evidence]:
    conn.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
    rows = conn.execute(
        text(SEARCH),
        {
            "question": question,
            "vector": str(embed_query(question).tolist()),
            "any_topic": not filters.topics,
            "topics": filters.topics,
            "any_project": filters.project_id is None,
            "project_id": filters.project_id,
            "candidates": CANDIDATES,
            "rank_constant": RANK_CONSTANT,
        },
    ).mappings()
    found = [Evidence(**row) for row in rows]
    scores = relevance([(question, item.text) for item in found])
    for item, value in zip(found, scores, strict=True):
        item.relevance = value
        item.score = value + place_bonus(item, filters.country_code)
    return diversify(sorted(found, key=lambda item: -item.score), limit)


def place_bonus(item: Evidence, country_code: str | None) -> float:
    if country_code and country_code in item.country_codes:
        return SAME_COUNTRY_BONUS
    return FOCUS_BONUS if set(item.country_codes) & set(FOCUS_CODES) else 0.0


def word_overlap(first: str, second: str) -> float:
    a, b = set(first.lower().split()), set(second.lower().split())
    return len(a & b) / max(1, min(len(a), len(b)))


def diversify(ranked: list[Evidence], limit: int) -> list[Evidence]:
    """Avoid repeats: reviews often copy whole paragraphs from the report they review."""
    chosen: list[Evidence] = []
    for item in ranked:
        same_document = sum(c.document_id == item.document_id for c in chosen)
        copied = any(word_overlap(item.text, c.text) > 0.8 for c in chosen)
        if same_document < MAX_PER_DOCUMENT and not copied:
            chosen.append(item)
        if len(chosen) == limit:
            break
    return chosen
