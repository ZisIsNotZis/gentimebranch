# Archived hosted DSML and real-repository pilot

The follow-up separates three questions: whether the hosted endpoint can continue DSML, whether an agent chooses to branch on its own, and whether a declared batch produces a correct patch when executed through each route. The [SSOT](SSOT.md) specifies the successor design. This report records the earlier batch-gated runner and its evidence.

## Hosted capability

The narrow API compatibility result is positive. The Flash beta chat prefix endpoint continued both an open string parameter and an open JSON array without an API `tools` list. The raw completions endpoint also generated the next invocation after a placeholder, completed an array using FIM, and read back two synthetic receipt values after a reconstructed call block. Captured responses show both canonical and doubled DSML bar spellings; both endpoints produced output that failed the official strict parser in unconstrained root probes.

The repeated dynamic fixture improved from 0/10 initially to 8/10 with an explicit array schema, seeded DSML block, pending-value guidance, and EOS-aware scoring. Serial and parallel each passed 4/5 in that variant. Client-side cancellation after a visible structural delimiter reduced median elapsed time in the sample and passed only 4/10 end to end. In the latter runs several payloads were already correct when the receipt response repeated text, included a thinking tag, or generated a phantom tool call. Client cuts also omitted provider usage, preventing a complete token or charge comparison.

The early raw fork path was gated on a declared batch of at least two targets. It used standard Chat during exploration, then raw DSML for content. The early repository leaves began at `<｜Assistant｜></think>` through the opening argument and omitted the thinking opener. A synthetic recheck changed the assistant marker and observed plain-text deliberation in both responses, with an alternate close in the `<think>` response. [Marker probe](../results/raw-thinking-marker-probe.json.gz)

The pinned V4.1 encoder renders `<｜Assistant｜><think>` and expects `</think>` ahead of a tool block. Hosted raw traces sometimes omit both observed close spellings. A matched transport recheck found different close spellings in two short-answer samples and neither marker in either tool sample. A separate 12-call control crossed tool output with transport, and an eight-call plain-text control crossed tool availability with logprobs. All these control requests omitted the visible close. The observations leave the provider-side mechanism open. [Pinned encoder setup](DIRECT_EXPERIMENT.md#running-the-evaluation) · [Hosted recheck](../results/raw-thinking-transport-recheck.json.gz) · [Tool control](../results/raw-thinking-tool-control.json.gz) · [Schema control](../results/raw-thinking-schema-control.json.gz)

A separate raw lifecycle probe read back a tool receipt and reproduced the expected argument both with direct slot prefill and with the original generated reasoning prefix. The two raw samples mixed reasoning and visible announcements without a thinking close. The corresponding Chat samples returned reasoning, text and tools in distinct fields. A top-level DSML opener can identify where tools begin; it does not locate a preceding reasoning-to-prose transition. [Initial trace](../results/raw-tool-lifecycle-probe-initial.json.gz) · [Full probe](../results/raw-tool-lifecycle-probe.json.gz)

## Replaying a real two-file change

An inventory issue in Ansible exposed a genuine ready-to-edit checkpoint. Before editing, the agent had read the inventory helper and documentation source. The initial full agent wrote the two files in consecutive turns. A replay reconstructed the prompt prefix at that moment and tested two routing prompts on the same evidence. The original instruction produced a batch once in four trials. The explicit decision-point prompt produced zero batches in four trials. The same checkpoint occasionally produced a read action, and occasionally an edit. This result is local to one checkpoint and gives no basis for replacing the original routing prompt.

The one successful declaration supplied a short shared plan and two paths. The stage replay then compared ordinary native edits, independent complete calls, and native DSML argument generation. The verifier ran after capture, so stage latency excludes official grading and any repair loop.

| Phase variant | Ordinary native edits | Deferred tool calls | DSML fork |
|---|---:|---:|---:|
| Dynamic parent with earlier argument placeholders | 2/3, 5.95 s | 3/3, 4.26 s | 0/3, 3.83 s |
| Dynamic parent with isolated child prefixes | 2/3, 5.51 s | 3/3, 3.45 s | 0/3, 2.86 s |
| Predeclared DSML argument slots | 3/3, 6.99 s | 3/3, 4.28 s | 1/3, 3.94 s |

All times are medians over three trials, including failures. Across the variants the normal baseline was allowed a single generation wave because the experiment isolates the edit stage. The full agent comparison permits iterative edits and repair. The plan came from the model's routing replay and the verifier used the real repository's unchanged test files.

The failed traces identify three distinct mechanisms.

- **Structural drift.** In the first dynamic variant the parent reopened the calls block mid-continuation in two trials. In all three trials, the second leaf generated an empty replacement array. Its prompt included the previous placeholder array. That is evidence of a likely context artifact, although it does not reveal the model's private state. [Dynamic traces](../results/swe-fixed-checkpoint/trials.jsonl)
- **Premature parent termination.** After removing sibling placeholders from child prefixes and refining the parser, the parent closed its tool-call block after the first file in all three trials. The harness rejected the incomplete declaration. [Isolated child traces](../results/swe-fixed-isolated-leaf/trials.jsonl)
- **Semantic regression.** Filling predeclared DSML slots removed both preceding failure classes in this sample. All three trials returned nonempty typed edits for both files. Two still left the existing outer `if key:` guard intact, preventing an empty string from reaching the new fallback logic. Each failed the same one of 14 required checks. The passing patch admitted the empty string at that guard. [Predeclared slot traces](../results/swe-fixed-slots/trials.jsonl)

These results support direct control over argument boundaries and independent validation of every assembled patch. They also show why strict syntax success cannot substitute for a functional benchmark.

A new randomized same-checkpoint comparison kept the fixed-slot runtime and changed just one line of the shared plan. It made an existing public requirement explicit at its implementation location: an empty scalar has to get past the old truthiness guard. The original plan passed **0/4** and the explicit condition passed **3/4**. All eight batches materialized. The remaining failure under the revised prompt lost the separator in a nonempty group name, producing `tagstatus` when the verifier expected `tag_status`. This is task-specific debugging on a seen case. [Paired plan traces](../results/swe-plan-sensitivity/trials.jsonl)

## Another repository checkpoint

The qutebrowser task required coordinated changes to schema, YAML migration, Qt flags, documentation, and tests. The tool agent naturally declared all five files. At its ready-to-edit checkpoint, ordinary edits and the deferred-tool arm each passed 3/3. Fixed-slot DSML passed 2/3. In the failed fork, the config migration branch ended before emitting its parameter close. The scheduler rejected the incomplete batch instead of passing it to the runner. Generation-stage medians were 4.84 s ordinary, 1.82 s deferred tools, and 1.74 s DSML. The failed 1.74 s DSML attempt is included in that median. [Five-file checkpoint](../results/swe-qutebrowser-checkpoint/trials.jsonl)

Adding a one-retry policy for structural leaf errors did not establish a reliability gain. The next block passed 1/3 in fork mode. One retry still returned malformed JSON. Another batch produced valid arguments but an incorrect set of Qt flags. That block also showed a valid tool-mode patch failing one regression check, so tool-mode outputs require the same verification. [Retry block](../results/swe-qutebrowser-checkpoint-retry/trials.jsonl)

The three-file Open Library import checkpoint provided a third test of the same mechanism. Ordinary edits and deferred tools passed 3/3. Fixed-slot DSML passed 1/3. The stage medians were 5.92 s, 4.56 s, and 3.65 s, respectively. One raw leaf emitted malformed JSON. A second generated a patch that failed functional verification. [Three-file checkpoint](../results/swe-openlibrary-checkpoint/trials.jsonl)

## Full agent trials

There are 27 graded runs in nine paired task blocks, on seven official SWE-bench Pro V2 tasks across Ansible, Open Library, and qutebrowser. The qutebrowser task was repeated under different fork policies. Oracle and empty-patch checks passed in all admitted environments. The tests and grading scripts were upstream. This workspace used adapted Python sandboxes and shorter agent budgets, so these results are pilot measurements and cannot be presented as leaderboard scores.

The [full-task and fixed-batch comparison](COMPARISON.md) reports scores, timings and usage. The fork arm attempted four batches and joined two. The deferred-tool arm attempted one batch and joined it. Most trials ran entirely through the sequential execution loop. The union of two fork policies and low actual usage limits causal interpretation of the full-agent table. Two fork trials that declared a batch recovered from batch failures using ordinary tools. Two completed a raw DSML batch and eventually passed the upstream verifier.

- **Five-file qutebrowser.** The successful fixed-slot fork generated five file arguments concurrently in about **1.43 s**. The complete agent ran **47.82 s** and passed, versus **33.95 s** for the normal mode in the same block. The fork run made 18 main agent requests versus 16 for the normal run, in addition to its five argument streams. Shell execution consumed similar time, 11.62 versus 11.93 s. In a different paired block, the dynamic fork failed to assemble its four declared calls and recovered sequentially. The tool mode naturally declared five calls, generated them in about 1.58 s, and passed. [Fixed-slot full trials](../results/swe-qutebrowser-slots/trials.jsonl) · [Dynamic full trials](../results/swe-qutebrowser-v4/trials.jsonl)
- **Three-file Open Library imports.** The fixed-slot fork declared three file edits, joined them, and passed the full verifier. The normal and tool trials ended before solving after hitting the generation cap. Neither triggered a batch. This describes the observed paths for one task block. [Full trials](../results/swe-openlibrary-old-final/trials.jsonl)
- **Ansible inventory helper.** The optional modes both passed without declaring forks. They used ordinary edits on the same code and docs that later supplied a fixed-checkpoint experiment. Treat them as normal-path success when assessing actual use of branching. [Full trials](../results/swe-ansible-v3/trials.jsonl)

The [aggregate tables](AGGREGATES.md) and row-level traces preserve individual configurations. Archived calls that returned usage account for about **$0.70** at the applicable published rates. This excludes requests without returned usage, including streams cancelled by the controller. [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/)

## Conclusion

**The hosted protocol works, and routing is a separate limiting factor.** For planned independent edits, DSML slots provide a working cloud implementation. The five-file and three-file full runs show that it can submit a correct patch in a real repository. Dynamic parent generation after inserting placeholders still loses cases at the structural level. Whole-task speedups require a batch large enough to matter and an agent that reaches that batch without extra exploration or repair.

The most reliable measured batch path in this pilot was the existing tool API. For the three unmodified fixed-slot checkpoints it passed 9/9, compared with 4/9 for raw DSML slots. Both batch paths often returned before the ordinary control completed, but failures make those stage times insufficient evidence for a successful-delivery speedup. Raw DSML failures included invalid JSON, a missing close delimiter, and semantically wrong code. A retry can only address part of that chain. The same-plan Ansible intervention shows why retaining the shared decision that matters to correctness is as important as making the branch start and close correctly.

The evidence here supports a selective capability and concrete failure mechanisms. It does not establish a leaderboard-scale quality or latency advantage. A frozen, larger held-out comparison and Terminal-Bench 4.1 generalization are still open. The present runs used DeepSeek Flash only, with low-effort normal agent calls and beta raw completions for DSML argument filling.

## Reproduce the hosted pilot

Use the [pinned encoder and Python setup](DIRECT_EXPERIMENT.md#running-the-evaluation) first. The following commands reproduce the historical raw capability cases.

```sh
python study/dsml_probe.py --encoder runs/deepseek-encoding.py --out runs/dsml-capability.json
python study/dsml_trial.py --encoder runs/deepseek-encoding.py --seeded --scoped --out runs/dsml.jsonl
python study/dsml_trial.py --encoder runs/deepseek-encoding.py --seeded --scoped --cut-stream --out runs/dsml-cut.jsonl
```

The runner uses fresh copies of an upstream base for the agent and verifier. Model API requests stay on the host. The agent sandbox has its task workspace and toolchain, with no network, API credentials, or verifier source. The verifier mounts the unchanged upstream tests on a separate fresh checkout and applies the captured patch. Gold patches are used only to qualify the grader.

```sh
git clone --filter=blob:none --sparse https://github.com/scaleapi/SWE-bench_Pro-os.git runs/swe-pro
git -C runs/swe-pro checkout 66f92766bba642462d4bbe5479e83f91f9211862
git -C runs/swe-pro sparse-checkout set v2
mkdir -p runs/images
while IFS= read -r instance; do
  bash study/fetch_image.sh "$instance" runs/images "$(command -v crane)"
done < study/pilot-tasks.txt
python study/run_swe.py --tasks-root runs/swe-pro/v2/tasks --images runs/images \
  --tasks study/pilot-tasks.txt --encoder runs/deepseek-encoding.py --out runs/swe-pilot \
  --fork-policy slots
```

The preflight requires the unchanged official verifier to reject the empty patch and accept the reference patch before a task enters the experiment. If OCI extraction is unavailable, `--host-fallback` accepts a JSON mapping of task ID to `source` and `host_python` paths. Fetch the base revisions listed in the TSV files. The adapted environments here used project-specific Python venvs. Ansible requires an xdist version with `--boxed` and the [reporting adapter](adapters/ansible_pytest_sitecustomize.py) for source-relative pytest test IDs. Open Library needs `vendor/infogami`; the first Open Library pilot environment used commit `cb117b021773f9a9a5c2fd9594f55e1afe74a5c9`, and the legacy publisher case used `c50a56933bbf0aec7a746a0cac2aefedb669cca4`. [Dependency snapshots](env) list the installed packages. The qutebrowser verifier required its historical PyQtWebEngine 5.15.0 and a precompiled pyPEG2 dependency to avoid an older escape-sequence warning being treated as an import error.

Completed trials store requests, verifier logs, tool output and patches. Newer configurations record code and encoder hashes. The older trace logger sometimes retained a live list reference, so some archived request bodies contain later messages. The outbound JSON had already been serialized; patch grading, timing and observed execution remain usable. An initial eight-request routing replay exposed the finished task and its replay scores are invalid. The repaired replay reconstructs the request prefix and records its length. An Open Library run also hit a truncated HTTP chunk; the updated collector retains received deltas. Client cuts often omit final provider usage.

## Replay and analysis

```sh
PYTHONPATH=study:. python study/replay_prompt.py /path/to/swe-tool-trial.json.gz \
  --at agent:9 --out runs/prompt-routing.jsonl
python study/replay_batch.py runs/prompt-routing.jsonl \
  --task /path/to/task --image /path/to/image --host-fallback /path/to/fallback.json \
  --encoder runs/deepseek-encoding.py --out runs/fixed-checkpoint
python study/summarize.py --cloud results/dsml-runtime*.jsonl.gz \
  --swe results/swe-ansible-v3 results/swe-ansible-extra results/swe-openlibrary-v3 \
  results/swe-openlibrary-extra results/swe-qutebrowser-v4 results/swe-fixed-checkpoint \
  results/swe-fixed-isolated-leaf results/swe-fixed-slots
```

A checkpoint replay is a one-stage intervention on already gathered evidence and a frozen shared plan. The full agent remains responsible for discovering whether batching is worthwhile. Their times answer different questions.
