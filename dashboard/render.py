"""Render the local research dashboard from the Wavefront record and saved runs."""
from argparse import ArgumentParser
from collections import defaultdict
from functools import partial
import gzip
from html import escape
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
from statistics import median
from time import time


ROOT = Path(__file__).resolve().parents[1]
DASHBOARD = Path(__file__).resolve().parent
STATE = ROOT / "study" / "wavefront.json"
MODES = {"normal": "普通", "normal+continuation": "普通补全对照", "normal+codec": "普通补全 · 无损写入", "reference": "Reference", "branch-native": "原生分支",
         "branch-tool": "工具分支", "branch-tool+prefix": "工具分支 + 参数续写",
         "branch-hybrid": "混合分支", "local": "局部续写",
         "branch-tool+bundle": "工具分支 + 文件批次", "branch-native+rolling": "原生参数分支",
         "branch-tool+codec": "工具分支 · 无损写入", "branch-native+codec": "原生分支 · 无损写入",
         "branch-native+codec-serial": "原生分支 · 同前缀串行对照",
         "branch-tool+sections": "工具章节分支", "branch-native+headings": "原生标题分支",
         "native-serial": "原生串行", "native-rolling": "原生参数分支",
         "compact": "紧凑串行", "staged": "一次计划后并发"}


def label(value):
    return escape(str(value))


def link(path, name):
    # Evidence stays inside this workspace. Reject schemes and traversal.
    path = str(path).removeprefix("../")
    if not path.startswith(("study/", "results/")) or ".." in Path(path).parts:
        return label(name)
    return f'<a href="../{escape(path, quote=True)}">{label(name)}</a>'


def read_records(path):
    if not path.exists():
        return []
    text = path.read_text()
    # An active runner may have written only part of its next record.
    return [json.loads(line) for line in text.splitlines(keepends=True) if line.endswith("\n") and line.strip()]


def trial_metrics(run, row):
    metrics = dict(output=row.get("output_tokens"), unmetered=row.get("unmetered_requests"),
                   peak=None, tools=None, endpoints=[])
    if "unmetered_requests" in row:
        return metrics
    name = row.get("trace")
    if not isinstance(name, str) or Path(name).name != name or not (run / name).is_file():
        return metrics
    try:
        with gzip.open(run / name, "rt") as stream:
            record = json.load(stream)
        agent = record.get("agent", record)
        requests = agent.get("requests")
        if requests is None:
            return metrics
        usages = [(req.get("response") or {}).get("usage") or {} for req in requests]
        endpoints = [(req.get("origin"), req.get("status") == 200)
                     for req in [*requests, *agent.get("provider_controls", [])] if req.get("origin")]
        return dict(output=sum(u.get("completion_tokens", 0) for u in usages),
                    unmetered=sum("completion_tokens" not in u for u in usages),
                    peak=max((u["prompt_tokens"] for u in usages if "prompt_tokens" in u), default=None),
                    tools=sum(msg.get("role") == "tool" for msg in agent["messages"])
                    if "messages" in agent else None, endpoints=endpoints)
    except (OSError, ValueError):
        return metrics


def table(headers, rows, title):
    heading = "".join(f'<th scope="col">{label(value)}</th>' for value in headers)
    body = "".join(
        f'<tr><th scope="row">{values[0]}</th>'
        + "".join(f"<td>{value}</td>" for value in values[1:]) + "</tr>"
        for values in rows
    )
    return (f'<div class="table-wrap" tabindex="0" role="region" aria-label="{label(title)}">'
            f'<table><thead><tr>{heading}</tr></thead><tbody>{body}</tbody></table></div>')


def seconds(value):
    return f"{value:.2f}" if isinstance(value, (float, int)) else "—"


def median_time(rows, key):
    values = [row[key] for row in rows if isinstance(row.get(key), (float, int))]
    return seconds(median(values)) if values else "—"


def matched_timings(records, candidate):
    keys = ("logical_seconds", "agent_seconds")
    ordinary = {(r["task"], r.get("repeat", 0)): r for r in records if r.get("mode") == "normal"}
    pairs = [(ordinary.get((r["task"], r.get("repeat", 0))), r) for r in records if r.get("mode") == candidate]
    pairs = [(base, r) for base, r in pairs if base and base.get("success") and r.get("success")
             and base.get("unmetered") == r.get("unmetered") == 0
             and all(isinstance(row.get(key), (int, float)) for row in (base, r) for key in keys)]
    if not pairs:
        return ""
    maxima = {key: max(max(base[key], r[key]) for base, r in pairs) for key in keys}
    points = []
    for base, row in pairs:
        cells = []
        for key, name in zip(keys, ("逻辑", "实际")):
            values = []
            for record, mode in ((base, "普通"), (row, MODES.get(candidate, candidate))):
                value = record[key]
                width = value / maxima[key] * 100 if maxima[key] else 0
                values.append(f'<div class="bar-row"><span>{label(mode)}</span>'
                              f'<span class="bar-track" aria-hidden="true"><span style="width:{width:.1f}%"></span>'
                              f'</span><span>{seconds(value)} 秒</span></div>')
            cells.append(f'<div><strong>{name}</strong>{"".join(values)}</div>')
        points.append(f'<li><h4>{label(row["task"])}</h4><div class="bar-pair">{"".join(cells)}</div></li>')
    return ('<details open><summary>同题通过的时间对照</summary>'
            '<p class="muted">逻辑和实际使用各自的秒数刻度。逐题表保留所有失败。</p>'
            f'<ul class="workload-bars">{"".join(points)}</ul></details>')


def run_card(run, historical=False):
    records = read_records(run / "trials.jsonl")
    config_file = run / "config.json"
    config = json.loads(config_file.read_text()) if config_file.exists() else {}
    regrade_file = max(run.glob("reevaluation-*-v*.json"),
                       key=lambda file: int(file.stem.rsplit("v", 1)[1]), default=run / "reevaluation-visible-v0.json")
    regrade = json.loads(regrade_file.read_text()) if regrade_file.exists() else {}
    run_path = run.relative_to(ROOT).as_posix()
    mode_rows = defaultdict(list)
    reference = {}
    for row in records:
        reevaluated = regrade.get("traces", {}).get(row.get("trace"))
        if reevaluated:
            row["original_success"] = row["success"]
            row["success"] = reevaluated["reevaluated"]["success"]
        row.update(trial_metrics(run, row))
        mode = row.get("mode", row.get("arm", "未标记"))
        mode_rows[mode].append(row)
        if mode in ("normal", "reference") and row.get("success") and row.get("unmetered") == 0:
            reference[row.get("task"), row.get("repeat", 0)] = row.get("logical_seconds")
    modes = dict.fromkeys([*config.get("modes", []), *mode_rows])
    endpoint_stats = defaultdict(lambda: [0, 0])
    for row in records:
        for origin, passed in row["endpoints"]:
            endpoint_stats[origin][0] += 1
            endpoint_stats[origin][1] += int(passed)
    endpoint_line = " · ".join(f"{origin} {passed}/{total}"
                               for origin, (total, passed) in sorted(endpoint_stats.items()))
    summary = []
    for mode in modes:
        group = mode_rows[mode]
        ratios = []
        if mode not in ("normal", "reference"):
            for row in group:
                other = reference.get((row.get("task"), row.get("repeat", 0)))
                current = row.get("logical_seconds")
                if row.get("success") and row.get("unmetered") == 0 and other and current and current > 0:
                    ratios.append(other / current)
        speed = f"{median(ratios):.2f}×（{len(ratios)} 对）" if ratios else "—"
        outputs = sum(row["output"] for row in group if row["output"] is not None)
        peak = max((row["peak"] for row in group if row["peak"] is not None), default=None)
        tools = [row["tools"] for row in group if row["tools"] is not None]
        summary.append((label(MODES.get(mode, mode)), f"{sum(bool(r.get('success')) for r in group)}/{len(group)}",
                        median_time(group, "logical_seconds"), median_time(group, "agent_seconds"),
                        f"{outputs:,}" if any(r["output"] is not None for r in group) else "—",
                        f"{peak:,}" if peak is not None else "—",
                        f"{sum(tools):,}" if tools else "—", str(sum(r.get("forks", 0) for r in group)), speed))
    detail = []
    for row in records:
        name = str(row.get("task", "未标记"))
        mode = row.get("mode", row.get("arm", "未标记"))
        trace = row.get("trace")
        if isinstance(trace, str) and Path(trace).name == trace and (run / trace).exists():
            name = link(f"{run_path}/{trace}", name)
        else:
            name = label(name)
        grade = "通过" if row.get("success") else "未通过"
        if row.get("original_success", row.get("success")) != row.get("success"):
            grade += "（复评）"
        detail.append((name, label(MODES.get(mode, mode)), grade,
                       seconds(row.get("logical_seconds")), seconds(row.get("agent_seconds")),
                       label(row.get("forks", "—")), label(row.get("protocol_errors", "—")), label(row.get("end", "—")),
                       label("—" if row["unmetered"] is None else row["unmetered"])))
    planned = len(config.get("schedule", []))
    count = f"{len(records)}/{planned}" if planned else str(len(records))
    title = ("历史千问对照" if historical else
             f"修复后复跑 · {run.name}" if run.parent.name == "qwen-context-reruns" else run.name)
    scope = config.get("scope")
    cohort = "固定写入检查点" if scope == "ready checkpoint only" else config.get("split", "")
    evidence = " · ".join(link(f"{run_path}/{file}", caption) for file, caption in (
        ("config.json", "运行配置"), ("trials.jsonl", "原始试验数据"), ("summary.md", "原始结果摘要"),
        (regrade_file.name, "复评与原结果")
    ) if (run / file).exists())
    summary_html = table(("模式", "通过", "逻辑中位（秒）", "实际中位（秒）", "输出 tokens", "输入峰值",
                          "工具调用", "分支", "同题提速"),
                         summary, title) if summary else "<p>等待试验结果。</p>"
    detail_html = ("<details><summary>逐题结果与原始轨迹</summary>"
                   + table(("题目", "模式", "验收", "逻辑秒", "实际秒", "分支", "协议异常", "结束原因", "缺计量请求"),
                           detail, f"{title}逐题结果")
                   + "</details>") if detail else ""
    timing = matched_timings(records, "branch-native+rolling") if cohort == "short-wave15" else ""
    badge = f'{cohort} {count} 次'
    if regrade:
        badge += f' · 复评 {regrade["evaluator"]}'
    endpoint_html = f'<p class="muted">端点成功请求（含控制请求）{label(endpoint_line)}</p>' if endpoint_line else ""
    live_file = run / "live.json"
    if live_file.exists():
        live = json.loads(live_file.read_text())
        if live["state"] == "running":
            age = time() - live["utc"]
            state = "正在运行" if age < 10 else "未收到最新状态"
            active = "、".join(f"{case} / {MODES.get(mode, mode)}" for _, case, mode in live["active"])
            queue = f"{state} · 等待 {live['waiting']} · {active}"
            load = []
            for origin, item in live["endpoints"].items():
                detail = f"{origin} 在途 {item['in_flight']}"
                if item["cooldown_seconds"]:
                    detail += f" · 冷却 {item['cooldown_seconds']:.0f} 秒"
                if item["seconds_per_token"]:
                    detail += f" · 约 {1 / item['seconds_per_token']:.0f} 等效 tokens/s"
                load.append(detail)
            endpoint_html += f'<p class="muted">{label(queue)}<br>{label(" · ".join(load))}</p>'
    return (f'<article class="card"><div class="run-heading"><h3>{label(title)}</h3>'
            f'<span class="status">{label(badge)}</span></div>{summary_html}'
            f'<p class="evidence">{evidence}</p>{endpoint_html}{timing}{detail_html}</article>')


def render():
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    notes = "".join(
        f'<article class="card"><span class="tag">{label(note["kind"])}</span>'
        f'<h3>{label(note["title"])}</h3><p>{label(note["text"])}</p>'
        + (f'<p class="evidence">{link(note["href"], "查看证据")}</p>' if note.get("href") else "")
        + "</article>"
        for note in state.get("notes", [])
    )
    versions = "".join(
        f'<div><dt>{label(item["name"])}</dt><dd>'
        + (link(item["href"], item["version"]) if item.get("href") else label(item["version"])) + "</dd></div>"
        for item in state.get("versions", [])
    )
    conditions = "".join(f"<li>{label(value)}</li>" for value in state.get("conditions", []))
    historical = ROOT / "results" / "qwen-local-unified"
    candidates = sorted((ROOT / "results").glob("qwen-wave*"),
                        key=lambda directory: directory.stat().st_mtime, reverse=True)
    reruns = ROOT / "results" / "qwen-context-reruns"
    status = state.get("status", "基线审计")
    manifest = reruns / "manifest.json"
    if manifest.exists():
        replay_runs = sorted(path for path in reruns.iterdir() if (path / "config.json").exists())
        candidates = [*replay_runs, *candidates]
        expected = sum(row["affected_trials"] for row in json.loads(manifest.read_text()))
        recorded = sum(len(read_records(run / "trials.jsonl")) for run in replay_runs)
        if (reruns / "completion.json").exists():
            status = "复跑结束" if recorded == expected else "复跑结束，部分条件缺少结果"
        status += f" · 已记录 {recorded}/{expected}"
    runs = [run_card(run) for run in candidates if run.is_dir()]
    if historical.exists():
        runs.append(run_card(historical, historical=True))
    head = (DASHBOARD / "layout.html").read_text()
    return head.format(
        wave=label(state.get("wave", "首轮 Wavefront")),
        status=label(status),
        objective=label(state.get("objective", "同一模型并发完成短续写，在客观验收质量匹配时缩短逻辑关键路径。")),
        next=label(state.get("next", "冻结独立 Reference，审计首轮轨迹，验证短续写分支。")),
        notes=notes or "<p>等候本轮研究记录。</p>",
        versions=f'<section><h2>版本</h2><dl>{versions}</dl></section>' if versions else "",
        conditions=f"<ul>{conditions}</ul>" if conditions else "",
        runs="".join(runs) or "<p>等待试验结果。</p>",
    )


class Handler(SimpleHTTPRequestHandler):
    def do_GET(self):
        path = self.path.partition("?")[0]
        if path == "/":
            self.send_response(302)
            self.send_header("Location", "/dashboard/")
            self.end_headers()
            return
        if path in ("/dashboard/", "/dashboard/index.html"):
            contents = render().encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(contents)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(contents)
            return
        file = Path(self.translate_path(path)).resolve()
        if file == DASHBOARD / "style.css" or (file.is_file() and any(
            file.is_relative_to(ROOT / subdir) for subdir in ("results", "study")
        )):
            return super().do_GET()
        self.send_error(404)


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--serve", action="store_true", help="Render live on each load at /dashboard/")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if args.serve:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), partial(Handler, directory=str(ROOT)))
        print(f"http://127.0.0.1:{args.port}/dashboard/", flush=True)
        server.serve_forever()
    else:
        (DASHBOARD / "index.html").write_text(render())


if __name__ == "__main__":
    main()
