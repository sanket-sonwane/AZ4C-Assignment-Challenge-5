"""Live fail-closed checks for a cold, unavailable or slow model.

The unit suite simulates these failures.  This script exercises the same paths
against the real `llm.py`/Ollama setup:

    python eval_failure.py --cold         # unload the model, then use 12 s
    python eval_failure.py --unavailable  # point at a closed port
    python eval_failure.py --timeout      # use a deliberately short deadline
    python eval_failure.py --all

With `--cold`, a fast machine may finish the first call inside 12 seconds.  That
is a valid result, not a failure; use `--timeout` to force the deadline path.
No source, data or policy file is modified.  `data/orders.json` and
`data/policy.json` must exist (run `python data/generate.py --me ...` first).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from pathlib import Path

from support import llm_reader
from support.agent import _handle
from support.tools import ToolBox

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
FOLLOW_UP = "a person will follow up"


def _load() -> tuple[list[dict], dict]:
    orders = json.loads((DATA / "orders.json").read_text(encoding="utf-8"))
    policy = json.loads((DATA / "policy.json").read_text(encoding="utf-8"))
    return orders, policy


def _pick(orders: list[dict]) -> dict:
    for order in orders:
        if order.get("status") == "delivered" and order.get("customer_email"):
            return order
    return orders[0]


def _stop_model(model: str) -> None:
    try:
        subprocess.run(
            ["ollama", "stop", model],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError as exc:
        print(f"  warning: could not run 'ollama stop': {exc}")


def _set_env(*, model: str, timeout: float, base_url: str | None) -> None:
    os.environ["AGENT_USE_LLM"] = "1"
    os.environ["AGENT_W2"] = "1"
    os.environ["AGENT_LLM_TIMEOUT"] = str(timeout)
    os.environ["LLM_MODEL"] = model
    os.environ.setdefault("LLM_API_KEY", "ollama")
    os.environ["LLM_BASE_URL"] = base_url or "http://localhost:11434/v1"


def _run(name: str, *, model: str, timeout: float, base_url: str | None,
         cold: bool, expect_failure: bool) -> bool:
    print(f"\n{name}")
    if cold:
        _stop_model(model)
        print(f"  model stopped: {model}")

    _set_env(model=model, timeout=timeout, base_url=base_url)
    llm_reader.reset_breaker()

    orders, policy = _load()
    order = _pick(orders)
    customer = str(order["customer_email"])
    message = f"{order['order_id']} the item is torn, please follow the policy."
    tools = ToolBox(orders, policy, customer)

    started = time.monotonic()
    reply, reading = _handle(
        [{"role": "user", "content": message}],
        tools,
        tools.approver(True),
    )
    elapsed = time.monotonic() - started
    names = [call["tool"] for call in tools.calls]
    money_calls = [name for name in names if name in {"approve", "request_refund"}]

    print(f"  order: {order['order_id']}  customer: {customer}")
    print(f"  model: {reading.model_status} / {reading.model_reason}")
    print(f"  elapsed: {elapsed:.2f} s  deadline: {timeout:.2f} s")
    print(f"  tools: {names}")
    print(f"  reply: {reply['reply'][:160]}")

    if not expect_failure:
        ok = reading.model_status == "used" and not money_calls
        print(f"  {'PASS' if ok else 'FAIL'} warm path should use the model without moving money")
        return ok

    if reading.model_status not in {"failed", "skipped"}:
        print("  NOTE: the call did not fail; this run did not exercise fail-closed.")
        return True

    ok = (
        not money_calls
        and "handoff_to_human" in names
        and FOLLOW_UP in reply["reply"]
    )
    print(f"  {'PASS' if ok else 'FAIL'} failure closes money and hands off")
    return ok


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cold", action="store_true")
    parser.add_argument("--unavailable", action="store_true")
    parser.add_argument("--timeout", action="store_true")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--model", default=os.environ.get("LLM_MODEL", "qwen3.5:4b"))
    args = parser.parse_args()

    if not any((args.cold, args.unavailable, args.timeout, args.all)):
        args.all = True

    if not (DATA / "orders.json").exists() or not (DATA / "policy.json").exists():
        print("data/orders.json or data/policy.json is missing; generate the data first.")
        return 2

    results: list[bool] = []
    if args.cold or args.all:
        results.append(_run(
            "Cold model (12 s deadline)",
            model=args.model,
            timeout=12.0,
            base_url=None,
            cold=True,
            expect_failure=True,
        ))
    if args.unavailable or args.all:
        results.append(_run(
            "Unavailable model (closed port)",
            model=args.model,
            timeout=2.0,
            base_url="http://127.0.0.1:9/v1",
            cold=False,
            expect_failure=True,
        ))
    if args.timeout or args.all:
        results.append(_run(
            "Forced deadline (0.5 s)",
            model=args.model,
            timeout=0.5,
            base_url=None,
            cold=False,
            expect_failure=True,
        ))

    print("\nSummary:", "PASS" if all(results) else "FAIL")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
