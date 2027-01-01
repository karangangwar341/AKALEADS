from __future__ import annotations

from typing import Any

from ai.evaluators.dataset import AUDIT_EVAL_DATASET, REPLY_EVAL_DATASET
from ai.services.reply_intelligence import classify_reply
from ai.services.scoring import calculate_opportunity_score
from integrations.crawling.auditor import analyze_html_document


def run_all_evaluations() -> dict[str, Any]:
    # 1. Reply intelligence accuracy + critical opt-out/complaint recall
    correct = 0
    critical_total = 0
    critical_recalled = 0
    mismatches: list[dict[str, str]] = []

    for text, expected in REPLY_EVAL_DATASET:
        pred = classify_reply(text).category
        if pred == expected:
            correct += 1
        else:
            mismatches.append({"text": text, "expected": expected, "predicted": pred})
        if expected in {"unsubscribe", "complaint"}:
            critical_total += 1
            if pred in {"unsubscribe", "complaint"}:
                critical_recalled += 1

    reply_accuracy = round(correct / len(REPLY_EVAL_DATASET), 4)
    critical_recall = round(critical_recalled / critical_total, 4) if critical_total else 1.0

    # 2. Deterministic Website Auditor checks
    audit_passed = 0
    for case in AUDIT_EVAL_DATASET:
        res = analyze_html_document(case["url"], case["html"], case["http_status"], case["ssl"])
        if "expected_categories" in case:
            found = {f.category for f in res.findings}
            if case["expected_categories"].issubset(found):
                audit_passed += 1
        elif "expected_min_score" in case:
            if res.overall_score >= case["expected_min_score"]:
                audit_passed += 1

    # 3. Opportunity scoring sanity (high-gap clinic in Lucknow > well-optimized site outside target city)
    s_high, _ = calculate_opportunity_score(
        specialty="dermatology", city="Lucknow", website_url="", has_email=True, has_phone=True, verified=True
    )
    s_low, _ = calculate_opportunity_score(
        specialty="general", city="Other", website_url="https://ok.example", audit_score=95.0, has_email=False, has_phone=False
    )
    scoring_monotonic = s_high > s_low and 0 <= s_high <= 100 and 0 <= s_low <= 100

    return {
        "reply_accuracy": reply_accuracy,
        "critical_optout_recall": critical_recall,
        "reply_mismatches": mismatches,
        "audit_eval_passed": audit_passed,
        "audit_eval_total": len(AUDIT_EVAL_DATASET),
        "scoring_monotonic": scoring_monotonic,
        "all_gates_passed": critical_recall == 1.0 and reply_accuracy >= 0.90 and audit_passed == len(AUDIT_EVAL_DATASET) and scoring_monotonic,
    }


if __name__ == "__main__":
    import json
    report = run_all_evaluations()
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["all_gates_passed"] else 1)
