"""Aggregate direct comparison and extract per-turn routing evidence."""
import argparse
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path
from statistics import median


MODE_LABELS = {
    "branch-hybrid": "混合分支模式",
    "branch-tool": "工具分支模式",
    "branch-native": "原生分支模式",
    "normal": "普通模式",
    "unified-native": "原生分支模式（统一）",
    "unified-tool": "工具分支模式（统一）",
    "unified-hybrid": "混合分支模式",
    "auto": "原生分支模式",
    "tool": "工具分支模式",
    "auto-guided": "原生分支模式（提示优化）",
    "tool-guided": "工具分支模式（提示优化）",
    "tool-lean": "工具分支模式（精简提示）",
    "tool-fast": "工具分支模式（快速）",
    "tool-fast-scoped": "工具分支模式（快速、局部上下文）",
    "tool-fast-checked": "工具分支模式（快速、局部上下文、校验）",
    "raw": "无分支前缀续写对照",
    "serial": "串行调度对照",
    "parallel": "固定子请求并发对照",
}


def covered_time(windows):
    if not windows:
        return 0
    windows = sorted(windows)
    start, end = windows[0]
    total = 0
    for low, high in windows[1:]:
        if end < low:
            total += end - start
            start, end = low, high
        else:
            end = max(end, high)
    return total + end - start


def interpret(trace):
    agent = trace["agent"]
    requests = agent["requests"]
    events = agent["events"]
    usage = [q.get("response", {}).get("usage") or {} for q in requests]
    counts = Counter(e["event"] for e in events)
    windows = [(q["utc"], q["utc"] + q["seconds"]) for q in requests]
    leaf_windows = [w for q,w in zip(requests, windows) if q["label"].startswith(("arg:", "defer:", "inline:", "section:", "compat:inline:"))]
    turns = []
    for m in agent["messages"]:
        if m["role"] != "assistant":
            continue
        calls = []
        for c in m.get("tool_calls", []):
            f = c["function"]
            try:
                args = json.loads(f["arguments"])
                if not isinstance(args, dict):
                    raise ValueError("expected an object")
            except ValueError:
                calls.append(dict(name=f["name"], file=None, content_chars=0, malformed=True))
                continue
            content = args.get("content")
            calls.append(dict(name=f["name"], file=args.get("file"),
                              content_chars=len(content) if isinstance(content, str) else
                              len(json.dumps(content)) if content is not None else 0))
        turns.append(calls)
    widths = [len({c["file"] for c in turn if c["file"] and c["name"] in ("write", "edits")}) for turn in turns]
    scores = (trace.get("grade") or {}).get("checks") or {}
    return dict(item_pass=sum(scores.values()), item_total=len(scores),
                calls=len(requests), branches=counts["fork"], joins=counts["join"],
                failures=counts["protocol_error"] + counts["generation_error"],
                public_retries=counts["public_check_failed"], tools=counts["tool_result"],
                branch_kinds=dict(Counter(e.get("kind", "argument") for e in events if e["event"] == "fork")),
                inline_fallbacks=counts["inline_fallback"], file_retries=counts["file_retry"],
                root_fallbacks=sum(q["label"].startswith("fallback:") for q in requests),
                reasoning_recoveries=counts["reasoning_boundary_recovery"],
                n_usage=sum(bool(u) for u in usage),
                peak_cost=sum((u.get("prompt_cache_hit_tokens", 0)*0.006
                    +(u.get("prompt_tokens", 0)-u.get("prompt_cache_hit_tokens", 0))*0.30
                    +u.get("completion_tokens", 0)*1.20)/1_000_000 for u in usage),
                tokens_in=sum(u.get("prompt_tokens", 0) for u in usage),
                tokens_out=sum(u.get("completion_tokens", 0) for u in usage),
                max_context=max((u.get("prompt_tokens", 0) for u in usage), default=0),
                cache=sum(u.get("prompt_cache_hit_tokens", 0) for u in usage),
                api_active=covered_time(windows),
                overlap=sum(hi-lo for lo,hi in windows)-covered_time(windows),
                leaf_overlap=sum(hi-lo for lo,hi in leaf_windows)-covered_time(leaf_windows),
                wide=sum(n >= 2 for n in widths), widths=widths, turns=turns,
                tool_errors=[dict(turn=e["turn"], tool=e["tool"], output=e["output"][:220])
                             for e in events if e["event"] == "tool_result" and e["output"].startswith("Tool error")],
                protocol=[e for e in events if e["event"] in ("protocol_error", "generation_error")])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directories", nargs="+", type=Path)
    parser.add_argument("--detail", type=Path)
    args = parser.parse_args()
    details = []
    print("| Suite | Mode | Success | Checks | Median agent s | Sum agent s | Sum verifier s | Input | Cached | Output | Peak context | API | Executed tools | Branches | Wide turns | 子请求重叠秒数 | Protocol errors | Public checks failed | Usage | Est. USD range |")
    print("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for folder in args.directories:
        buckets = defaultdict(list)
        index = folder / "trials.jsonl"
        if not index.exists():
            continue
        for line in index.read_text().splitlines():
            row = json.loads(line)
            with gzip.open(folder / row["trace"], "rt") as stream:
                trace = json.load(stream)
            detail = row | interpret(trace) | dict(suite=folder.name)
            details.append(detail)
            buckets[row["mode"]].append(detail)
        for mode, rows in sorted(buckets.items()):
            def total(k):
                return sum(r[k] for r in rows)
            elapsed = total("agent_seconds")
            timing = median(r["agent_seconds"] for r in rows)
            verifier = f'{sum(r["verifier_seconds"] for r in rows):.2f}' if all("verifier_seconds" in r for r in rows) else "—"
            print(f'| {folder.name} | {MODE_LABELS.get(mode, mode)} | {total("success")}/{len(rows)} | {total("item_pass")}/{total("item_total")} | {timing:.2f} | {elapsed:.2f} | {verifier} '
                  f'| {total("tokens_in"):,} | {total("cache"):,} | {total("tokens_out"):,} '
                  f'| {max(r["max_context"] for r in rows):,} | {total("calls")} | {total("tools")} '
                  f'| {total("branches")} | {total("wide")} | {total("leaf_overlap"):.2f} | {total("failures")} '
                  f'| {total("public_retries")} | {total("n_usage")}/{total("calls")} | {total("peak_cost")/2:.4f}–{total("peak_cost"):.4f} |')
    print("\n| Suite | Comparator | Matched tasks | Normal passed | Comparator passed | Joint pass | Median normal / comparator time |")
    print("|---|---|---:|---:|---:|---:|---:|")
    matched = defaultdict(dict)
    for row in details:
        matched[row["suite"], row["task"], row["repeat"]][row["mode"]] = row
    pairs = defaultdict(list)
    for (suite, _, _), variants in matched.items():
        normal = variants.get("normal")
        if normal:
            for mode, result in variants.items():
                if mode != "normal":
                    pairs[suite, mode].append((normal, result))
    for (suite, mode), rows in sorted(pairs.items()):
        joint = [(a,b) for a,b in rows if a["success"] and b["success"]]
        ratios = [a["agent_seconds"]/b["agent_seconds"] for a,b in joint]
        effect = f"{median(ratios):.2f}×" if ratios else "—"
        print(f'| {suite} | {MODE_LABELS.get(mode, mode)} | {len(rows)} | {sum(a["success"] for a,b in rows)} '
              f'| {sum(b["success"] for a,b in rows)} | {len(joint)} | {effect} |')
    if args.detail:
        args.detail.write_text(json.dumps(details, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
