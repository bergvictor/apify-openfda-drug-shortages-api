"""Apify Actor entry point for OpenFDA Drug Shortages & NDC Approvals API."""
from __future__ import annotations

from typing import Any, Callable

import httpx
from apify import Actor

from .parser import (
    APPROVALS_API_URL,
    SHORTAGES_API_URL,
    build_approvals_params,
    build_shortages_params,
    fetch_openfda_page,
    filter_unseen_records,
    merge_seen_keys,
    normalize_approval,
    normalize_dataset,
    normalize_shortage,
    normalize_status,
)

HEADERS = {
    "User-Agent": "VImplement/1.0 (victor.berg@vimplement.com)",
    "Accept": "application/json",
}
SEEN_STORE_DEFAULT = "openfda-drug-shortages-seen"
SEEN_KEY = "seen_fda_drug_keys"
MAX_SEEN_KEYS = 20000
MAX_PAGES_PER_DATASET = 15


async def _collect_dataset(
    *,
    client: httpx.AsyncClient,
    url: str,
    build_params: Callable[[int, int], dict[str, str]],
    normalizer: Callable[[dict[str, Any]], dict[str, Any]],
    target_limit: int,
    only_new: bool,
    run_seen: set[str],
    pushed_records: list[dict[str, Any]],
    new_keys: list[str],
) -> tuple[int, int, bool]:
    """Paginate one OpenFDA endpoint, normalize, push, and charge PPE per record."""
    if target_limit <= 0:
        return 0, 0, False

    page_size = 100 if only_new else min(100, target_limit)
    collected_here = 0
    total_available = 0
    pages_fetched = 0
    budget_exhausted = False

    for page_idx in range(MAX_PAGES_PER_DATASET):
        if collected_here >= target_limit or budget_exhausted:
            break

        skip = page_idx * page_size
        payload = await fetch_openfda_page(
            client, url, build_params(page_size, skip), on_warning=Actor.log.warning
        )
        if not payload:
            break

        pages_fetched += 1
        meta_results = (payload.get("meta") or {}).get("results") or {}
        total_available = int(meta_results.get("total") or 0)
        raw_results = payload.get("results") or []
        if not raw_results:
            break

        normalized = [normalizer(item) for item in raw_results if isinstance(item, dict)]
        fresh = filter_unseen_records(normalized, run_seen, only_new=True)

        for rec in fresh:
            if collected_here >= target_limit:
                break
            await Actor.push_data(rec)
            pushed_records.append(rec)
            collected_here += 1
            key = rec.get("recordKey") or ""
            if key:
                run_seen.add(key)
                new_keys.append(key)
            try:
                charge_res = await Actor.charge("record", count=1)
                if getattr(charge_res, "event_charge_limit_reached", False):
                    budget_exhausted = True
                    break
            except Exception:
                pass

        if len(raw_results) < page_size:
            break
        if total_available and skip + len(raw_results) >= total_available:
            break

    return total_available, pages_fetched, budget_exhausted


async def main() -> None:
    async with Actor:
        inp = await Actor.get_input() or {}

        dataset = normalize_dataset(inp.get("dataset"))
        query = str(inp.get("query") or "").strip()
        status = normalize_status(inp.get("status"))
        dosage_form = str(inp.get("dosageForm") or "").strip()
        only_new = bool(inp.get("onlyNew", False))
        max_records = max(1, min(1000, int(inp.get("maxRecords", 50) or 50)))
        state_store_name = str(inp.get("stateStoreName") or SEEN_STORE_DEFAULT).strip() or SEEN_STORE_DEFAULT

        seen_store = None
        seen_list: list[str] = []
        seen_keys: set[str] = set()
        if only_new:
            seen_store = await Actor.open_key_value_store(name=state_store_name)
            prev = await seen_store.get_value(SEEN_KEY)
            if isinstance(prev, list):
                seen_list = [str(x) for x in prev if str(x).strip()]
                seen_keys = set(seen_list)

        pushed_records: list[dict[str, Any]] = []
        new_keys: list[str] = []
        run_seen: set[str] = set(seen_keys) if only_new else set()
        total_available = 0
        pages_fetched = 0
        budget_exhausted = False

        shortages_limit = max_records if dataset == "shortages" else ((max_records + 1) // 2 if dataset == "both" else 0)

        async with httpx.AsyncClient(headers=HEADERS, timeout=25.0) as client:
            if dataset in ("shortages", "both"):
                avail, pages, budget_exhausted = await _collect_dataset(
                    client=client,
                    url=SHORTAGES_API_URL,
                    build_params=lambda lim, sk: build_shortages_params(
                        query=query,
                        status=status,
                        dosage_form=dosage_form,
                        limit=lim,
                        skip=sk,
                    ),
                    normalizer=normalize_shortage,
                    target_limit=shortages_limit,
                    only_new=only_new,
                    run_seen=run_seen,
                    pushed_records=pushed_records,
                    new_keys=new_keys,
                )
                total_available += avail
                pages_fetched += pages

            if dataset in ("approvals", "both") and not budget_exhausted:
                approvals_limit = max_records - len(pushed_records)
                avail, pages, budget_exhausted = await _collect_dataset(
                    client=client,
                    url=APPROVALS_API_URL,
                    build_params=lambda lim, sk: build_approvals_params(
                        query=query,
                        dosage_form=dosage_form,
                        limit=lim,
                        skip=sk,
                    ),
                    normalizer=normalize_approval,
                    target_limit=approvals_limit,
                    only_new=only_new,
                    run_seen=run_seen,
                    pushed_records=pushed_records,
                    new_keys=new_keys,
                )
                total_available += avail
                pages_fetched += pages

        if only_new and seen_store is not None and new_keys:
            updated = merge_seen_keys(seen_list, new_keys, max_size=MAX_SEEN_KEYS)
            await seen_store.set_value(SEEN_KEY, updated)

        by_dataset: dict[str, int] = {}
        by_status: dict[str, int] = {}
        for rec in pushed_records:
            ds = rec.get("datasetType") or "unknown"
            by_dataset[ds] = by_dataset.get(ds, 0) + 1
            st = rec.get("status") or "Unknown"
            by_status[st] = by_status.get(st, 0) + 1

        await Actor.set_value(
            "OUTPUT",
            {
                "ok": len(pushed_records),
                "total": len(pushed_records),
                "totalAvailable": total_available,
                "pagesFetched": pages_fetched,
                "byDataset": by_dataset,
                "byStatus": by_status,
                "filters": {
                    "dataset": dataset,
                    "query": query or None,
                    "status": status,
                    "dosageForm": dosage_form or None,
                    "onlyNew": only_new,
                    "maxRecords": max_records,
                },
            },
        )
