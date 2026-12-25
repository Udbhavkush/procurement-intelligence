"""Past contracts similar to a planned one."""

from dataclasses import dataclass
from datetime import date

from sqlalchemy import Connection, text

from ..embeddings import embed

MIN_SIMILARITY = 0.7
CATEGORIES = {
    "GO": "Goods",
    "CW": "Works",
    "CS": "Consultant Services",
    "NC": "Non-consulting Services",
}

SIMILAR = """
    WITH nearest AS MATERIALIZED (
        SELECT description, 1 - (embedding <=> CAST(:vector AS vector)) AS similarity
        FROM description_embedding ORDER BY embedding <=> CAST(:vector AS vector) LIMIT 400
    )
    SELECT c.contract_number, c.description, c.country, c.method, c.signing_date,
           c.project_id, p.name AS project_name, n.similarity,
           sum(c.amount_usd)::float AS amount_usd,
           array_agg(DISTINCT s.name) AS suppliers,
           max(t.duration_days) FILTER (WHERE t.duration_status = 'usable') AS duration_days
    FROM nearest n
    JOIN contract c USING (description)
    JOIN project p USING (project_id)
    JOIN supplier s USING (supplier_id)
    LEFT JOIN tender t ON t.tender_id = c.tender_id
    WHERE n.similarity >= :min_similarity AND c.category = :category
    GROUP BY c.contract_number, c.description, c.country, c.method, c.signing_date,
             c.project_id, p.name, p.country_code, n.similarity
    ORDER BY n.similarity + CASE WHEN p.country_code = :country THEN 0.1 ELSE 0 END DESC,
             c.signing_date DESC
    LIMIT :limit
"""


@dataclass
class SimilarContract:
    contract_number: str
    description: str
    country: str
    method: str
    signing_date: date
    project_id: str
    project_name: str
    similarity: float
    amount_usd: float
    suppliers: list[str]
    duration_days: int | None


def find_similar(
    conn: Connection, description: str, group: str, country_code: str, limit: int = 8
) -> list[SimilarContract]:
    conn.execute(text("SET LOCAL hnsw.ef_search = 400"))
    rows = conn.execute(
        text(SIMILAR),
        {
            "vector": str(embed([description])[0].tolist()),
            "min_similarity": MIN_SIMILARITY,
            "category": CATEGORIES[group],
            "country": country_code,
            "limit": limit,
        },
    ).mappings()
    return [SimilarContract(**row) for row in rows]
