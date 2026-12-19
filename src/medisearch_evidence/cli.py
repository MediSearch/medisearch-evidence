"""Command-line interface for `medisearch-evidence`."""

import argparse
import json
import sys
from typing import Optional, Sequence

from medisearch_evidence import credentials
from medisearch_evidence.client import EvidenceClient
from medisearch_evidence.exceptions import MediSearchError


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="medisearch-evidence",
        description=(
            "Search PubMed/PMC literature, clinical practice guidelines (1,092 "
            "organizations across 162 countries), and regulatory drug labels."
        ),
    )
    parser.add_argument("query", help="Self-contained medical query or question.")
    parser.add_argument(
        "--source-type",
        dest="source_types",
        action="append",
        choices=["guideline", "research_article", "drug_information"],
        help="Filter by source kind (repeatable).",
    )
    parser.add_argument(
        "--study-type",
        dest="study_types",
        action="append",
        choices=[
            "systematic_review",
            "randomized_trial",
            "primary_research",
            "case_report",
            "other",
        ],
        help="Filter research articles by study design (repeatable).",
    )
    parser.add_argument(
        "--org",
        dest="organizations",
        action="append",
        help="Filter by organization code or name, e.g. AHA, ESC, WHO.",
    )
    parser.add_argument(
        "--country",
        dest="guideline_countries",
        action="append",
        help="Guideline country ISO code, e.g. US, UK, DE, JP.",
    )
    parser.add_argument(
        "--drug-country",
        dest="drug_label_countries",
        action="append",
        help="Drug label approval country ISO code, e.g. US, UK.",
    )
    parser.add_argument("--year-start", type=int, help="Minimum publication year.")
    parser.add_argument("--year-end", type=int, help="Maximum publication year.")
    parser.add_argument(
        "--json", action="store_true", help="Emit full structured JSON output."
    )
    parser.add_argument(
        "--api-key", default=None, help="Explicit API key (defaults to env or trial)."
    )
    parser.add_argument(
        "--base-url", default=None, help="Override Evidence API base URL."
    )

    args = parser.parse_args(argv)
    try:
        with EvidenceClient(api_key=args.api_key, base_url=args.base_url) as client:
            response = client.search(
                args.query,
                source_types=args.source_types,
                study_types=args.study_types,
                organizations=args.organizations,
                guideline_countries=args.guideline_countries,
                drug_label_countries=args.drug_label_countries,
                year_start=args.year_start,
                year_end=args.year_end,
            )
    except (MediSearchError, ValueError) as exc:
        sys.stderr.write(
            f"error: {credentials.sanitize_for_terminal(str(exc), 600)}\n"
        )
        return 1

    if args.json:
        print(json.dumps(response.to_dict(), indent=2, ensure_ascii=False))
    else:
        print(response.to_prompt_text())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
