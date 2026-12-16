# OpenFDA Drug Shortages & NDC Approvals API

Fast, zero-proxy **US OpenFDA Drug Shortages & Drugs@FDA Approvals API** — extract live FDA drug shortages (current, resolved, to be discontinued), package NDCs, availability notes, shortage reasons, manufacturer contacts, and Drugs@FDA NDA/ANDA/BLA approvals straight from the official US FDA REST APIs at **`$5 / 1,000` records** (`$0.005/record`, `$0/mo` minimum).

> **Try free & compare before you automate:**
> - **Free Live Browser Checker (zero signup):** [Free FDA Drug Shortages & NDC Lookup](https://vimplement-tools.pages.dev/fda-drug-shortages/)
> - **BOFU Comparison:** [Pharma, Biotech & FDA API Suite (Drug Shortages + 510(k) + ClinicalTrials)](https://vimplement-tools.pages.dev/pharma-biotech-fda-api/)
> - **Ecosystem & Setup:** [22 Free Tools](https://vimplement-tools.pages.dev) · [22 MIT n8n Workflows](https://vimplement-tools.pages.dev/n8n-templates/) · [22 Live APIs](https://apify.com/vimplement) · [Done-For-You 48h Pipeline Setup (`$299` flat)](https://vimplement-tools.pages.dev/dfy-setup/)

## Why Use This API vs `$500–$2,000/mo` Cortellis & Evaluate Pharma

| Feature | This Actor (`vimplement`) | Cortellis / Evaluate Pharma | Hospital Shortage Trackers | DIY OpenFDA Scripts |
| --- | --- | --- | --- | --- |
| **Pricing** | **`$5 / 1,000` records** (`$0.005/rec`, `$0/mo`) | `$500–$2,000+/mo` annual license | `$300+/mo` seat fee | Engineering & hosting time |
| **Data Sources** | **Official `drug/shortages.json` + `drug/drugsfda.json`** | Curated enterprise feed | Manual web portals | Separate unaligned schemas |
| **Proxies / API Keys** | **None required** | Enterprise license | Login required | Manual query & retry logic |
| **Unified Schema & ISO Dates** | **19 normalized fields + ISO `YYYY-MM-DD`** | Proprietary export | CSV export only | Mixed `MM/DD/YYYY` & `YYYYMMDD` |
| **OpenFDA Quirks Handled** | **Graceful HTTP 404 empty handling + uppercase sponsor matching** | N/A | N/A | Crashes on 404 / misses `PFIZER` |
| **Delta Deduplication (`onlyNew`)** | **Built-in KV store (`seen_fda_drug_keys`, dupes free)** | Email digest only | Manual checks | DIY database |
| **MCP + n8n Native** | **Yes** (Official MCP Registry + MIT n8n workflows) | No native MCP | No native MCP | Custom HTTP glue |

## 10-Second Claude Code / Cursor MCP Setup

Add this to Claude Desktop, Claude Code, Cursor, VS Code, or Windsurf (or generate multi-Actor configs at **[vimplement-tools.pages.dev/mcp-server/](https://vimplement-tools.pages.dev/mcp-server/)**):

```json
{
  "mcpServers": {
    "openfda-drug-shortages": {
      "type": "http",
      "url": "https://mcp.apify.com/?actors=vimplement/openfda-drug-shortages-ndc-approvals-api",
      "headers": {
        "Authorization": "Bearer YOUR_APIFY_TOKEN"
      }
    }
  }
}
```

- **n8n Synchronous Endpoint:** `POST https://api.apify.com/v2/acts/vimplement~openfda-drug-shortages-ndc-approvals-api/run-sync-get-dataset-items`
- **Done-For-You 48h FDA Pipeline (`$299` flat):** [Get daily shortage & approval alerts wired into Slack, ERP, Teams, or n8n](https://vimplement-tools.pages.dev/dfy-setup/) — `$0` retainer.

## What This Actor Extracts

- **Official FDA Drug Shortages (`dataset: "shortages"`):** Queries `https://api.fda.gov/drug/shortages.json` sorted newest-first (`update_date:desc`), with filters for shortage `status` (`Current`, `Resolved`, `To Be Discontinued`, `Discontinued`), `dosageForm` (`Injection`, `Tablet`, `Capsule`), and free-text `query` across generic/brand names, active substances, manufacturers, and therapeutic categories.
- **Drugs@FDA NDA/ANDA/BLA Approvals (`dataset: "approvals"`):** Queries `https://api.fda.gov/drug/drugsfda.json` sorted by latest submission status date (`submissions.submission_status_date:desc`), extracting application numbers, submission types (`ORIG`, `SUPPL`), established pharmacologic classes, package NDCs, strengths, and direct FDA label/overview URLs.
- **Combined Mode (`dataset: "both"`):** Pulls both live FDA drug shortages and recent Drugs@FDA approvals into one unified 19-field schema in a single run.
- **Cross-Run Deduplication (`onlyNew`):** Stores seen `recordKey` values in an Apify named Key-Value Store (`seen_fda_drug_keys`) so daily hospital pharmacy Slack or n8n workflows emit **only newly posted shortages, status transitions, or approvals**.

## Transparent Pay-Per-Event Pricing

- **Actor start:** `$0.001`
- **Per extracted record (`record`):** `$0.005` (`$5` per `1,000` records — previously seen records skipped by `onlyNew` are free).

## Example Input

```json
{
  "dataset": "shortages",
  "query": "",
  "status": "Current",
  "dosageForm": "",
  "onlyNew": false,
  "maxRecords": 50
}
```

## Example Output Item

```json
{
  "datasetType": "shortage",
  "recordKey": "shortage:0338-0017-41:current",
  "genericName": "Dextrose Monohydrate 5% Injection",
  "brandName": "DEXTROSE",
  "companyName": "Baxter Healthcare",
  "status": "Current",
  "therapeuticCategory": [
    "Endocrinology/Metabolism",
    "Gastroenterology",
    "Other",
    "Pediatric"
  ],
  "dosageForm": "Injection",
  "presentation": "Dextrose 5% In Plastic Container, Injection, 50 g/1000 mL (NDC 0338-0017-41)",
  "availability": "Available",
  "shortageReason": "Demand increase for the drug",
  "updateDate": "2026-12-03",
  "initialPostingDate": "2022-02-14",
  "applicationNumber": "NDA016673",
  "submissionType": null,
  "submissionStatusDate": null,
  "contactInfo": "888-229-0001",
  "packageNdc": "0338-0017-41",
  "sourceUrl": "https://dps.fda.gov/drugshortages"
}
```

## Quickstart: Python

```python
from apify_client import ApifyClient

client = ApifyClient("YOUR_APIFY_TOKEN")
run = client.actor("vimplement/openfda-drug-shortages-ndc-approvals-api").call(
    run_input={
        "dataset": "shortages",
        "status": "Current",
        "dosageForm": "Injection",
        "maxRecords": 25,
    }
)
for rec in client.dataset(run["defaultDatasetId"]).iterate_items():
    print(f"{rec['updateDate']} | {rec['status']} | {rec['genericName']} ({rec['companyName']}) NDC={rec['packageNdc']}")
```

## Quickstart: n8n Daily Hospital Shortage & Approval Alerts

1. Add the **Apify -> Run Actor and Get Dataset Items** node (or `POST https://api.apify.com/v2/acts/vimplement~openfda-drug-shortages-ndc-approvals-api/run-sync-get-dataset-items?token=YOUR_TOKEN`).
2. Set `dataset: "shortages"` (or `"both"`), `status: "Current"`, `onlyNew: true`, and optional `query` (e.g. `"semaglutide"`, `"insulin"`, `"lidocaine"`, `"Pfizer"`).
3. Route newly flagged shortages, shortage resolutions, or NDA/ANDA approvals directly to Slack, Microsoft Teams, email digests, or your procurement ERP.

---

## Official Global MCP Registry & Interactive Setup Hubs

Connect this Actor alongside all **22 Live APIs** in seconds:

- **Official Global MCP Registry (`v1.22.0`):** [`io.github.bergvictor/vimplement-mcp-toolkit`](https://registry.modelcontextprotocol.io/v0/servers?search=vimplement) — live listing in the official Model Context Protocol Registry.
- **Interactive MCP Config Generator:** [vimplement-tools.pages.dev/mcp-server/](https://vimplement-tools.pages.dev/mcp-server/) — 1-click copy configs for Claude Desktop, Claude Code, Cursor, VS Code, Windsurf, and n8n.
- **22 Free MIT n8n Workflows:** [vimplement-tools.pages.dev/n8n-templates/](https://vimplement-tools.pages.dev/n8n-templates/) — 1-click copy or download ready-to-import JSON templates for healthcare, compliance, finance, and monitoring (also on [GitHub](https://github.com/bergvictor/vimplement-mcp-toolkit)).
- **22 Free Live Browser Tools:** [vimplement-tools.pages.dev](https://vimplement-tools.pages.dev) — instant no-signup lookups & checkers right in your browser, including our [Free FDA Drug Shortages Live Checker](https://vimplement-tools.pages.dev/fda-drug-shortages/).
- **22 Live Zero-Proxy Apify APIs:** [apify.com/vimplement](https://apify.com/vimplement) — US Federal Register Rules (`$5/1k`), ClinicalTrials.gov (`$4/1k`), OpenFDA 510(k) Medical Devices & Recalls (`$4/1k`), SEC Form 8-K/13F/4/D, USASpending (`$5/1k`), SAM.gov (`$5/1k`), and more.
- **Done-For-You 48h Pipeline Setup (`$299` flat):** [Book a custom FDA shortage monitor or pharma supply-chain alert wired into Slack, ERP, or n8n](https://vimplement-tools.pages.dev/dfy-setup/) — live in 48 hours, fixed price, no retainers.
