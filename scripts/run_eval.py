"""Run the full evaluation suite and write the report.

    python scripts/run_eval.py            # deterministic checks (mock or configured provider)
    python scripts/run_eval.py --judge    # also run the qualitative LLM judge (needs a live provider)

Outputs:
    eval/results/latest.json   machine-readable results for every case
    docs/EVAL_REPORT.md        readable report
Exit code is 0 when all cases pass, 1 otherwise.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.evaluation import REPORT_PATH, RESULTS_DIR, run_evaluation, save_report  # noqa: E402
from app.service import RaapidService  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--judge", action="store_true", help="run qualitative LLM judging (live provider only)")
    args = parser.parse_args()

    service = RaapidService()
    report = run_evaluation(service, judge=args.judge)
    save_report(report)

    agg = report["deterministic"]
    print(f"Mode: {agg['mode']}")
    print(f"Cases passed: {agg['passed_cases']}/{agg['total_cases']}")
    for case in report["cases"]:
        status = "PASS" if case["passed"] else "FAIL"
        failed = f"  failed: {', '.join(case['failed_checks'])}" if case["failed_checks"] else ""
        print(f"  {case['id']} {status} [{case['actual_status']}] {case['category']}{failed}")
    print(f"Report: {REPORT_PATH}")
    print(f"JSON:   {RESULTS_DIR / 'latest.json'}")
    return 0 if agg["passed_cases"] == agg["total_cases"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
