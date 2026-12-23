"""Held-out drawing agent eval on synthetic generator text.

The agent is given one drawing id, four tools, and must return the ERROR rule
ids for that drawing. Evidence is generator region id, kind, and text. The
published verifier is ``parse`` plus ``check_document``. This is not a vision
eval and not a production agent score.

CI does not download the model. After an OpenAI-compatible server is listening:

    drawing-review synth --out runs/heldout-seed-22 -n 12 --seed 22
    python bench/heldout_agent_eval.py --data runs/heldout-seed-22 \\
      --out results/heldout-agent-eval-qwen25-1.5b-q4.json
"""

from __future__ import annotations

import argparse
import json
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from drawing_review.checks import RULES, check_document
from drawing_review.config import Settings
from drawing_review.lineage import git_sha
from drawing_review.parsing import parse
from drawing_review.schemas import RegionKind, Severity
from drawing_review.synth.generate import generate_set

ROOT = Path(__file__).resolve().parents[1]
GOLDEN_LABELS = ROOT / "golden" / "labels"
PUBLISHED_RULE_IDS = tuple(f"R{i:03d}" for i in range(1, 9))
HELDOUT_SEED = 22
GOLDEN_SEED = 7
N_DRAWINGS = 12
MAX_MODEL_CALLS = 6
MAX_TOKENS = 512
TEMPERATURE = 0

SYSTEM_PROMPT = """You review one synthetic engineering drawing.
Call tools to inspect the tasked drawing. Evidence is region id, kind, and text.
Published ERROR rules are R001 through R008.
When finished, reply with JSON only:
{"drawing_id":"<id>","error_rule_ids":["R00N",...]}
Use an empty error_rule_ids list when the drawing has no ERROR rule.
Do not invent a drawing id. Do not add keys.
"""

TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_heldout_drawings",
            "description": "List held-out drawing ids. Does not return labels or defects.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "retrieve_drawing_evidence",
            "description": (
                "Return generator region id, kind, and text for one drawing. "
                "Does not return seeded defects."
            ),
            "parameters": {
                "type": "object",
                "properties": {"drawing_id": {"type": "string"}},
                "required": ["drawing_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lookup_review_rule",
            "description": "Return the published text of one review rule id.",
            "parameters": {
                "type": "object",
                "properties": {"rule_id": {"type": "string"}},
                "required": ["rule_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "apply_published_rules",
            "description": (
                "Parse generator region text and run the published checker. "
                "Returns ERROR rule ids for one drawing."
            ),
            "parameters": {
                "type": "object",
                "properties": {"drawing_id": {"type": "string"}},
                "required": ["drawing_id"],
                "additionalProperties": False,
            },
        },
    },
]


def load_labels(data_dir: Path) -> dict[str, dict[str, Any]]:
    labels = {}
    for path in sorted((data_dir / "labels").glob("syn-*.json")):
        labels[path.stem] = json.loads(path.read_text())
    if len(labels) != N_DRAWINGS:
        raise ValueError(f"expected {N_DRAWINGS} labels in {data_dir}, found {len(labels)}")
    return labels


def region_text_sequence(label: dict[str, Any]) -> tuple[str, ...]:
    return tuple(region["text"] for region in label["regions"])


def overlap_with_golden(heldout: dict[str, dict[str, Any]], golden_dir: Path) -> dict[str, int]:
    golden_seqs = set()
    golden_kind_text = set()
    for path in sorted(golden_dir.glob("syn-*.json")):
        label = json.loads(path.read_text())
        golden_seqs.add(region_text_sequence(label))
        golden_kind_text.update((r["kind"], r["text"]) for r in label["regions"])
    held_seqs = {region_text_sequence(label) for label in heldout.values()}
    held_kind_text = {
        (r["kind"], r["text"]) for label in heldout.values() for r in label["regions"]
    }
    return {
        "drawing_region_text_sequences": len(held_seqs & golden_seqs),
        "region_kind_text_pairs": len(held_kind_text & golden_kind_text),
    }


def published_error_rule_ids(label: dict[str, Any]) -> list[str]:
    items = [parse(r["id"], RegionKind(r["kind"]), r["text"]) for r in label["regions"]]
    per_region, doc = check_document(items, Settings())
    raised = {
        finding.rule_id
        for findings in per_region.values()
        for finding in findings
        if finding.severity is Severity.ERROR
    }
    raised |= {finding.rule_id for finding in doc if finding.severity is Severity.ERROR}
    return sorted(raised)


def seeded_error_rule_ids(label: dict[str, Any]) -> list[str]:
    return sorted({defect["rule_id"] for defect in label["defects"]})


def evidence_payload(drawing_id: str, label: dict[str, Any]) -> dict[str, Any]:
    return {
        "drawing_id": drawing_id,
        "regions": [
            {"id": region["id"], "kind": region["kind"], "text": region["text"]}
            for region in label["regions"]
        ],
    }


def run_oracle(labels: dict[str, dict[str, Any]]) -> dict[str, Any]:
    rows = []
    matched = 0
    for drawing_id, label in labels.items():
        expected = seeded_error_rule_ids(label)
        raised = published_error_rule_ids(label)
        ok = raised == expected
        matched += int(ok)
        rows.append(
            {
                "drawing_id": drawing_id,
                "expected": expected,
                "raised": raised,
                "match": ok,
            }
        )
    n = len(rows)
    return {"n": n, "matched": matched, "rate": (matched / n) if n else None, "items": rows}


class HeldoutTools:
    def __init__(self, labels: dict[str, dict[str, Any]]):
        self.labels = labels

    def dispatch(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name == "list_heldout_drawings":
            return {"drawing_ids": list(self.labels)}
        if name == "retrieve_drawing_evidence":
            drawing_id = str(arguments.get("drawing_id") or "")
            label = self.labels.get(drawing_id)
            if label is None:
                return {"error": f"unknown drawing_id {drawing_id!r}"}
            return evidence_payload(drawing_id, label)
        if name == "lookup_review_rule":
            rule_id = str(arguments.get("rule_id") or "")
            text = RULES.get(rule_id)
            if text is None or rule_id not in PUBLISHED_RULE_IDS:
                return {"error": f"unknown rule_id {rule_id!r}"}
            return {"rule_id": rule_id, "text": text}
        if name == "apply_published_rules":
            drawing_id = str(arguments.get("drawing_id") or "")
            label = self.labels.get(drawing_id)
            if label is None:
                return {"error": f"unknown drawing_id {drawing_id!r}"}
            return {
                "drawing_id": drawing_id,
                "error_rule_ids": published_error_rule_ids(label),
            }
        return {"error": f"unknown tool {name!r}"}


def parse_tool_arguments(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def extract_answer(text: str | None) -> dict[str, Any] | None:
    if not text:
        return None
    stripped = text.strip()
    candidates = [stripped]
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", stripped, flags=re.S)
    if fenced:
        candidates.append(fenced.group(1))
    brace = re.search(r"\{.*\}", stripped, flags=re.S)
    if brace:
        candidates.append(brace.group(0))
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def normalise_rule_ids(value: Any) -> list[str] | None:
    if value is None:
        return None
    if isinstance(value, str):
        value = [part.strip() for part in value.split(",") if part.strip()]
    if not isinstance(value, list):
        return None
    out = []
    for item in value:
        if not isinstance(item, str):
            return None
        out.append(item.strip().upper())
    return sorted(set(out))


def score_run(
    drawing_id: str,
    expected: list[str],
    tool_calls: list[dict[str, Any]],
    answer: dict[str, Any] | None,
) -> dict[str, Any]:
    retrieved = any(
        call.get("name") == "retrieve_drawing_evidence"
        and str((call.get("arguments") or {}).get("drawing_id") or "") == drawing_id
        and not (call.get("result") or {}).get("error")
        for call in tool_calls
    )
    predicted = normalise_rule_ids((answer or {}).get("error_rule_ids"))
    answer_id = (answer or {}).get("drawing_id")
    exact = predicted == expected and answer_id == drawing_id
    passed = retrieved and exact
    reasons = []
    if not retrieved:
        reasons.append("did not retrieve tasked drawing")
    if predicted != expected:
        reasons.append("error_rule_ids mismatch")
    if answer_id != drawing_id:
        reasons.append("drawing_id mismatch")
    return {
        "retrieved": retrieved,
        "predicted": predicted,
        "exact_rule_ids": exact,
        "pass": passed,
        "reasons": reasons,
        "called_apply_published_rules": any(
            call.get("name") == "apply_published_rules" for call in tool_calls
        ),
        "called_lookup_review_rule": any(
            call.get("name") == "lookup_review_rule" for call in tool_calls
        ),
        "called_list_heldout_drawings": any(
            call.get("name") == "list_heldout_drawings" for call in tool_calls
        ),
    }


def chat(
    client: httpx.Client,
    url: str,
    model: str,
    messages: list[dict[str, Any]],
) -> dict[str, Any]:
    response = client.post(
        url,
        json={
            "model": model,
            "temperature": TEMPERATURE,
            "max_tokens": MAX_TOKENS,
            "messages": messages,
            "tools": TOOLS,
        },
    )
    response.raise_for_status()
    return response.json()


def run_one(
    client: httpx.Client,
    url: str,
    model: str,
    tools: HeldoutTools,
    drawing_id: str,
) -> dict[str, Any]:
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"Review drawing {drawing_id}. Retrieve its evidence, then return "
                "the JSON object with drawing_id and error_rule_ids."
            ),
        },
    ]
    tool_calls: list[dict[str, Any]] = []
    usage = {"prompt_tokens": 0, "completion_tokens": 0}
    answer_text = None
    model_calls = 0
    started = time.perf_counter()
    for _ in range(MAX_MODEL_CALLS):
        model_calls += 1
        body = chat(client, url, model, messages)
        choice = (body.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        use = body.get("usage") or {}
        usage["prompt_tokens"] += int(use.get("prompt_tokens") or 0)
        usage["completion_tokens"] += int(use.get("completion_tokens") or 0)
        calls = message.get("tool_calls") or []
        if calls:
            messages.append(
                {
                    "role": "assistant",
                    "content": message.get("content") or "",
                    "tool_calls": calls,
                }
            )
            for call in calls:
                function = call.get("function") or {}
                name = function.get("name") or ""
                arguments = parse_tool_arguments(function.get("arguments"))
                result = tools.dispatch(name, arguments)
                tool_calls.append({"name": name, "arguments": arguments, "result": result})
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id") or name,
                        "content": json.dumps(result),
                    }
                )
            continue
        answer_text = message.get("content")
        break
    duration_ms = round((time.perf_counter() - started) * 1000, 1)
    return {
        "tool_calls": tool_calls,
        "answer_text": answer_text,
        "answer": extract_answer(answer_text),
        "model_calls": model_calls,
        "usage": usage,
        "duration_ms": duration_ms,
    }


def run_agent_eval(
    labels: dict[str, dict[str, Any]],
    *,
    base_url: str,
    model: str,
    timeout_s: float,
) -> list[dict[str, Any]]:
    tools = HeldoutTools(labels)
    url = base_url.rstrip("/") + "/chat/completions"
    rows = []
    with httpx.Client(timeout=timeout_s) as client:
        for drawing_id, label in labels.items():
            expected = seeded_error_rule_ids(label)
            raw = run_one(client, url, model, tools, drawing_id)
            scored = score_run(drawing_id, expected, raw["tool_calls"], raw["answer"])
            row = {
                "drawing_id": drawing_id,
                "expected": expected,
                "clean": not expected,
                **scored,
                "answer": raw["answer"],
                "answer_text": raw["answer_text"],
                "tool_calls": [
                    {"name": c["name"], "arguments": c["arguments"]} for c in raw["tool_calls"]
                ],
                "n_tool_calls": len(raw["tool_calls"]),
                "model_calls": raw["model_calls"],
                "usage": raw["usage"],
                "duration_ms": raw["duration_ms"],
            }
            rows.append(row)
            print(
                f"{drawing_id}: {'PASS' if row['pass'] else 'FAIL'} "
                f"retrieved={row['retrieved']} predicted={row['predicted']} "
                f"expected={expected}",
                flush=True,
            )
    return rows


def summarise(rows: list[dict[str, Any]]) -> dict[str, Any]:
    def slice_rate(subset: list[dict[str, Any]], key: str = "pass") -> dict[str, Any]:
        n = len(subset)
        passed = sum(1 for row in subset if row[key])
        return {"n": n, "passed": passed, "rate": (passed / n) if n else None}

    clean = [row for row in rows if row["clean"]]
    defect = [row for row in rows if not row["clean"]]
    return {
        "all": slice_rate(rows),
        "retrieved": slice_rate(rows, "retrieved"),
        "exact_rule_ids": slice_rate(rows, "exact_rule_ids"),
        "clean": slice_rate(clean),
        "defect": slice_rate(defect),
        "called_apply_published_rules": slice_rate(rows, "called_apply_published_rules"),
        "called_lookup_review_rule": slice_rate(rows, "called_lookup_review_rule"),
        "called_list_heldout_drawings": slice_rate(rows, "called_list_heldout_drawings"),
    }


def ensure_heldout(data_dir: Path, n: int, seed: int) -> None:
    labels = list((data_dir / "labels").glob("syn-*.json"))
    if len(labels) == n:
        return
    generate_set(data_dir, n, seed)


def wait_http(url: str, timeout_s: float = 60.0) -> None:
    deadline = time.time() + timeout_s
    last = None
    while time.time() < deadline:
        try:
            response = httpx.get(url, timeout=1.0)
            if response.status_code == 200:
                return
            last = f"status {response.status_code}"
        except httpx.HTTPError as exc:
            last = type(exc).__name__
        time.sleep(0.2)
    raise RuntimeError(f"{url} not ready: {last}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "runs" / "heldout-seed-22")
    parser.add_argument("--n", type=int, default=N_DRAWINGS)
    parser.add_argument("--seed", type=int, default=HELDOUT_SEED)
    parser.add_argument("--golden-labels", type=Path, default=GOLDEN_LABELS)
    parser.add_argument("--base-url", default="http://127.0.0.1:8088/v1")
    parser.add_argument("--model", default="qwen2.5-1.5b-instruct")
    parser.add_argument("--timeout-s", type=float, default=180.0)
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT / "results" / "heldout-agent-eval-qwen25-1.5b-q4.json",
    )
    parser.add_argument("--model-id", default="Qwen/Qwen2.5-1.5B-Instruct-GGUF")
    parser.add_argument("--model-file", default="qwen2.5-1.5b-instruct-q4_k_m.gguf")
    parser.add_argument("--model-sha256", default="")
    parser.add_argument("--runtime-version", default="")
    parser.add_argument("--oracle-only", action="store_true")
    args = parser.parse_args()

    if args.n != N_DRAWINGS or args.seed != HELDOUT_SEED:
        raise SystemExit("this eval is frozen at n=12, seed=22")

    ensure_heldout(args.data, args.n, args.seed)
    labels = load_labels(args.data)
    overlap = overlap_with_golden(labels, args.golden_labels)
    oracle = run_oracle(labels)
    clean_n = sum(1 for label in labels.values() if not label["defects"])
    defect_instances = sum(len(label["defects"]) for label in labels.values())

    rows: list[dict[str, Any]] = []
    summary: dict[str, Any] | None = None
    if not args.oracle_only:
        wait_http(args.base_url.rstrip("/") + "/models")
        rows = run_agent_eval(
            labels, base_url=args.base_url, model=args.model, timeout_s=args.timeout_s
        )
        summary = summarise(rows)

    artefact = {
        "recorded_at_utc": datetime.now(UTC).isoformat(),
        "git_sha": git_sha(),
        "n": N_DRAWINGS,
        "split": {
            "heldout_seed": HELDOUT_SEED,
            "golden_seed": GOLDEN_SEED,
            "overlap": overlap,
            "clean_drawings": clean_n,
            "defect_drawings": N_DRAWINGS - clean_n,
            "seeded_defect_instances": defect_instances,
        },
        "evidence": "generator region id, kind, and text",
        "pass_rule": [
            "retrieve_drawing_evidence was called for the tasked drawing_id",
            "final JSON error_rule_ids set equals the generator seeded defect rule ids",
            "one run per drawing, temperature 0, no retries",
        ],
        "decode": {
            "temperature": TEMPERATURE,
            "max_tokens": MAX_TOKENS,
            "max_model_calls": MAX_MODEL_CALLS,
        },
        "tools": [tool["function"]["name"] for tool in TOOLS],
        "model": {
            "id": args.model_id,
            "file": args.model_file,
            "sha256": args.model_sha256 or None,
            "quantization": "Q4_K_M",
        },
        "runtime": {
            "name": "llama.cpp llama-server",
            "version": args.runtime_version or None,
            "upstream": args.base_url,
        },
        "oracle": oracle,
        "summary": summary,
        "items": rows,
        "limits": [
            "Synthetic drawings from the public generator. Not a vision eval.",
            "Evidence was generator text, not YOLO, Tesseract, or a VLM.",
            "One 1.5B Q4_K_M instruct model, CPU, n=12, one run, temperature 0.",
            "Not a production agent score.",
        ],
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(artefact, indent=2) + "\n")
    print(
        json.dumps(
            {"overlap": overlap, "oracle": oracle["matched"], "summary": summary},
            indent=2,
        )
    )
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
