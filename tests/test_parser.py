import asyncio

import httpx

from src.parser import (
    SHORTAGES_API_URL,
    build_approvals_params,
    build_shortages_params,
    fetch_openfda_page,
    filter_unseen_records,
    merge_seen_keys,
    normalize_approval,
    normalize_dataset,
    normalize_fda_date,
    normalize_shortage,
    normalize_status,
)

EXPECTED_KEYS = {
    "datasetType",
    "recordKey",
    "genericName",
    "brandName",
    "companyName",
    "status",
    "therapeuticCategory",
    "dosageForm",
    "presentation",
    "availability",
    "shortageReason",
    "updateDate",
    "initialPostingDate",
    "applicationNumber",
    "submissionType",
    "submissionStatusDate",
    "contactInfo",
    "packageNdc",
    "sourceUrl",
}

SAMPLE_SHORTAGE = {
    "update_type": "Reverified",
    "initial_posting_date": "02/14/2022",
    "package_ndc": "0338-0017-41",
    "generic_name": "Dextrose Monohydrate 5% Injection",
    "contact_info": "888-229-0001",
    "availability": "Available",
    "shortage_reason": "Demand increase for the drug",
    "update_date": "12/03/2026",
    "therapeutic_category": ["Endocrinology/Metabolism", "Pediatric", "Pediatric"],
    "dosage_form": "Injection",
    "presentation": "Dextrose 5% In Plastic Container, Injection, 50 g/1000 mL (NDC 0338-0017-41)",
    "company_name": "Baxter Healthcare",
    "status": "Current",
    "openfda": {
        "application_number": ["NDA016673"],
        "brand_name": ["DEXTROSE"],
        "generic_name": ["DEXTROSE MONOHYDRATE"],
        "manufacturer_name": ["Baxter Healthcare Corporation"],
        "package_ndc": ["0338-0017-41"],
    },
}

SAMPLE_APPROVAL = {
    "application_number": "NDA213051",
    "sponsor_name": "NOVO NORDISK",
    "openfda": {
        "brand_name": ["OZEMPIC"],
        "generic_name": ["SEMAGLUTIDE"],
        "manufacturer_name": ["Novo Nordisk"],
        "package_ndc": ["0169-4132-12"],
        "pharm_class_epc": ["GLP-1 Receptor Agonist [EPC]"],
    },
    "products": [
        {
            "product_number": "001",
            "brand_name": "OZEMPIC",
            "active_ingredients": [{"name": "SEMAGLUTIDE", "strength": "2MG/1.5ML"}],
            "dosage_form": "SOLUTION",
            "marketing_status": "Prescription",
        }
    ],
    "submissions": [
        {
            "submission_type": "ORIG",
            "submission_number": "1",
            "submission_status": "AP",
            "submission_status_date": "20171205",
        },
        {
            "submission_type": "SUPPL",
            "submission_number": "35",
            "submission_status": "AP",
            "submission_status_date": "20261202",
            "application_docs": [
                {
                    "id": "87909",
                    "url": "https://www.accessdata.fda.gov/drugsatfda_docs/appletter/2026/213051ltr.pdf",
                    "type": "Letter",
                },
                {
                    "id": "87910",
                    "url": "https://www.accessdata.fda.gov/drugsatfda_docs/label/2026/213051lbl.pdf",
                    "type": "Label",
                },
            ],
        },
    ],
}


def test_lucene_query_builders_and_normalizers():
    assert normalize_dataset("APPROVALS") == "approvals"
    assert normalize_dataset("both") == "both"
    assert normalize_dataset("invalid") == "shortages"

    assert normalize_status("current") == "Current"
    assert normalize_status("to be discontinued") == "To Be Discontinued"
    assert normalize_status("unknown") == "all"

    assert normalize_fda_date("12/03/2026") == "2026-12-03"
    assert normalize_fda_date("20261202") == "2026-12-02"
    assert normalize_fda_date(None) is None

    s_params = build_shortages_params(
        query='semaglutide "test"',
        status="Current",
        dosage_form="Injection",
        limit=25,
        skip=50,
    )
    assert s_params["limit"] == "25"
    assert s_params["skip"] == "50"
    assert s_params["sort"] == "update_date:desc"
    assert 'status:"Current"' in s_params["search"]
    assert 'dosage_form:"Injection"' in s_params["search"]
    assert 'generic_name:"semaglutide test"' in s_params["search"]
    assert 'company_name:"semaglutide test"' in s_params["search"]

    a_params = build_approvals_params(query="Pfizer", dosage_form="Injection", limit=20, skip=0)
    assert a_params["sort"] == "submissions.submission_status_date:desc"
    assert '(products.dosage_form:"INJECTION" OR products.dosage_form:"INJECTABLE")' in a_params["search"]
    assert 'sponsor_name:"PFIZER"' in a_params["search"]
    assert 'openfda.manufacturer_name:"Pfizer"' in a_params["search"]

    plain_params = build_shortages_params(status="all")
    assert "search" not in plain_params


def test_shortage_and_approval_normalization():
    s = normalize_shortage(SAMPLE_SHORTAGE)
    assert set(s.keys()) == EXPECTED_KEYS
    assert s["datasetType"] == "shortage"
    assert s["recordKey"] == "shortage:0338-0017-41:current"
    assert s["genericName"] == "Dextrose Monohydrate 5% Injection"
    assert s["brandName"] == "DEXTROSE"
    assert s["companyName"] == "Baxter Healthcare"
    assert s["status"] == "Current"
    assert s["therapeuticCategory"] == ["Endocrinology/Metabolism", "Pediatric"]
    assert s["dosageForm"] == "Injection"
    assert s["shortageReason"] == "Demand increase for the drug"
    assert s["updateDate"] == "2026-12-03"
    assert s["initialPostingDate"] == "2022-02-14"
    assert s["applicationNumber"] == "NDA016673"
    assert s["submissionType"] is None
    assert s["submissionStatusDate"] is None
    assert s["contactInfo"] == "888-229-0001"
    assert s["packageNdc"] == "0338-0017-41"
    assert s["sourceUrl"] == "https://dps.fda.gov/drugshortages"

    a = normalize_approval(SAMPLE_APPROVAL)
    assert set(a.keys()) == EXPECTED_KEYS
    assert a["datasetType"] == "approval"
    assert a["recordKey"] == "approval:NDA213051:SUPPL:35"
    assert a["genericName"] == "SEMAGLUTIDE"
    assert a["brandName"] == "OZEMPIC"
    assert a["companyName"] == "NOVO NORDISK"
    assert a["status"] == "Prescription"
    assert a["therapeuticCategory"] == ["GLP-1 Receptor Agonist [EPC]"]
    assert a["dosageForm"] == "SOLUTION"
    assert "2MG/1.5ML" in a["presentation"]
    assert a["updateDate"] == "2026-12-02"
    assert a["initialPostingDate"] == "2017-12-05"
    assert a["applicationNumber"] == "NDA213051"
    assert a["submissionType"] == "SUPPL"
    assert a["submissionStatusDate"] == "2026-12-02"
    assert a["packageNdc"] == "0169-4132-12"
    assert a["sourceUrl"].endswith("213051lbl.pdf")


def test_404_empty_response_handled_gracefully():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": {"code": "NOT_FOUND", "message": "No matches found!"}})

    async def _run():
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(transport=transport) as client:
            return await fetch_openfda_page(client, SHORTAGES_API_URL, {"search": 'generic_name:"none"', "limit": "10"})

    payload = asyncio.run(_run())
    assert payload is not None
    assert payload["results"] == []
    assert payload["meta"]["results"]["total"] == 0


def test_only_new_deduplication_and_seen_merge():
    records = [
        {"recordKey": "shortage:0338-0017-41:current"},
        {"recordKey": "shortage:0409-1234-01:current"},
        {"recordKey": "shortage:0409-1234-01:current"},
        {"recordKey": "approval:NDA213051:SUPPL:35"},
    ]

    all_deduped = filter_unseen_records(records, {"shortage:0338-0017-41:current"}, only_new=False)
    assert [r["recordKey"] for r in all_deduped] == [
        "shortage:0338-0017-41:current",
        "shortage:0409-1234-01:current",
        "approval:NDA213051:SUPPL:35",
    ]

    only_fresh = filter_unseen_records(records, {"shortage:0338-0017-41:current"}, only_new=True)
    assert [r["recordKey"] for r in only_fresh] == [
        "shortage:0409-1234-01:current",
        "approval:NDA213051:SUPPL:35",
    ]

    merged = merge_seen_keys(["k1", "k2"], ["k2", "k3", "k4"], max_size=3)
    assert merged == ["k2", "k3", "k4"]


def test_live_openfda_shortages_smoke():
    params = build_shortages_params(status="Current", limit=5, skip=0)
    with httpx.Client(headers={"User-Agent": "VImplement/1.0 (victor.berg@vimplement.com)"}, timeout=25.0) as client:
        r = client.get(SHORTAGES_API_URL, params=params)
        r.raise_for_status()
        payload = r.json()

    results = payload.get("results") or []
    assert len(results) == 5
    normalized = [normalize_shortage(item) for item in results]
    first = normalized[0]
    assert set(first.keys()) == EXPECTED_KEYS
    assert first["datasetType"] == "shortage"
    assert first["recordKey"].startswith("shortage:")
    assert first["genericName"]
    assert first["status"] == "Current"
    assert first["updateDate"] and len(first["updateDate"]) == 10
    assert first["sourceUrl"].startswith("https://")
