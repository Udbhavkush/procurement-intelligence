"""Pure functions that turn World Bank rows into table rows."""

import re
from datetime import date, datetime

MIN_REFERENCE_LENGTH = 3
MAX_DURATION_DAYS = 1500
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
# The World Bank still uses some withdrawn country codes; governance scores use current ones.
CURRENT_CODES = {"GZ": "PS", "TP": "TL", "YF": "RS", "ZR": "CD"}
# Countries the contract data leaves without a code.
CODES_BY_NAME = {"Cote d'Ivoire": "CI", "Somalia, Federal Republic of": "SO"}
DATE_FORMATS = ("%Y-%m-%d", "%m/%d/%Y", "%d-%b-%Y")


def text(value: object) -> str | None:
    cleaned = " ".join(str(value or "").replace("\x00", "").split())
    return cleaned or None


def public_text(value: object) -> str | None:
    """Free text sometimes includes an official's email address."""
    return text(EMAIL.sub("[email removed]", str(value or "")))


def country_code(code: str | None, name: str | None = None) -> str | None:
    code = text(code) or CODES_BY_NAME.get(name or "")
    return CURRENT_CODES.get(code, code)


def parse_date(value: str | None) -> date | None:
    if not value or not value.strip():
        return None
    day = re.split(r"[T ]", value.strip())[0]
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(day, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Unrecognised date: {value!r}")


def parse_amount(value: str | None) -> float | None:
    return float(value.replace(",", "")) if value and value.strip() else None


def reference_key(reference: str | None) -> str | None:
    """Borrower references differ in punctuation and case between sources."""
    key = re.sub(r"[^A-Z0-9]", "", (reference or "").upper())
    return key if len(key) >= MIN_REFERENCE_LENGTH else None


def duration_status(
    notice: date, deadline: date | None, signed: date | None
) -> tuple[str, int | None]:
    """Say whether notice-to-signing is a believable duration, and if not, why."""
    if signed is None:
        return "no_contract", None
    days = (signed - notice).days
    if days <= 0:
        return "signed_before_notice", days
    if deadline and notice >= deadline:
        return "notice_after_deadline", days
    if deadline and signed < deadline:
        return "signed_before_deadline", days
    if days > MAX_DURATION_DAYS:
        return "too_long", days
    return "usable", days


def project_row(raw: dict) -> dict:
    return {
        "project_id": raw["id"],
        "name": text(raw.get("project_name")) or raw["id"],
        "country": text(next(iter(raw.get("countryname") or []), None)),
        "country_code": country_code(next(iter(raw.get("countrycode") or []), None)),
        "region": text(raw.get("regionname")),
        "status": text(raw.get("projectstatusdisplay")),
        "approval_date": parse_date(raw.get("boardapprovaldate")),
        "closing_date": parse_date(raw.get("closingdate")),
        "commitment_usd": parse_amount(raw.get("totalamt")),
        "lending_instrument": text(raw.get("lendinginstr")),
        "implementing_agency": text(raw.get("impagency")),
        "environmental_category": text(raw.get("envassesmentcategorycode")),
        "es_risk_rating": text(raw.get("esrc_ovrl_risk_rate")),
        "objective": text(raw.get("pdo")),
    }


def notice_row(raw: dict) -> dict:
    return {
        "notice_id": raw["id"],
        "project_id": raw["project_id"],
        "notice_type": raw["notice_type"],
        "notice_date": parse_date(raw.get("noticedate")),
        "deadline": parse_date(raw.get("submission_deadline_date")),
        "reference": text(raw.get("bid_reference_no")),
        "reference_key": reference_key(raw.get("bid_reference_no")),
        "description": public_text(raw.get("bid_description")),
        "method": text(raw.get("procurement_method_name")),
        "procurement_group": text(raw.get("procurement_group")),
    }


def contract_row(raw: dict, source: str) -> dict:
    reference = raw["Borrower Contract Reference Number"]
    return {
        "contract_number": raw["WB Contract Number"].strip(),
        "supplier_id": raw["Supplier ID"].strip(),
        "project_id": raw["Project ID"].strip(),
        "source": source,
        "reference": text(reference),
        "reference_key": reference_key(reference),
        "description": public_text(raw["Contract Description"]),
        "country": raw["Borrower Country / Economy"].strip(),
        "category": text(raw["Procurement Category"]),
        "method": text(raw["Procurement Method"]),
        "review_type": text(raw["Review type"]),
        "signing_date": parse_date(raw["Contract Signing Date"]),
        "fiscal_year": int(raw["Fiscal Year"]),
        "amount_usd": parse_amount(raw["Supplier Contract Amount (USD)"]),
    }
