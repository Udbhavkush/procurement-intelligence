"""Compare what different evaluators said about the same project.

Order of trust: a full independent evaluation, then an independent review, then the project's own
completion report, then its last progress report. Independent evaluators see the finished project
and did not run it. All ratings are still shown, so the user can disagree.
"""

from dataclasses import dataclass
from datetime import date

from sqlalchemy import Connection, text

SCALE = (
    "Highly Unsatisfactory",
    "Unsatisfactory",
    "Moderately Unsatisfactory",
    "Moderately Satisfactory",
    "Satisfactory",
    "Highly Satisfactory",
)
FIRST_POSITIVE = SCALE.index("Moderately Satisfactory")
TRUST = {
    "PPAR": "Independent evaluation",
    "ICRR": "Independent review",
    "ICR": "Project team's completion report",
    "ISR": "Last progress report",
}

LATEST = """
    SELECT DISTINCT ON (r.project_id, r.source)
           r.project_id, p.name AS project_name, r.source, r.rated_on, r.value, r.document_id
    FROM rating r JOIN project p USING (project_id)
    WHERE r.project_id = ANY(:projects)
      AND ((r.source IN ('PPAR', 'ICRR', 'ICR') AND r.dimension = 'outcome')
           OR (r.source = 'ISR' AND r.dimension = 'objective_progress'))
    ORDER BY r.project_id, r.source, r.rated_on DESC
"""


@dataclass
class Opinion:
    source: str
    label: str
    value: str
    rated_on: date
    document_id: str | None


@dataclass
class Conflict:
    project_id: str
    project_name: str
    serious: bool
    most_trusted: Opinion
    opinions: list[Opinion]
    summary: str


def in_sentence(label: str) -> str:
    return label[0].lower() + label[1:]


def compare(project_id: str, project_name: str, opinions: list[Opinion]) -> Conflict | None:
    rated = [o for o in opinions if o.value in SCALE]
    rated.sort(key=lambda o: list(TRUST).index(o.source))
    if len({o.value for o in rated}) < 2:
        return None
    levels = [SCALE.index(o.value) for o in rated]
    crosses = min(levels) < FIRST_POSITIVE <= max(levels)
    best = rated[0]
    others = "; ".join(
        f"the {in_sentence(o.label)} said {o.value}" for o in rated[1:] if o.value != best.value
    )
    return Conflict(
        project_id=project_id,
        project_name=project_name,
        serious=crosses or max(levels) - min(levels) >= 2,
        most_trusted=best,
        opinions=rated,
        summary=f"The {in_sentence(best.label)} rated the outcome {best.value}, but {others}.",
    )


def find_conflicts(conn: Connection, project_ids: list[str]) -> list[Conflict]:
    grouped: dict[tuple[str, str], list[Opinion]] = {}
    for row in conn.execute(text(LATEST), {"projects": project_ids}):
        opinion = Opinion(row.source, TRUST[row.source], row.value, row.rated_on, row.document_id)
        grouped.setdefault((row.project_id, row.project_name), []).append(opinion)
    found = [compare(*project, opinions) for project, opinions in grouped.items()]
    return sorted((c for c in found if c), key=lambda c: not c.serious)
