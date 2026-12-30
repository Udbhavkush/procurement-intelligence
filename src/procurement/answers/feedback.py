"""Feedback on answers, and the review that decides whether anyone else sees it.

An approved note is shown beside later answers to similar questions. It never changes an answer,
which must rest on the reports alone.
"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import Connection, insert, select, text, update

from ..embeddings import embed
from ..ingest.parse import public_text
from ..models import Feedback

# On ten trial pairs, questions on other topics stayed below 0.84. Some rewordings do too, so a
# note is sometimes left out, which is safer than showing it beside the wrong question.
SAME_QUESTION = 0.85

NOTES = """
    SELECT feedback_id, question, approved_note, reviewed_at,
           1 - (embedding <=> CAST(:vector AS vector)) AS similarity
    FROM feedback
    WHERE status = 'approved' AND embedding IS NOT NULL
      -- A note about one country can be wrong for another.
      AND (country_code IS NULL OR country_code = :country)
      AND 1 - (embedding <=> CAST(:vector AS vector)) >= :limit
    ORDER BY similarity DESC LIMIT 3
"""


@dataclass
class Note:
    feedback_id: int
    question: str
    note: str
    reviewed_at: datetime


def save(conn: Connection, values: dict) -> int:
    values = {**values, "comment": public_text(values.get("comment"))}
    return conn.scalar(insert(Feedback).values(**values).returning(Feedback.feedback_id))


def waiting(conn: Connection) -> list[dict]:
    """Feedback that needs a person. A plain thumbs up has nothing to review."""
    query = (
        select(
            Feedback.feedback_id,
            Feedback.created_at,
            Feedback.question,
            Feedback.country_code,
            Feedback.reason,
            Feedback.comment,
            Feedback.claims,
        )
        .where(Feedback.status == "pending", (~Feedback.helpful) | Feedback.comment.is_not(None))
        .order_by(Feedback.created_at)
    )
    return [dict(row) for row in conn.execute(query).mappings()]


def review(conn: Connection, feedback_id: int, note: str | None) -> bool:
    """Approve a note to show beside later answers, or dismiss the feedback when there is none."""
    note = public_text(note)
    pending = conn.scalar(
        select(Feedback.question)
        .where(Feedback.feedback_id == feedback_id, Feedback.status == "pending")
        .with_for_update()
    )
    if pending is None:
        return False
    conn.execute(
        update(Feedback)
        .where(Feedback.feedback_id == feedback_id)
        .values(
            status="approved" if note else "dismissed",
            approved_note=note,
            reviewed_at=text("now()"),
            embedding=embed([pending])[0] if note else None,
        )
    )
    return True


def notes_for(conn: Connection, question: str, country_code: str | None) -> list[Note]:
    if not conn.scalar(select(Feedback.feedback_id).where(Feedback.status == "approved").limit(1)):
        return []
    values = {
        "vector": str(embed([question])[0].tolist()),
        "country": country_code,
        "limit": SAME_QUESTION,
    }
    return [
        Note(row.feedback_id, row.question, row.approved_note, row.reviewed_at)
        for row in conn.execute(text(NOTES), values)
    ]
