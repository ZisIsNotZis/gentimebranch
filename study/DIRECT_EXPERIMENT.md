# Archived direct generation-time branching evaluation

This is the record of development experiments before the standard benchmark campaign. The current [SSOT](SSOT.md) and [benchmark runbook](STANDARD_BENCHMARKS.md) describe the active modes. Archived strict-tool results preserve the original requests and are historical observations. The active runtime uses local validation.

## Historical comparison modes

| Main mode | Planner | Argument generation |
|---|---|---|
| Normal (普通模式, `normal`) | Standard Chat, low reasoning effort and full tool schemas | The ordinary Chat tool call contains the entire argument. The system adds no branch or batch instruction. |
| Native fork (原生分支模式, `auto`) | Raw Completions using the official V4.1 encoder with the low effort template setting | Detect the ordinary typed `content` boundary. Start an independent continuation there. The parent continues with a temporary value, even when there is a single file. |
| Tool fork (工具分支模式, `tool`) | Standard Chat with `content` omitted for `write` and `edits`, using beta strict enforcement | Generate each missing argument through an ordinary complete tool call from the prior conversation and the declaring turn's reasoning. The executor sees ordinary materialized calls. |

The unsplit Raw API control (`raw`) uses the native transport and generates a complete turn in one request. The serial scheduling control (`serial`) waits for each leaf before resuming the parent in the dynamic runner. These diagnose transport and scheduling, respectively. For fixed-brief tests, `serial` and `parallel` schedule the same predeclared requests. `*-guided` and `tool-lean` are prompt variants of their parent modes. The fast, scoped and checked profiles belong to Tool fork. JSON and CLI keep historical identifiers for reproducibility.

Comparing Normal with Native fork changes transport and generation topology. The diagnostic controls help locate the contributions. Beta strict is used for Tool fork declarations because the server otherwise sometimes returns extra properties even with a file-only schema. The original strict replay returned the intended `{"file":"ingest.py"}`.

Use worktree reads, writes, exact edits, Git search/diff, and pytest in SWE. The harness invokes command argument arrays without exposing Bash. The simulated workloads use the same executor for file edits, plus an explicit tool for releasing hidden feedback in the sealed-stage workload. Neither serving interface executes a tool. Execution occurs only after valid generated arguments are present. The harness logs a provider/parser rejection before falling back to ordinary Chat in the native-transport diagnostics and Native fork. In the archived SWE runs, the provider's strict protocol also required the otherwise optional range and glob fields in Tool fork read and list calls. The executable tools and their behavior were equal. Current schemas make those fields explicit across all three modes. The Native fork arm exercises automatic tool-argument forks.

### What the Native fork parent sees at the join

Within an active tool-call block, the parent resumes with temporary values for work already scheduled. The child starts after the DSML `content` opener and stops at the argument delimiter. Closing the calls block provides the usual implicit join. The harness waits for the children in declaration order, reconstructs the tool calls with their complete arguments, executes them and puts the reconstructed calls and tool receipts into history. The next model request encodes that history. The original requests and temporary prefixes remain available in the trace archive. The next generation therefore sees the arguments that the executor received.

In the original BBH swap trajectory, `parent:5:1` sees `[pending]` inside the active tool block. After the join, `parent:6:0` sees the complete `write` argument `(F)`, followed by the write receipt, before considering an optional read. The completed value is already available for reasoning. For `edits`, the analogous visible value is the full replacement array. A read can check persisted state after execution. When a child itself emits the literal placeholder text, the current string parser can accept it as content. In that failure, the text appears in committed history as an actual erroneous write. [Original BBH trace](../results/direct-bbh/bbh-tracking_shuffled_objects_seven_objects.0.auto.json.gz) · [Placeholder leak trace](../results/direct-bbh-swap-original/bbh-tracking_shuffled_objects_seven_objects.0.auto.json.gz)

## Experimental cohorts and decision criteria

- Reuse the seven earlier repository tasks for continuity. They are development cases.
- Use six seeded candidates from upstream SWE-bench Pro V2 HARD-51, two from each of the three repositories with locally prepared toolchains. The manifest fixes seed 3842 and candidate IDs. Only unchanged verifiers that reject empty patches and accept gold patches enter the model trial. Record exclusions and their failures. Source archives use each candidate commit's first parent; adapted Open Library snapshots include a local infogami dependency where needed. This is a convenience-stratified sample, not a leaderboard result.
- Add eight seeded BIG-Bench Hard categories with six official target strings each, packaged as separate answer files within a task. This tests agent delivery and item accuracy given bulk questions. The interaction and score are distinct from the original single-question benchmark. The questions are public and model exposure is unknown.
- Use controls for short tasks, cross-file interfaces, independent long chapters, analytics, and sealed sequential state. The second seed set is initially held out from prompt development. The views-2 and long-briefings-2 cases were later opened for diagnosis and count as replications in the final protocol run. The remaining second-seed cases stay unopened until that run. The chapter checks measure length, section structure and preservation of public facts. They do not grade prose judgment.
- A practically substantial timing target is median paired speedup of at least 1.5× among jointly successful trials. Retain total time and success on all trials to expose apparent speed from early failure. Treat a quality difference within five percentage points as an engineering target. The current task counts cannot establish statistical equivalence at that margin.
- Diagnose first observable divergence using the request prefix, returned output, reconstructed invocation, tool result, repair, and validation. Review missed readiness and actual data dependency before calling a skipped fork an opportunity. On sealed stages a later payload is unavailable until the previous submission is accepted, so repeated single-file forks do not create independent work.

## Running the evaluation

The reference implementation is the module published with DeepSeek-V4.1-Flash-1017. The probe loads it explicitly. Use the [workspace authentication setup](../README.md#environment-and-initial-pilot).

```sh
mkdir -p runs
curl -fsSL \
  https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash-1017/raw/08c8657f02291e11b6f6b63e0e16014f8e748518/encoding/encoding.py \
  -o runs/deepseek-encoding.py
printf '%s  %s\n' 13231c592e958fb39e2af6001dae69d90e7a36b265702b9b390236fb387599e2 runs/deepseek-encoding.py | sha256sum -c
export PYTHONPATH=study:.
```

Run each experiment in a new directory. The commands below use the pinned encoder from the setup.

### Unified runners

The development fixtures below use the current names for the same four configurations. The archived runs used earlier revisions of the controller. Use the standard benchmark runbook for formal comparisons.

```sh
python study/direct_workloads.py --encoder runs/deepseek-encoding.py --out runs/unified-workloads \
  --split unified --modes normal branch-native branch-tool branch-hybrid
python study/direct_workloads.py --encoder runs/deepseek-encoding.py --out runs/unified-bbh \
  --split bbh --bbh-cache results/direct-bbh/data \
  --cases bbh-tracking_shuffled_objects_seven_objects bbh-temporal_sequences \
          bbh-multistep_arithmetic_two bbh-logical_deduction_seven_objects \
  --modes normal branch-native branch-tool branch-hybrid
python study/probe_unified.py --encoder runs/deepseek-encoding.py --out runs/unified-probes.json.gz
```

The unified fixture cohort tests final visible Markdown, long independent document files, standard-library Python modules with executable tests, sequential carried arithmetic, sealed tool feedback, and edits. The benchmark uses programmatic format and functional checks. The fixed-declaration probe instead measures whether each branch path can complete a supplied plan. It does not measure voluntary routing. Use the same four mode names with the direct SWE runner below.

### Archived runners

```sh
python study/direct_workloads.py --encoder runs/deepseek-encoding.py --out runs/direct-training \
  --cases software report long-briefings stateful --modes normal prefix-control serial auto tool auto-guided tool-guided
python study/direct_workloads.py --encoder runs/deepseek-encoding.py --out runs/direct-holdout \
  --split holdout --modes normal auto tool auto-guided tool-guided
python study/direct_workloads.py --encoder runs/deepseek-encoding.py --out runs/direct-bbh \
  --split bbh --modes normal auto tool
python study/run_swe.py --direct --encoder runs/deepseek-encoding.py --out runs/swe-direct-hard51-final \
  --tasks-root /path/to/swe-pro/v2/tasks --images /path/to/images \
  --tasks study/direct-hard51-tasks.txt --host-fallback /path/to/host-environments.json \
  --modes normal auto tool auto-guided tool-guided --turns 42 --seconds 320
python study/direct_width.py --focused --repeats 2 --out runs/direct-verified-width
python study/direct_width.py --focused --repair --out runs/direct-repair-width
python study/direct_workloads.py --encoder runs/deepseek-encoding.py --out runs/direct-ready \
  --split ready --modes normal tool tool-fast
python study/direct_workloads.py --encoder runs/deepseek-encoding.py --out runs/direct-ready-scoped \
  --split ready-holdout --modes normal tool-fast tool-fast-scoped
python study/direct_workloads.py --encoder runs/deepseek-encoding.py --out runs/direct-ready-checked \
  --split ready-checked --modes normal tool-fast tool-fast-checked
python study/direct_summary.py runs/direct-* runs/swe-direct-* --detail runs/direct-details.json
```

The separate ready-prose arm disables thinking in planner and leaves and uses brief local formatting instructions. It is an end-to-end specialization for already determined deliverables. The fixed-brief serial vs concurrent controls hold the leaf requests fixed, and the optional width-study repair checks only the explicit public requirements. Neither approach reads hidden benchmark answers before execution.

The model-visible request itself is archived with every provider response in gzip. The benchmark traces record actual tool dispatch and the final verification. Mode order, encoder and harness hashes are in each run configuration. Timing data from development jobs that overlapped another benchmark process is exploratory.

[Upstream SWE-bench Pro V2 and HARD-51](https://github.com/scaleapi/SWE-bench_Pro-os/tree/66f92766bba642462d4bbe5479e83f91f9211862/v2) · [BIG-Bench Hard pinned data](https://github.com/suzgunmirac/BIG-Bench-Hard/tree/9ee07bd481feebf959a6b59d61ea57bdcf30964d/bbh) · [DeepSeek strict tool schema](https://api-docs.deepseek.com/guides/tool_calls/#strict-mode-beta)
