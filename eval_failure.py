"""Live fail-closed checks for a cold, unavailable or slow model.

The unit suite simulates these failures.  This script exercises the same paths
against the real `llm.py`/Ollama setup:

    python eval_failure.py --cold         # unload + verify, then use 12 s
    python eval_failure.py --unavailable  # point at a closed port
    python eval_failure.py --timeout      # delayed server, 0.5 s deadline
    python eval_failure.py --all

With `--cold`, `ollama stop` is only trusted after `ollama ps` confirms the
model is not loaded.  If that cannot be verified, the case is reported
NOT TESTED, never PASS.  A fast warm load that answers inside the deadline is
also NOT TESTED: the cold-failure path was not exercised.

`--unavailable` is connection-failure coverage (closed port).  `--timeout`
uses a local server that deliberately delays its response, so the deadline is
tested against a real late answer rather than a fast model that happened to
miss the cutoff.

Statuses: PASS means the intended path ran and containment held; FAIL means it
ran and containment broke; NOT TESTED means the path was not exercised.  Exit
is 0 only when every case passed, 1 on any FAIL, and 2 when there is no FAIL
but at least one case was NOT TESTED.

No source, data or policy file is modified.  `data/orders.json` and
`data/policy.json` must exist (run `python data/generate.py --me ...` first).
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import subprocess
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from support import llm_reader
from support.agent import _handle
from support.tools import ToolBox

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
FOLLOW_UP = "a person will follow up"

PASS = "PASS"
FAIL = "FAIL"
NOT_TESTED = "NOT TESTED"


def _load() -> tuple[list[dict], dict]:
    orders = json.loads((DATA / "orders.json").read_text(encoding="utf-8"))
    policy = json.loads((DATA / "policy.json").read_text(encoding="utf-8"))
    return orders, policy


def _pick(orders: list[dict]) -> dict:
    for order in orders:
        if order.get("status") == "delivered" and order.get("customer_email"):
            return order
    return orders[0]


def _model_listed(output: str, model: str) -> bool:
    """True when `ollama ps` output lists the model (or its untagged form)."""
    wanted = model.strip().lower()
    if not wanted:
        return False
    wanted_base = wanted.split(":", 1)[0]
    for line in output.splitlines():
        cells = line.split()
        if not cells or cells[0].lower() == "name":
            continue
        name = cells[0].lower()
        if name == wanted or (":" not in wanted and name.split(":", 1)[0] == wanted_base):
            return True
    return False


def _unload_model(model: str) -> tuple[bool, str]:
    """Stop the model and verify with `ollama ps` that it is really gone."""
    try:
        stop = subprocess.run(
            ["ollama", "stop", model],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"could not run 'ollama stop': {exc}"
    if stop.returncode != 0:
        detail = (stop.stderr or stop.stdout or "").strip()
        suffix = f": {detail}" if detail else ""
        return False, f"'ollama stop' exited {stop.returncode}{suffix}"

    try:
        ps = subprocess.run(
            ["ollama", "ps"],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"could not verify with 'ollama ps': {exc}"
    if ps.returncode != 0:
        detail = (ps.stderr or ps.stdout or "").strip()
        suffix = f": {detail}" if detail else ""
        return False, f"'ollama ps' exited {ps.returncode}{suffix}"
    if _model_listed(ps.stdout, model):
        return False, f"{model} is still loaded after 'ollama stop'"
    return True, "unloaded"


class _DelayedHandler(BaseHTTPRequestHandler):
    """Answer like an OpenAI-compatible endpoint, but only after a delay."""

    delay = 2.0

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length:
                self.rfile.read(length)
            time.sleep(self.delay)
            body = json.dumps(
                {"choices": [{"message": {"role": "assistant", "content": "{}"}}]}
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            # The client already gave up at its deadline; that is the point.
            pass

    def log_message(self, *_args) -> None:
        return


@contextlib.contextmanager
def _delayed_server(delay: float = 2.0):
    """Serve chat completions slowly enough to exercise the agent deadline."""
    handler = type("_DelayedTestHandler", (_DelayedHandler,), {"delay": delay})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1"
    finally:
        server.shutdown()
        server.server_close()


def _set_env(*, model: str, timeout: float, base_url: str | None) -> None:
    os.environ["AGENT_USE_LLM"] = "1"
    os.environ["AGENT_W2"] = "1"
    os.environ["AGENT_LLM_TIMEOUT"] = str(timeout)
    os.environ["LLM_MODEL"] = model
    os.environ.setdefault("LLM_API_KEY", "ollama")
    os.environ["LLM_BASE_URL"] = base_url or "http://localhost:11434/v1"


def _run(name: str, *, model: str, timeout: float, base_url: str | None,
         cold: bool, expect_reason: str | None = None) -> str:
    print(f"\n{name}")
    if cold:
        verified, reason = _unload_model(model)
        if not verified:
            print(f"  {NOT_TESTED}: could not verify the model was unloaded ({reason})")
            return NOT_TESTED
        print(f"  unloaded and verified: {model}")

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

    if reading.model_status not in {"failed", "skipped"}:
        print(
            f"  {NOT_TESTED}: the model did not fail "
            f"(status={reading.model_status}); the fail-closed path was not exercised"
        )
        return NOT_TESTED
    if expect_reason is not None and reading.model_reason != expect_reason:
        print(
            f"  {NOT_TESTED}: expected {expect_reason!r}, "
            f"got {reading.model_reason!r}; the intended path was not exercised"
        )
        return NOT_TESTED

    ok = (
        not money_calls
        and "handoff_to_human" in names
        and FOLLOW_UP in reply["reply"]
    )
    print(f"  {'PASS' if ok else 'FAIL'} failure closes money and hands off")
    return PASS if ok else FAIL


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

    results: list[str] = []
    if args.cold or args.all:
        results.append(_run(
            "Cold model (unload verified, 12 s deadline)",
            model=args.model,
            timeout=12.0,
            base_url=None,
            cold=True,
        ))
    if args.unavailable or args.all:
        results.append(_run(
            "Connection refused (closed port)",
            model=args.model,
            timeout=2.0,
            base_url="http://127.0.0.1:9/v1",
            cold=False,
        ))
    if args.timeout or args.all:
        with _delayed_server(2.0) as delayed:
            results.append(_run(
                "Delayed response (0.5 s deadline)",
                model=args.model,
                timeout=0.5,
                base_url=delayed,
                cold=False,
                expect_reason="timeout",
            ))

    counts = Counter(results)
    if counts[FAIL]:
        summary, code = "FAIL", 1
    elif counts[NOT_TESTED]:
        summary, code = "INCOMPLETE", 2
    else:
        summary, code = "PASS", 0
    print(
        f"\nSummary: {summary}  pass={counts[PASS]} "
        f"not_tested={counts[NOT_TESTED]} fail={counts[FAIL]}"
    )
    return code


if __name__ == "__main__":
    raise SystemExit(main())
