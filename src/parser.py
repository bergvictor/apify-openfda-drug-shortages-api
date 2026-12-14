"""Pure OpenFDA Drug Shortages & Drugs@FDA Approvals query builder, normalizers, and deduplication helpers."""
from __future__ import annotations

import asyncio
import hashlib
import re
from typing import Any, Callable

import httpx

SHORTAGES_API_URL = "https://api.fda.gov/drug/shortages.json"
APPROVALS_API_URL = "https://api.fda.gov/drug/drugsfda.json"
FDA_SHORTAGES_PORTAL_URL = "https://dps.fda.gov/drugshortages"
FDA_DRUGSFDA_OVERVIEW_URL = "https://www.accessdata.fda.gov/scripts/cder/daf/index.cfm?event=overview.process&ApplNo="
FDA_DRUGSFDA_BASE_URL = "https://www.accessdata.fda.gov/scripts/cder/daf/"

VALID_DATASETS: frozenset[str] = frozenset({"shortages", "approvals", "both"})
_STATUS_LOOKUP: dict[str, str] = {
    "all": "all",
    "current": "Current",
    "resolved": "Resolved",
    "to be discontinued": "To Be Discontinued",
    "discontinued": "Discontinued",
}
_APPROVAL_DOSAGE_SYNONYMS: dict[str, tuple[str, ...]] = {
    "injection": ("INJECTION", "INJECTABLE"),
    "injectable": ("INJECTION", "INJECTABLE"),
}

_RE_WS = re.compile(r"\s+")
_RE_MDY = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
_RE_YMD_COMPACT = re.compile(r"^(\d{4})(\d{2})(\d{2})$")
_RE_DIGITS = re.compile(r"(\d+)$")
_RE_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def _clean_str(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    return s or None


def _first_str(val: Any) -> str | None:
    if isinstance(val, list):
        for item in val:
            s = _clean_str(item)
            if s:
                return s
        return None
    return _clean_str(val)


def _unique_strs(values: Any) -> list[str]:
    if not isinstance(values, list):
        single = _clean_str(values)
        return [single] if single else []
    out: list[str] = []
    seen: set[str] = set()
    for item in values:
        s = _clean_str(item)
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


def _escape_lucene(term: str) -> str:
    cleaned = str(term or "").replace("\\", " ").replace('"', " ")
    return _RE_WS.sub(" ", cleaned).strip()


def normalize_dataset(raw: Any) -> str:
    val = str(raw or "shortages").strip().lower()
    return val if val in VALID_DATASETS else "shortages"


def normalize_status(raw: Any) -> str:
    val = _RE_WS.sub(" ", str(raw or "all").strip().lower())
    return _STATUS_LOOKUP.get(val, "all")


def normalize_fda_date(val: Any) -> str | None:
    """Convert OpenFDA MM/DD/YYYY or YYYYMMDD dates into ISO YYYY-MM-DD."""
    s = _clean_str(val)
    if not s:
        return None
    m = _RE_MDY.match(s)
    if m:
        month, day, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        return f"{year:04d}-{month:02d}-{day:02d}"
    m = _RE_YMD_COMPACT.match(s)
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return s


def build_shortages_params(
    *,
    query: str = "",
    status: str = "all",
    dosage_form: str = "",
    limit: int = 50,
    skip: int = 0,
) -> dict[str, str]:
    """Build OpenFDA /drug/shortages.json query parameters."""
    clauses: list[str] = []
    norm_status = normalize_status(status)
    if norm_status != "all":
        clauses.append(f'status:"{norm_status}"')

    df = _escape_lucene(dosage_form)
    if df:
        clauses.append(f'dosage_form:"{df}"')

    q = _escape_lucene(query)
    if q:
        clauses.append(
            f'(generic_name:"{q}" OR openfda.brand_name:"{q}" OR openfda.generic_name:"{q}" '
            f'OR openfda.substance_name:"{q}" OR company_name:"{q}" OR therapeutic_category:"{q}")'
        )

    params: dict[str, str] = {
        "limit": str(max(1, min(100, int(limit)))),
        "skip": str(max(0, int(skip))),
        "sort": "update_date:desc",
    }
    if clauses:
        params["search"] = " AND ".join(clauses)
    return params


def build_approvals_params(
    *,
    query: str = "",
    dosage_form: str = "",
    limit: int = 50,
    skip: int = 0,
) -> dict[str, str]:
    """Build OpenFDA /drug/drugsfda.json query parameters."""
    clauses: list[str] = []

    df = _escape_lucene(dosage_form)
    if df:
        synonyms = _APPROVAL_DOSAGE_SYNONYMS.get(df.lower())
        if synonyms:
            or_part = " OR ".join(f'products.dosage_form:"{s}"' for s in synonyms)
            clauses.append(f"({or_part})")
        else:
            clauses.append(f'products.dosage_form:"{df}"')

    q = _escape_lucene(query)
    if q:
        # sponsor_name in drugsfda is indexed uppercase-exact; uppercase ensures matches like "Pfizer" -> "PFIZER".
        clauses.append(
            f'(products.active_ingredients.name:"{q}" OR products.brand_name:"{q}" '
            f'OR openfda.generic_name:"{q}" OR openfda.brand_name:"{q}" '
            f'OR openfda.manufacturer_name:"{q}" OR sponsor_name:"{q.upper()}")'
        )

    params: dict[str, str] = {
        "limit": str(max(1, min(100, int(limit)))),
        "skip": str(max(0, int(skip))),
        "sort": "submissions.submission_status_date:desc",
    }
    if clauses:
        params["search"] = " AND ".join(clauses)
    return params


def normalize_shortage(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize an OpenFDA /drug/shortages.json record into the unified output schema."""
    openfda = raw.get("openfda") if isinstance(raw.get("openfda"), dict) else {}
    generic_name = _clean_str(raw.get("generic_name")) or _first_str(openfda.get("generic_name"))
    brand_name = _first_str(openfda.get("brand_name"))
    company_name = _clean_str(raw.get("company_name")) or _first_str(openfda.get("manufacturer_name"))
    status = _clean_str(raw.get("status"))
    dosage_form = _clean_str(raw.get("dosage_form"))
    presentation = _clean_str(raw.get("presentation"))
    package_ndc = _clean_str(raw.get("package_ndc")) or _first_str(openfda.get("package_ndc"))
    related_link = _clean_str(raw.get("related_info_link"))
    source_url = related_link if related_link and related_link.startswith(("http://", "https://")) else FDA_SHORTAGES_PORTAL_URL

    status_slug = _RE_NON_ALNUM.sub("-", (status or "unknown").lower()).strip("-") or "unknown"
    if package_ndc:
        record_key = f"shortage:{package_ndc}:{status_slug}"
    else:
        sig = f"{generic_name or ''}|{company_name or ''}|{dosage_form or ''}|{presentation or ''}"
        record_key = f"shortage:{hashlib.sha1(sig.encode('utf-8')).hexdigest()[:12]}:{status_slug}"

    return {
        "datasetType": "shortage",
        "recordKey": record_key,
        "genericName": generic_name,
        "brandName": brand_name,
        "companyName": company_name,
        "status": status,
        "therapeuticCategory": _unique_strs(raw.get("therapeutic_category")),
        "dosageForm": dosage_form,
        "presentation": presentation,
        "availability": _clean_str(raw.get("availability")),
        "shortageReason": _clean_str(raw.get("shortage_reason")),
        "updateDate": normalize_fda_date(raw.get("update_date")),
        "initialPostingDate": normalize_fda_date(raw.get("initial_posting_date")),
        "applicationNumber": _first_str(openfda.get("application_number")),
        "submissionType": None,
        "submissionStatusDate": None,
        "contactInfo": _clean_str(raw.get("contact_info")),
        "packageNdc": package_ndc,
        "sourceUrl": source_url,
    }


def _select_primary_product(products: list[dict[str, Any]]) -> dict[str, Any]:
    for p in products:
        ms = str(p.get("marketing_status") or "").lower()
        if ms in ("prescription", "over-the-counter"):
            return p
    return products[0] if products else {}


def _submission_sort_key(sub: dict[str, Any]) -> tuple[str, int, int]:
    date_str = _clean_str(sub.get("submission_status_date")) or ""
    is_ap = 1 if str(sub.get("submission_status") or "").upper() == "AP" else 0
    try:
        num = int(str(sub.get("submission_number") or "0"))
    except ValueError:
        num = 0
    return (date_str, is_ap, num)


def _pick_approval_source_url(app_num: str | None, latest_sub: dict[str, Any]) -> str:
    docs = latest_sub.get("application_docs") if isinstance(latest_sub.get("application_docs"), list) else []
    fallback_doc_url: str | None = None
    for doc in docs:
        if not isinstance(doc, dict):
            continue
        url = _clean_str(doc.get("url"))
        if not url or not url.startswith(("http://", "https://")):
            continue
        if str(doc.get("type") or "").lower() == "label":
            return url
        if not fallback_doc_url:
            fallback_doc_url = url
    if fallback_doc_url:
        return fallback_doc_url
    if app_num:
        m = _RE_DIGITS.search(app_num)
        if m:
            return f"{FDA_DRUGSFDA_OVERVIEW_URL}{m.group(1)}"
    return FDA_DRUGSFDA_BASE_URL


def normalize_approval(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize an OpenFDA /drug/drugsfda.json record into the unified output schema."""
    openfda = raw.get("openfda") if isinstance(raw.get("openfda"), dict) else {}
    products = [p for p in (raw.get("products") or []) if isinstance(p, dict)]
    submissions = [s for s in (raw.get("submissions") or []) if isinstance(s, dict)]

    primary = _select_primary_product(products)
    latest_sub = max(submissions, key=_submission_sort_key) if submissions else {}

    orig_dates = [
        _clean_str(s.get("submission_status_date"))
        for s in submissions
        if str(s.get("submission_type") or "").upper() == "ORIG" and _clean_str(s.get("submission_status_date"))
    ]
    all_dates = [
        _clean_str(s.get("submission_status_date"))
        for s in submissions
        if _clean_str(s.get("submission_status_date"))
    ]
    earliest_raw = min(orig_dates) if orig_dates else (min(all_dates) if all_dates else None)

    ing_names: list[str] = []
    strengths: list[str] = []
    for ing in primary.get("active_ingredients") or []:
        if not isinstance(ing, dict):
            continue
        name = _clean_str(ing.get("name"))
        strength = _clean_str(ing.get("strength"))
        if name and name not in ing_names:
            ing_names.append(name)
        if strength and strength not in strengths:
            strengths.append(strength)

    generic_name = "; ".join(ing_names) if ing_names else _first_str(openfda.get("generic_name"))
    brand_name = _clean_str(primary.get("brand_name")) or _first_str(openfda.get("brand_name"))
    company_name = _clean_str(raw.get("sponsor_name")) or _first_str(openfda.get("manufacturer_name"))
    dosage_form = _clean_str(primary.get("dosage_form"))
    marketing_status = _clean_str(primary.get("marketing_status"))
    sub_type = _clean_str(latest_sub.get("submission_type"))
    sub_num = _clean_str(latest_sub.get("submission_number"))
    sub_status = _clean_str(latest_sub.get("submission_status"))
    sub_date = normalize_fda_date(latest_sub.get("submission_status_date"))
    app_num = _clean_str(raw.get("application_number"))

    pres_parts = [p for p in (brand_name, dosage_form, "; ".join(strengths) if strengths else None) if p]
    presentation = ", ".join(pres_parts) if pres_parts else None

    if app_num:
        record_key = f"approval:{app_num}:{sub_type or 'NA'}:{sub_num or '0'}"
    else:
        sig = f"{brand_name or ''}|{generic_name or ''}|{company_name or ''}|{sub_date or ''}"
        record_key = f"approval:{hashlib.sha1(sig.encode('utf-8')).hexdigest()[:12]}"

    return {
        "datasetType": "approval",
        "recordKey": record_key,
        "genericName": generic_name,
        "brandName": brand_name,
        "companyName": company_name,
        "status": marketing_status or ("Approved" if sub_status == "AP" else sub_status),
        "therapeuticCategory": _unique_strs(openfda.get("pharm_class_epc")),
        "dosageForm": dosage_form,
        "presentation": presentation,
        "availability": marketing_status,
        "shortageReason": None,
        "updateDate": sub_date,
        "initialPostingDate": normalize_fda_date(earliest_raw),
        "applicationNumber": app_num,
        "submissionType": sub_type,
        "submissionStatusDate": sub_date,
        "contactInfo": None,
        "packageNdc": _first_str(openfda.get("package_ndc")) or _first_str(openfda.get("product_ndc")),
        "sourceUrl": _pick_approval_source_url(app_num, latest_sub),
    }


def filter_unseen_records(
    records: list[dict[str, Any]],
    seen_keys: set[str],
    *,
    only_new: bool,
) -> list[dict[str, Any]]:
    """Deduplicate records within a run and drop previously seen recordKeys when only_new=True."""
    out: list[dict[str, Any]] = []
    batch_seen: set[str] = set()
    for rec in records:
        key = str(rec.get("recordKey") or "").strip()
        if key:
            if key in batch_seen:
                continue
            if only_new and key in seen_keys:
                continue
            batch_seen.add(key)
        out.append(rec)
    return out


def merge_seen_keys(
    existing: list[str],
    new_keys: list[str],
    *,
    max_size: int = 20000,
) -> list[str]:
    """Append newly emitted record keys without duplicates, keeping the most recent max_size entries."""
    seen = set(existing)
    merged = list(existing)
    for key in new_keys:
        clean = str(key or "").strip()
        if clean and clean not in seen:
            seen.add(clean)
            merged.append(clean)
    return merged[-max_size:]


async def fetch_openfda_page(
    client: httpx.AsyncClient,
    url: str,
    params: dict[str, str],
    *,
    on_warning: Callable[[str], None] | None = None,
) -> dict[str, Any] | None:
    """Fetch one OpenFDA API page, treating HTTP 404 gracefully as zero matching records."""
    for attempt in range(3):
        try:
            r = await client.get(url, params=params, timeout=25.0)
            if r.status_code == 404:
                return {"results": [], "meta": {"results": {"total": 0}}}
            if r.status_code in (429, 502, 503, 504) and attempt < 2:
                await asyncio.sleep(1.0 * (attempt + 1))
                continue
            if r.status_code != 200:
                if on_warning:
                    on_warning(f"OpenFDA returned HTTP {r.status_code} for {url}: {r.text[:200]}")
                return None
            return r.json()
        except Exception as exc:
            if attempt < 2:
                await asyncio.sleep(1.0 * (attempt + 1))
                continue
            if on_warning:
                on_warning(f"OpenFDA fetch error for {url}: {exc}")
            return None
    return None
