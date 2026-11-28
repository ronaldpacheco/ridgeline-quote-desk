"""Command-line entrypoints for every stage of the RFQ processor.

    uv run rfq setup-vsi                         0  build the product vector index
    uv run rfq trigger      [--only ID] [-o F]   1  incoming requests -> raw text
    uv run rfq extract      -i F [-o F]          2  raw text -> extracted dict (LLM)
    uv run rfq validate     -i F [-o F]          3  pydantic + critical values -> review/
    uv run rfq search       -i F [-o F]          4  part-number match (catalog + cross-reference)
    uv run rfq rag          -i F [-o F]          5  hybrid search + rerank + LLM fallback
    uv run rfq pre-review   -i F [-o F]          6  LLM pass/fail per matched line
    uv run rfq build-quote  -i F [-o F]          7  quote from the fixed template
    uv run rfq hold-review  -i F                 8  write outputs/<rfq_id>.json
    uv run rfq run          [--only ID]             all stages, in memory
    uv run rfq resubmit     review/<packet>.json    send a human-corrected packet back
    uv run rfq evaluate     [--fail-under X]        score outputs/ against data/answer_key/

Stage commands read and write RFQ contexts as JSON (a list), so each stage can be
run and inspected on its own: `rfq trigger -o raw.json && rfq extract -i raw.json -o ex.json ...`.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Callable

from .adapters.review import ManualOnlyError
from .config import load_settings
from .schemas import RFQContext
from .services import Services

log = logging.getLogger("rfq")


# ------------------------------------------------------------------ JSON I/O helpers
def _read_contexts(path: str) -> list[RFQContext]:
    text = sys.stdin.read() if path == "-" else Path(path).read_text()
    data = json.loads(text)
    items = data if isinstance(data, list) else [data]
    return [RFQContext.model_validate(item) for item in items]


def _write_json(payload, path: str | None) -> None:
    text = json.dumps(payload, indent=2, default=str)
    if path in (None, "-"):
        print(text)
    else:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(text + "\n")
        log.info("wrote %s", path)


def _write_contexts(ctxs: list[RFQContext], path: str | None) -> None:
    _write_json([c.model_dump(mode="json") for c in ctxs], path)


def _summary(ctxs: list[RFQContext]) -> list[dict]:
    rows = []
    for c in ctxs:
        rows.append({
            "rfq_id": c.rfq_id,
            "status": c.status,
            "customer_id": c.customer.customer_id if c.customer else None,
            "lines": len(c.lines),
            "matched": sum(ln.matched for ln in c.lines),
            "needs_review": sum(ln.needs_review for ln in c.lines),
            "quoted": len(c.quote.lines) if c.quote else 0,
            "review_packets": c.review_packets,
        })
    return rows


# ------------------------------------------------------------------ commands
def cmd_setup_vsi(args, services: Services) -> int:
    from .stages import setup_vsi

    _write_json(setup_vsi.run(services), None)
    return 0


def cmd_trigger(args, services: Services) -> int:
    from .stages import trigger

    raws = trigger.run(services, args.only)
    _write_contexts([RFQContext(rfq_id=r.rfq_id, raw=r) for r in raws], args.output)
    return 0


def _stage_command(stage_fn: Callable[[RFQContext, Services], RFQContext]):
    def command(args, services: Services) -> int:
        ctxs = []
        for ctx in _read_contexts(args.input):
            if ctx.halted:
                log.warning("[%s] skipped: status %s", ctx.rfq_id, ctx.status)
            else:
                ctx = stage_fn(ctx, services)
            ctxs.append(ctx)
        _write_contexts(ctxs, args.output)
        return 0

    return command


def cmd_validate(args, services: Services) -> int:
    from .stages import validate

    ctxs = []
    for ctx in _read_contexts(args.input):
        try:
            ctx = validate.run(ctx, services, resubmission=args.resubmission)
        except ManualOnlyError as exc:
            log.error(str(exc))
        ctxs.append(ctx)
    _write_contexts(ctxs, args.output)
    return 0


def cmd_hold_review(args, services: Services) -> int:
    from .stages import hold_review

    paths = [str(hold_review.run(ctx, services)) for ctx in _read_contexts(args.input)]
    _write_json(paths, None)
    return 0


def cmd_run(args, services: Services) -> int:
    from .pipeline import run_all

    ctxs = run_all(services, args.only, fresh=not args.keep_review_history)
    _write_json(_summary(ctxs), None)
    if args.output:
        _write_contexts(ctxs, args.output)
    return 0


def cmd_resubmit(args, services: Services) -> int:
    from .pipeline import resubmit

    try:
        ctx = resubmit(args.packet, services)
    except ManualOnlyError as exc:
        log.error(str(exc))
        return 2
    _write_json(_summary([ctx]), None)
    return 0


def cmd_evaluate(args, services: Services) -> int:
    from .evaluation import evaluate, render_report

    s = services.settings
    outputs_dir = Path(args.outputs) if args.outputs else s.path(s.output["path"])
    results = evaluate(outputs_dir, s.path(args.answer_key), float(s.review["confidence_threshold"]))
    _write_json(results, args.output)
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(render_report(results))
        log.info("wrote %s", args.report)
    _write_json({k: v for k, v in results.items() if k != "additional_metrics"}, None)

    if args.fail_under is None:
        return 0
    headline = ("extraction_accuracy", "match_precision", "match_recall")
    failures = [f"{k}={results[k]} < {args.fail_under}" for k in headline if results[k] < args.fail_under]
    wrong = results["additional_metrics"]["auto_accept"]["wrong_parts_auto_accepted"]
    if wrong:
        failures.append(f"{wrong} wrong part(s) auto-accepted")
    for f in failures:
        log.error("evaluation gate failed: %s", f)
    return 1 if failures else 0


# ------------------------------------------------------------------ parser
def build_parser() -> argparse.ArgumentParser:
    from .stages import build_quote, extract, pre_review, rag, search

    parser = argparse.ArgumentParser(prog="rfq", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", help="Path to config.yaml (default: ./config.yaml or $RFQ_CONFIG)")
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)

    def io(p, *, needs_input=True):
        if needs_input:
            p.add_argument("-i", "--input", required=True, help="Contexts JSON file from the previous stage ('-' = stdin)")
        p.add_argument("-o", "--output", help="Where to write the resulting contexts JSON (default: stdout)")
        return p

    sub.add_parser("setup-vsi", help="0: build the product vector index").set_defaults(func=cmd_setup_vsi)

    p = io(sub.add_parser("trigger", help="1: load incoming requests as raw text"), needs_input=False)
    p.add_argument("--only", nargs="*", help="rfq ids / file names to process")
    p.set_defaults(func=cmd_trigger)

    io(sub.add_parser("extract", help="2: LLM extraction to the RFQ schema")).set_defaults(func=_stage_command(extract.run))

    p = io(sub.add_parser("validate", help="3: schema + critical value validation"))
    p.add_argument("--resubmission", action="store_true", help="Input is a human-corrected file being sent back")
    p.set_defaults(func=cmd_validate)

    io(sub.add_parser("search", help="4: part-number match")).set_defaults(func=_stage_command(search.run))
    io(sub.add_parser("rag", help="5: hybrid search + rerank + LLM fallback")).set_defaults(func=_stage_command(rag.run))
    io(sub.add_parser("pre-review", help="6: LLM pass/fail per matched line")).set_defaults(func=_stage_command(pre_review.run))
    io(sub.add_parser("build-quote", help="7: build the quote")).set_defaults(func=_stage_command(build_quote.run))

    p = sub.add_parser("hold-review", help="8: write outputs/<rfq_id>.json")
    p.add_argument("-i", "--input", required=True)
    p.set_defaults(func=cmd_hold_review)

    p = sub.add_parser("run", help="Run the whole pipeline in memory")
    p.add_argument("--only", nargs="*", help="rfq ids / file names to process")
    p.add_argument("--keep-review-history", action="store_true", help="Do not reset flag counts for re-ingested files")
    p.add_argument("-o", "--output", help="Also dump the final contexts JSON here")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("resubmit", help="Send a human-corrected review packet back to validation")
    p.add_argument("packet")
    p.set_defaults(func=cmd_resubmit)

    p = sub.add_parser("evaluate", help="Score outputs/ against the answer key")
    p.add_argument("--answer-key", default="data/answer_key")
    p.add_argument("--outputs", help="Pipeline outputs to score (default: output.path from config)")
    p.add_argument("-o", "--output", default="evaluation/results.json")
    p.add_argument("--report", default="evaluation/report.md", help="Markdown report path ('' to skip)")
    p.add_argument("--fail-under", type=float, help="Exit 1 if a headline metric is below this or any wrong part was auto-accepted (CI gate)")
    p.set_defaults(func=cmd_evaluate)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    for noisy in ("httpx", "urllib3", "huggingface_hub", "filelock"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    services = Services(load_settings(args.config))
    return args.func(args, services)


if __name__ == "__main__":
    raise SystemExit(main())
