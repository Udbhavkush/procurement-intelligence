"""Database tables: structured records, reports, and the links between them."""

from datetime import date, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Computed,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

EMBEDDING_SIZE = 384


class Base(DeclarativeBase):
    pass


class Project(Base):
    __tablename__ = "project"

    project_id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    country: Mapped[str | None]
    country_code: Mapped[str | None] = mapped_column(index=True)
    region: Mapped[str | None]
    status: Mapped[str | None]
    approval_date: Mapped[date | None]
    closing_date: Mapped[date | None]
    commitment_usd: Mapped[float | None] = mapped_column(Numeric(18, 2))
    lending_instrument: Mapped[str | None]
    implementing_agency: Mapped[str | None]
    environmental_category: Mapped[str | None]
    es_risk_rating: Mapped[str | None]
    objective: Mapped[str | None]
    # Only the contract data names the practice, e.g. "Health;Education".
    global_practice: Mapped[str | None]


class Supplier(Base):
    __tablename__ = "supplier"

    supplier_id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    country: Mapped[str | None]


class Tender(Base):
    """One procurement package, built from its public notices."""

    __tablename__ = "tender"
    __table_args__ = (UniqueConstraint("project_id", "reference_key"),)

    tender_id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("project.project_id"))
    reference_key: Mapped[str]
    description: Mapped[str | None]
    method: Mapped[str | None]
    procurement_group: Mapped[str | None]
    first_notice_date: Mapped[date]
    deadline: Mapped[date | None]
    first_signing_date: Mapped[date | None]
    duration_days: Mapped[int | None]
    duration_status: Mapped[str] = mapped_column(index=True)


class Notice(Base):
    __tablename__ = "notice"
    __table_args__ = (Index("ix_notice_reference", "project_id", "reference_key"),)

    notice_id: Mapped[str] = mapped_column(primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("project.project_id"))
    notice_type: Mapped[str]
    notice_date: Mapped[date | None]
    deadline: Mapped[date | None]
    reference: Mapped[str | None]
    reference_key: Mapped[str | None]
    description: Mapped[str | None]
    method: Mapped[str | None]
    procurement_group: Mapped[str | None]


class Contract(Base):
    """One supplier's share of a contract: joint ventures have one row per partner."""

    __tablename__ = "contract"
    __table_args__ = (Index("ix_contract_reference", "project_id", "reference_key"),)

    contract_number: Mapped[str] = mapped_column(primary_key=True)
    supplier_id: Mapped[str] = mapped_column(ForeignKey("supplier.supplier_id"), primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("project.project_id"))
    tender_id: Mapped[int | None] = mapped_column(
        ForeignKey("tender.tender_id", ondelete="SET NULL"), index=True
    )
    source: Mapped[str]
    reference: Mapped[str | None]
    reference_key: Mapped[str | None]
    description: Mapped[str | None]
    country: Mapped[str]
    category: Mapped[str]
    method: Mapped[str]
    review_type: Mapped[str | None]
    signing_date: Mapped[date]
    fiscal_year: Mapped[int]
    amount_usd: Mapped[float] = mapped_column(Numeric(18, 2))


class Rating(Base):
    __tablename__ = "rating"

    project_id: Mapped[str] = mapped_column(ForeignKey("project.project_id"), primary_key=True)
    source: Mapped[str] = mapped_column(primary_key=True)
    dimension: Mapped[str] = mapped_column(primary_key=True)
    # Independent ratings give only a fiscal year; the World Bank's ends on 30 June.
    rated_on: Mapped[date] = mapped_column(primary_key=True)
    value: Mapped[str]
    # The report the rating was read from; empty for ratings that came as data.
    document_id: Mapped[str | None] = mapped_column(
        ForeignKey("document.document_id", ondelete="CASCADE"), index=True
    )


class Governance(Base):
    __tablename__ = "governance"

    country_code: Mapped[str] = mapped_column(String(2), primary_key=True)
    year: Mapped[int] = mapped_column(primary_key=True)
    indicator: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[float]


class IngestRun(Base):
    __tablename__ = "ingest_run"

    run_id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    step: Mapped[str] = mapped_column(index=True)
    status: Mapped[str]
    started_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    details: Mapped[dict | None] = mapped_column(JSONB)


class Document(Base):
    __tablename__ = "document"

    document_id: Mapped[str] = mapped_column(primary_key=True)
    doc_type: Mapped[str] = mapped_column(index=True)
    title: Mapped[str]
    published_on: Mapped[date]
    country: Mapped[str | None]
    region: Mapped[str | None]
    url: Mapped[str | None]
    pdf_url: Mapped[str | None]
    text_url: Mapped[str | None]
    # "text" and "pdf" say which file we hold; "unavailable" files are retried on each run.
    file_status: Mapped[str | None] = mapped_column(index=True)
    # Reports are split again when this falls behind the current splitter.
    split_version: Mapped[int | None]
    ratings: Mapped[list | None] = mapped_column(JSONB)


class DocumentProject(Base):
    __tablename__ = "document_project"

    document_id: Mapped[str] = mapped_column(
        ForeignKey("document.document_id", ondelete="CASCADE"), primary_key=True
    )
    project_id: Mapped[str] = mapped_column(
        ForeignKey("project.project_id"), primary_key=True, index=True
    )


class Passage(Base):
    __tablename__ = "passage"
    __table_args__ = (
        UniqueConstraint("document_id", "position"),
        Index("ix_passage_search", "search", postgresql_using="gin"),
        Index(
            "ix_passage_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    passage_id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    document_id: Mapped[str] = mapped_column(ForeignKey("document.document_id", ondelete="CASCADE"))
    position: Mapped[int]
    section: Mapped[str | None]
    topic: Mapped[str] = mapped_column(index=True)
    page_start: Mapped[int | None]
    page_end: Mapped[int | None]
    text: Mapped[str]
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_SIZE))
    search: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed("to_tsvector('english', coalesce(section, '') || ' ' || text)", persisted=True),
    )


class DescriptionEmbedding(Base):
    """Embeddings of contract and tender descriptions, stored once per distinct text."""

    __tablename__ = "description_embedding"
    __table_args__ = (
        Index(
            "ix_description_embedding",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    description: Mapped[str] = mapped_column(primary_key=True)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_SIZE))


class EvidenceLink(Base):
    """An inferred link: reports rarely name a contract, so each link keeps its reasons."""

    __tablename__ = "evidence_link"
    __table_args__ = (
        ForeignKeyConstraint(
            ["contract_number", "supplier_id"],
            ["contract.contract_number", "contract.supplier_id"],
            ondelete="CASCADE",
        ),
    )

    contract_number: Mapped[str] = mapped_column(primary_key=True)
    supplier_id: Mapped[str] = mapped_column(primary_key=True)
    passage_id: Mapped[int] = mapped_column(
        ForeignKey("passage.passage_id", ondelete="CASCADE"), primary_key=True, index=True
    )
    method: Mapped[str]
    similarity: Mapped[float]
    relevance: Mapped[float]
    days_apart: Mapped[int]
    confidence: Mapped[float]


class ProcurementPlan(Base):
    """One published revision of a project's procurement plan."""

    __tablename__ = "procurement_plan"

    document_id: Mapped[str] = mapped_column(primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("project.project_id"), index=True)
    published_on: Mapped[date]
    pdf_url: Mapped[str | None]
    # "read" plans are never fetched again; "unavailable" ones are retried on each run.
    status: Mapped[str | None] = mapped_column(index=True)


class PlanEntry(Base):
    """One planned purchase as one revision of the plan described it.

    Every revision is kept, so a model can be shown only what was known at the time.
    """

    __tablename__ = "plan_entry"
    __table_args__ = (Index("ix_plan_entry_reference", "project_id", "reference_key"),)

    document_id: Mapped[str] = mapped_column(
        ForeignKey("procurement_plan.document_id", ondelete="CASCADE"), primary_key=True
    )
    reference_key: Mapped[str] = mapped_column(primary_key=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("project.project_id"))
    reference: Mapped[str]
    description: Mapped[str | None]
    category: Mapped[str | None]
    review_type: Mapped[str | None]
    method: Mapped[str | None]
    market_approach: Mapped[str | None]
    estimated_usd: Mapped[float | None] = mapped_column(Numeric(18, 2))
    actual_usd: Mapped[float | None] = mapped_column(Numeric(18, 2))
    status: Mapped[str]
    planned_signing: Mapped[date | None]
    actual_signing: Mapped[date | None]
    planned_completion: Mapped[date | None]
    actual_completion: Mapped[date | None]
    stages: Mapped[dict] = mapped_column(JSONB)


class Feedback(Base):
    """What a user thought of an answer. It changes nothing until a person has reviewed it."""

    __tablename__ = "feedback"

    feedback_id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        TIMESTAMP(timezone=True), server_default=func.now()
    )
    question: Mapped[str]
    country_code: Mapped[str | None] = mapped_column(String(2))
    project_id: Mapped[str | None] = mapped_column(ForeignKey("project.project_id"))
    helpful: Mapped[bool]
    reason: Mapped[str | None]
    comment: Mapped[str | None]
    # The claims as shown, because a later answer to the same question can differ.
    claims: Mapped[list] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(server_default="pending", index=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(TIMESTAMP(timezone=True))
    # What the reviewer approved: a correction shown beside later answers to similar questions.
    approved_note: Mapped[str | None]
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBEDDING_SIZE))
