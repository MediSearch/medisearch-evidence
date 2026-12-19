# medisearch-evidence

Clinical evidence retrieval SDK for AI agents, clinical decision support, ambient EHR scribes, and healthcare RAG pipelines.

Search **peer-reviewed medical literature (PubMed / PubMed Central)**, **clinical practice guidelines across 1,092 medical societies and health agencies in 162 countries**, and **regulatory drug labels (FDA DailyMed, EMA)** — send a `query` and optional `filters`, and receive ranked, deduplicated source publications with bibliographic metadata, canonical URLs, formatted citations, and relevant excerpts.

- **Articles only — zero generated answers:** Returns primary source publications, citations, and excerpts so you can ground your own LLM (Claude, GPT, Gemini, Llama) without hallucinated references.
- **Neutral, conflict-free ranking:** Multi-query clinical retrieval and authority reranking with zero pharmaceutical ad bias.
- **Zero-config start:** Works immediately after `pip install medisearch-evidence`. When `MEDISEARCH_API_KEY` is unset, the client automatically provisions a free **50-search trial key** (`~/.medisearch/evidence_trial.json`, `0600`) and prints a `claim_url` to `stderr` where verifying your work email with a one-time code upgrades **that same key in-place to 1,000 searches**.

---

## Installation

```bash
pip install medisearch-evidence
```

## Zero-Config Quickstart

```python
from medisearch_evidence import search

response = search(
    "First-line guideline treatment for heart failure with reduced ejection fraction",
    source_types=["guideline"],
    organizations=["ESC", "AHA", "ACC"],
)

for source in response.results:
    print(f"[{source.rank}] {source.title} ({source.year})")
    print(f"    Organization: {source.organization.code if source.organization else source.journal}")
    print(f"    Citation:     {source.citation}")
    print(f"    URL:          {source.url}")
    print(f"    Excerpt:      {source.excerpt}\n")
```

## Corpus Coverage

| Source Type (`source_types`) | What Is Indexed | Example Filters & Organizations |
| --- | --- | --- |
| `guideline` | Clinical practice guidelines & consensus statements from **1,092 organizations across 162 countries** | `AHA`, `ACC`, `ESC`, `ESMO`, `USPSTF`, `WHO`, `CDC`, `IDSA`, `ASCO`, `AWMF`, `DGK`, `KDIGO`, `GOLD`, `GINA`, `Cochrane`, `SIGN`, `HAS`, `JCS` |
| `research_article` | Peer-reviewed clinical literature from **PubMed** and **PubMed Central** | `study_types`: `systematic_review`, `randomized_trial`, `primary_research`, `case_report`, `other` |
| `drug_information` | Regulatory prescribing information, boxed warnings, dosing & contraindications | US **FDA** (DailyMed), **EMA**, UK **MHRA/EMC**, Health Canada (`drug_label_countries=["US"]`) |

Browse all 1,092 organization codes interactively at [evidence.medisearch.io/reference](https://evidence.medisearch.io/reference) or query programmatically:

```python
from medisearch_evidence import EvidenceClient

with EvidenceClient() as client:
    orgs = client.search_organizations("cardiology", country="DE")
    for org in orgs["organizations"]:
        print(org["code"], "—", org["name"])
```

## Filtering & Dosing / Drug Label Queries

```python
from medisearch_evidence import EvidenceClient

client = EvidenceClient()  # reads MEDISEARCH_API_KEY or auto-provisions a 50-call trial key

# Combine FDA drug labels + recent cardiology guidelines
resp = client.search(
    "Apixaban dose reduction criteria in nonvalvular atrial fibrillation",
    source_types=["drug_information", "guideline"],
    drug_label_countries=["US"],
    guideline_countries=["US", "UK"],
    guideline_include_reference_bodies=True,
    year_start=2019,
)

# Ready-to-inject text block for an LLM tool response:
print(resp.to_prompt_text())
```

## Async Client (`AsyncEvidenceClient`)

```python
import asyncio
from medisearch_evidence import AsyncEvidenceClient

async def main() -> None:
    async with AsyncEvidenceClient() as client:
        resp = await client.search(
            "Efficacy of semaglutide in HFpEF with obesity",
            study_types=["randomized_trial", "systematic_review"],
            year_start=2023,
        )
        print(resp.to_prompt_text())

asyncio.run(main())
```

## CLI Usage

```bash
# Formatted source excerpts & citations
medisearch-evidence "Colorectal cancer screening initiation age in average-risk adults" \
  --source-type guideline \
  --country US

# Raw JSON output for scripts and agents
medisearch-evidence "Metformin eGFR contraindication threshold" --org KDIGO --org FDA --json
```

## Authentication & Upgrading to 1,000 Free Searches

1. **Instant trial (no signup):** Omit `MEDISEARCH_API_KEY` (or run `curl -sX POST https://evidence.medisearch.io/v1/trial`) to receive a `msk_trial_...` key with **50 free searches** (valid 48h).
2. **In-place upgrade to 1,000 searches:** Open the `claim_url` printed to `stderr` (or returned in `TrialExhaustedError.claim_url` on call #51) and verify your work email with a 6-digit code. **Your existing key upgrades in place to 1,000 searches with no expiry** — no config or env var rotation needed.
3. **Production keys:** Set `export MEDISEARCH_API_KEY="msk_..."`. For production volume, SLAs, or BAA/enterprise inquiries, email [michal@medisearch.io](mailto:michal@medisearch.io).

## Using via Model Context Protocol (MCP)

For Claude Code, Cursor, Windsurf, Cline, or any MCP host:

```json
{
  "mcpServers": {
    "medisearch-evidence": {
      "command": "npx",
      "args": ["-y", "@medisearch/evidence-mcp"]
    }
  }
}
```

Or connect directly over stateless Streamable HTTP at `https://evidence.medisearch.io/mcp` ([full API & MCP docs](https://evidence.medisearch.io)).
