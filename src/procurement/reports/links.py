"""Infer which report passages bear on which health contracts in the focus countries.

Reports rarely name a contract, so a link is a judgement, not a fact. Embeddings suggest
candidates, then a reranker scores how relevant each one really is. Confidence combines:
- 40%: whether the report covers the contract's own project, or only the same sector and region
- 40%: the reranker's relevance score
- 20%: how close the report's date and the contract's signing date are
The weights and the cut-off were chosen by hand, and every link stores its inputs.
"""

from collections import defaultdict
from collections.abc import Callable

from sqlalchemy import Connection, Engine, delete, insert, text

from ..config import FOCUS_CODES
from ..db import record_run
from ..models import EvidenceLink

PROJECT_WEIGHTS = {"same_project": 1.0, "same_sector": 0.25}
CANDIDATES = 15
LINKS_PER_METHOD = 3
# Links scoring lower than this looked weak in a small sample checked by eye.
MIN_RELEVANCE = 0.2
DAYS_UNTIL_UNRELATED = 5 * 365
QUERY = "Procurement problems, delays or lessons relevant to: {}"

CONTRACTS = """
    SELECT c.contract_number, c.supplier_id, c.project_id, c.description, c.signing_date
    FROM contract c JOIN project p USING (project_id)
    WHERE p.country_code = ANY(:focus) AND p.global_practice ILIKE '%health%'
      AND c.description IS NOT NULL
"""

NEAREST = """
    WITH wanted AS (SELECT DISTINCT project_id, description FROM ({contracts}) c)
    SELECT w.project_id, w.description, n.passage_id, n.text, n.published_on, n.similarity
    FROM wanted w
    JOIN description_embedding e USING (description)
    CROSS JOIN LATERAL ({nearest}) n
"""

CANDIDATE_QUERIES = {
    # "+ 0" stops the approximate index being used: one project has few enough passages to
    # compare exactly.
    "same_project": NEAREST.format(
        contracts=CONTRACTS,
        nearest="""
            SELECT s.passage_id, s.text, d.published_on,
                   1 - (s.embedding <=> e.embedding) AS similarity
            FROM document_project dp
            JOIN document d USING (document_id)
            JOIN passage s USING (document_id)
            WHERE dp.project_id = w.project_id AND s.embedding IS NOT NULL
              AND s.topic IN ('lesson', 'procurement', 'risk', 'implementation')
            ORDER BY (s.embedding <=> e.embedding) + 0
            LIMIT :candidates
        """,
    ),
    "same_sector": NEAREST.format(
        contracts=CONTRACTS,
        nearest="""
            SELECT s.passage_id, s.text, d.published_on,
                   1 - (s.embedding <=> e.embedding) AS similarity
            FROM passage s
            JOIN document d USING (document_id)
            WHERE s.topic IN ('lesson', 'procurement') AND d.doc_type IN ('ICR', 'ICRR', 'PPAR')
              AND NOT EXISTS (
                  SELECT 1 FROM document_project own
                  WHERE own.document_id = d.document_id AND own.project_id = w.project_id
              )
            ORDER BY s.embedding <=> e.embedding
            LIMIT :candidates
        """,
    ),
}

Scorer = Callable[[list[tuple[str, str]]], list[float]]


def confidence(method: str, relevance: float, days_apart: int) -> float:
    closeness = max(0.0, 1 - abs(days_apart) / DAYS_UNTIL_UNRELATED)
    return 0.4 * PROJECT_WEIGHTS[method] + 0.4 * relevance + 0.2 * closeness


def store_links(conn: Connection, score: Scorer) -> dict:
    focus = {"focus": list(FOCUS_CODES)}
    contracts = conn.execute(text(CONTRACTS), focus).all()
    # Keep searching the index until enough rows pass the filters.
    conn.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
    rows: dict[tuple, dict] = {}
    for method, query in CANDIDATE_QUERIES.items():
        found = conn.execute(text(query), {**focus, "candidates": CANDIDATES}).all()
        scores = score([(QUERY.format(c.description), c.text) for c in found])
        relevant = defaultdict(list)
        for candidate, relevance in zip(found, scores, strict=True):
            if relevance >= MIN_RELEVANCE:
                key = (candidate.project_id, candidate.description)
                relevant[key].append((relevance, candidate))
        for contract in contracts:
            matches = relevant[contract.project_id, contract.description]
            matches = sorted(matches, key=lambda match: -match[0])[:LINKS_PER_METHOD]
            for relevance, candidate in matches:
                days_apart = (candidate.published_on - contract.signing_date).days
                key = (contract.contract_number, contract.supplier_id, candidate.passage_id)
                rows[key] = {
                    "contract_number": contract.contract_number,
                    "supplier_id": contract.supplier_id,
                    "passage_id": candidate.passage_id,
                    "method": method,
                    "similarity": candidate.similarity,
                    "relevance": relevance,
                    "days_apart": days_apart,
                    "confidence": confidence(method, relevance, days_apart),
                }
    conn.execute(delete(EvidenceLink))
    if rows:
        conn.execute(insert(EvidenceLink), list(rows.values()))
    linked = {key[:2] for key in rows}
    return {"links": len(rows), "contracts_linked": len(linked), "contracts": len(contracts)}


def link_evidence(engine: Engine) -> None:
    from ..embeddings import relevance

    with record_run(engine, "links") as details, engine.begin() as conn:
        details.update(store_links(conn, relevance))
