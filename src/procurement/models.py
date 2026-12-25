"""Structured records. Report tables (document, passage, evidence_link) come with that pipeline."""

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    ForeignKey,
    Identity,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, TIMESTAMP
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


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
