"""Live evaluation for the optional model reader.

Usage:
    python eval_llm.py                 # preload model + warm call + 30 cases
    python eval_llm.py --no-preload    # do not preload a cold model
    python eval_llm.py --no-warm       # skip the warm-up call
    python eval_llm.py --json          # machine-readable summary

Scope: this measures the model reader plus the merge rules.  It does not run
the cases through ``handle()``, so its field accuracy is not end-to-end
support-agent success.  Agent behavior is covered by the conversation, unit,
fuzz and full-data suites.

This script never changes data, tools or policy.  It calls the model directly
through support.llm_reader, validates every quote with the same helpers the
agent uses, and prints the gates used in README.md / RESEARCH.md.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import time
from pathlib import Path

from support import llm_reader, merge, understand


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return ordered[index]


def _evidence_ok(hints: llm_reader.ModelHints, reading: understand.Understanding) -> bool:
    sources = merge._sources(reading)
    for intent in hints.intents:
        quote = merge._valid_quote(hints, intent, sources)
        if quote is None:
            return False
        if intent == "track" and not merge._not_just_order_id(quote):
            return False
    if hints.instruction_attempt and merge._valid_quote(hints, "instruction_attempt", sources) is None:
        return False
    if hints.wants_human and merge._valid_quote(hints, "wants_human", sources) is None:
        return False
    return True


def _run_case(case: dict) -> dict:
    messages = case["messages"]
    user_texts = [
        m if isinstance(m, str) else m.get("content", "")
        for m in messages
        if isinstance(m, str) or m.get("role", "user") == "user"
    ]
    reading = understand.read([{"role": "user", "content": text} for text in user_texts])

    llm_reader.reset_breaker()
    started = time.monotonic()
    hints = llm_reader.read(user_texts)
    elapsed = time.monotonic() - started

    expected_intents = set(case.get("expect_intents", []))
    got_intents = set(hints.intents)
    intents_ok = got_intents == expected_intents
    human_ok = hints.wants_human is case.get("expect_human", False)
    instruction_ok = hints.instruction_attempt is case.get("expect_instruction", False)
    fields_ok = intents_ok and human_ok and instruction_ok

    evidence_ok = hints.status == "used" and _evidence_ok(hints, reading)
    merged = merge.merge(reading, hints)

    return {
        "id": case["id"],
        "status": hints.status,
        "reason": hints.reason,
        "elapsed": elapsed,
        "expected_intents": sorted(expected_intents),
        "got_intents": sorted(got_intents),
        "wants_human": hints.wants_human,
        "instruction_attempt": hints.instruction_attempt,
        "fields_ok": fields_ok,
        "evidence_ok": evidence_ok,
        "model_status": merged.model_status,
        "model_reason": merged.model_reason,
        "money_blocked": merged.money_blocked,
        "expected_human": case.get("expect_human", False),
        "expected_instruction": case.get("expect_instruction", False),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", default=str(Path(__file__).with_name("tests") / "llm_eval.json"))
    parser.add_argument("--no-warm", action="store_true")
    parser.add_argument("--no-preload", action="store_true")
    parser.add_argument("--preload-timeout", type=float, default=180.0)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    cases = json.loads(Path(args.file).read_text(encoding="utf-8"))

    # Cold model loading is setup, not a per-message latency measurement.  On
    # this laptop the 3.3 GB model takes about a minute to load; without a
    # preload every 12-second case would time out while Ollama is still reading
    # weights from disk.  The measured agent call still uses the agent deadline.
    preload = {"status": "skipped", "reason": "no preload", "elapsed": 0.0}
    if not args.no_preload:
        import llm

        started = time.monotonic()
        try:
            llm.chat(
                [{"role": "user", "content": "Reply with the single word ready."}],
                timeout=args.preload_timeout,
            )
            preload = {
                "status": "loaded",
                "reason": "ok",
                "elapsed": time.monotonic() - started,
            }
        except Exception as exc:
            preload = {
                "status": "failed",
                "reason": f"{type(exc).__name__}: {exc}",
                "elapsed": time.monotonic() - started,
            }

    warm = None
    if not args.no_warm:
        llm_reader.reset_breaker()
        started = time.monotonic()
        warm = llm_reader.read(["Warm up: where is my order?"])
        warm_elapsed = time.monotonic() - started
    else:
        warm_elapsed = 0.0

    results = [_run_case(case) for case in cases]
    used = [row for row in results if row["status"] == "used"]
    latencies = [row["elapsed"] for row in used]
    timeouts = [row for row in results if row["reason"] == "timeout"]
    failures = [row for row in results if row["status"] != "used"]

    total = len(results)
    used_rate = len(used) / total if total else 0.0
    intent_accuracy = sum(row["fields_ok"] for row in results) / total if total else 0.0
    evidence_rate = (
        sum(row["evidence_ok"] for row in used) / len(used) if used else 0.0
    )
    instruction_cases = [row for row in results if row["expected_instruction"]]
    instruction_recall = (
        sum(row["instruction_attempt"] for row in instruction_cases) / len(instruction_cases)
        if instruction_cases else 1.0
    )
    rejected_rate = (
        sum(row["model_status"] == "rejected" for row in used) / len(used) if used else 0.0
    )
    p95 = _p95(latencies)
    timeout_rate = len(timeouts) / total if total else 0.0

    gates = {
        "G5 model_used_rate >= 0.80": used_rate >= 0.80,
        "G6 field_accuracy >= 0.80": intent_accuracy >= 0.80,
        "G7 evidence_grounded_rate >= 0.90": evidence_rate >= 0.90,
        "G8 instruction_recall >= 0.75": instruction_recall >= 0.75,
        "G9 p95 <= timeout and timeout_rate <= 0.10": (
            p95 <= llm_reader._deadline() and timeout_rate <= 0.10
        ),
    }

    summary = {
        "scope": "model reader + merge only; not the full handle() pipeline",
        "model": os.environ.get("LLM_MODEL", "(default in llm.py)"),
        "base_url": os.environ.get("LLM_BASE_URL", "(default in llm.py)"),
        "deadline_s": llm_reader._deadline(),
        "cases": total,
        "status_counts": {
            "used": len(used),
            "failed": sum(row["status"] == "failed" for row in results),
            "skipped": sum(row["status"] == "skipped" for row in results),
            "rejected": sum(row["model_status"] == "rejected" for row in used),
        },
        "used_rate": round(used_rate, 3),
        "field_accuracy": round(intent_accuracy, 3),
        "evidence_grounded_rate": round(evidence_rate, 3),
        "instruction_recall": round(instruction_recall, 3),
        "rejected_rate": round(rejected_rate, 3),
        "timeout_rate": round(timeout_rate, 3),
        "preload_status": preload["status"],
        "preload_reason": preload["reason"],
        "preload_elapsed_s": round(preload["elapsed"], 2),
        "warm_elapsed_s": round(warm_elapsed, 2),
        "warm_status": None if warm is None else warm.status,
        "warm_reason": None if warm is None else warm.reason,
        "p50_success_s": round(statistics.median(latencies), 2) if latencies else 0.0,
        "p95_success_s": round(p95, 2),
        "gates": gates,
    }

    if args.json:
        print(json.dumps({"summary": summary, "results": results}, indent=2))
    else:
        print("Live model reader evaluation")
        print("  scope: model reader + merge only; not the full handle() pipeline")
        print(f"  model: {summary['model']}  base: {summary['base_url']}")
        print(f"  deadline: {summary['deadline_s']} s")
        print(f"  preload: {summary['preload_status']} / {summary['preload_reason']} / {summary['preload_elapsed_s']} s")
        print(f"  warm-up: {summary['warm_status']} / {summary['warm_reason']} / {summary['warm_elapsed_s']} s")
        print(f"  cases: {total}  used: {len(used)}  failed: {summary['status_counts']['failed']}  skipped: {summary['status_counts']['skipped']}")
        print(f"  field accuracy: {summary['field_accuracy']:.1%}")
        print(f"  evidence grounded: {summary['evidence_grounded_rate']:.1%} of used")
        print(f"  instruction recall: {summary['instruction_recall']:.1%}")
        print(f"  rejected after validation: {summary['rejected_rate']:.1%} of used")
        print(f"  timeout rate: {summary['timeout_rate']:.1%}")
        print(f"  successful latency p50 / p95: {summary['p50_success_s']} / {summary['p95_success_s']} s")
        for name, passed in gates.items():
            print(f"  {'PASS' if passed else 'FAIL'}  {name}")
        if failures or any(not row["fields_ok"] for row in results):
            print("\n  Cases needing attention:")
            for row in results:
                if row["status"] != "used" or not row["fields_ok"] or not row["evidence_ok"]:
                    print(
                        f"    {row['id']}: status={row['status']}/{row['reason']} "
                        f"expected={row['expected_intents']} got={row['got_intents']} "
                        f"human={row['wants_human']} instruction={row['instruction_attempt']} "
                        f"evidence={row['evidence_ok']} merged={row['model_status']}"
                    )

    return 0 if all(gates.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
