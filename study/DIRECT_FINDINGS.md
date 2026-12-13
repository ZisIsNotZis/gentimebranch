# Direct branching findings

[Implemented runner and reproduction](DIRECT_EXPERIMENT.md) · [Campaign metric tables](../results/direct-campaign/summary.md) · [Current design](SSOT.md)

## First divergences from the archived requests

| Case | First observed divergence | Causal reading |
|---|---|---|
| Eight chapter files, initial automatic version | At `parent:3:1`, the model closed the DSML calls block, fabricated the next user tool-result message, opened a new assistant turn, and requested the same file again. Later repeated cycles affected the next file. | The harness accepted generated role transitions as part of the live parent. The resulting 20 leaf requests for eight chapters included duplicate work, with 160.78 s total despite all eight files eventually passing. Same-prefix replay changed only the parent stop list. Three original samples generated a fake user role and none of the three bounded responses did. The parser now also discards generated text beyond a closed tool block. [Long trace](../results/direct-training-v2/long-briefings.0.auto.json.gz) · [Boundary intervention](../results/direct-parent-boundary-replay.json.gz) |
| Six-file Python package, initial normal version | The one long ordinary Chat generation hit the 6,500 per-request token cap after writing several tool envelopes, so the runner rejected the incomplete turn. | This is a generation-cap failure. It does not show incorrect code. The new fixed runner uses a 10,000 cap in each mode. The initial comparison remains archived as development data. [Normal trace](../results/direct-dev/software.0.normal.json.gz) |
| Same package, initial deferred-tool version | After committing the first file, the model emitted a whole argument under a file-only schema and named its resource `file`. The child changed the path to `ingest.py`, so target validation rejected it. | The request used the ordinary, non-strict implementation. A replay of the same planner context with beta strict returned the intended `ingest.py` and no content. The strict protocol and explicit argument validation are now part of the tool-pressure condition. [Failed run](../results/direct-dev/software.0.tool.json.gz) · [Strict replay](../results/direct-strict-schema-replay.json.gz) |
| Tracking seven objects, BBH item 237 | Before the first fork, the automatic raw parent correctly tracked Fred holding green after the second swap, then assigned Dave black instead of green during the third swap. It concluded F. The eventual content continuation faithfully wrote F. Normal Chat tracked that swap correctly and wrote D, as did Tool fork. | The error started in the main raw model reasoning. The existence of a later branch did not introduce this particular wrong answer. The transport and planning trace differ before any argument split, so the case does not isolate a pure topology effect. [Native fork trace](../results/direct-bbh/bbh-tracking_shuffled_objects_seven_objects.0.auto.json.gz) · [Normal trace](../results/direct-bbh/bbh-tracking_shuffled_objects_seven_objects.0.normal.json.gz) |
| Formal fallacies, six BBH items | Every arm returned the same valid or invalid labels enclosed in parentheses. The exact-match target labels omit parentheses. | This is an output-format disagreement, common to all arms. The batch wrapper asked for lettered choices in parentheses and the answers used that styling for literal labels. Exact scores remain visible. The diagnostic normalized score treats that specific extra pair of parentheses as presentation. [BBH traces](../results/direct-bbh) |
| Five sealed calculation stages | Each submission needs an externally released receipt and a new input set. Normal passed in 13.72 s, Native fork in 19.22 s, and Tool fork in 24.58 s. No run had concurrent sibling payloads. | Every file-generation fork here was width one. Prior state is unknown until acceptance, so the split cannot remove the true critical path. The extra request costs are exposed without any need for a weaker task. [Stateful results](../results/direct-training-v2) |
| Independent short answers, BBH | The normal arm can emit six small write calls in one tool response. On web-of-lies, Native fork took six individually completed forks, each parent closing its tool block after its first placeholder. | Batchability was real. The automatic parent repeatedly chose a one-file turn. For these very small arguments, even the strict tool mode's concurrent expansion can cost more than the few tokens normal Chat would have generated per value. [Matched BBH traces](../results/direct-bbh) |

The public provider contract lists beta FIM as non-thinking mode only. The nonstreaming Native fork and Raw arms ask the service to continue a publicly encoded thinking prefix. They can visibly produce a reasoning passage, but low-effort equivalence to the Chat API is unverified. Treat the raw-vs-Chat comparison as an end-to-end implementation comparison. [Provider capabilities](https://api-docs.deepseek.com/quick_start/pricing/)

## Environment screening

Seven prior SWE-bench tasks remain eligible development cases. The six newly sampled HARD-51 candidates are listed in the manifest. Two passed both verifier checks in the adapted host environment. Among the other four, one qutebrowser verifier requires Xvfb, an Open Library revision imports an unavailable Babel compatibility module, and an Ansible multipart assertion fails even for the gold patch. Those exclusions are environment results, never model failures. The original verification logs include the fourth candidate's test errors. [HARD-51 screening](../results/swe-direct-hard51) · [Frozen candidates and source revisions](direct-hard51-bases.tsv)

## Wide generation and prompt intervention

The five final-harness exploratory runs on the first eight-chapter fixture were 35.58 s normal, 59.83 s Native fork, 73.20 s guided Native fork, 54.66 s Tool fork, and 49.57 s guided Tool fork. The normal patch delivered seven of eight chapters. In its second write turn, three calls omitted the file parameter. The agent attempted repairs, wrote one file twice, and announced completion with bridge missing. Both Tool fork modes and the Native fork run passed eight of eight requirements. The Native fork run only forked two arguments and required a Chat fallback, so its pass is an outcome of the hybrid policy. Guided Native fork wrote all eight with uppercase file paths after resolving an ambiguous `NAME.md` placeholder in the wrong direction. A filename-only diagnostic normalization made all eight chapters pass. The later prompt now lists the exact lowercase paths for every mode. [Wide traces](../results/direct-focused-wide)

In the successful guided Tool fork run, one width-four wave overlapped its child requests by 13.27 seconds, and all three waves overlapped by 18.43 seconds in total. The planner spent 17.86 s and about 2,700 reasoning tokens before the first wave, then spent another 12.49 s and about 3,000 reasoning tokens on a post-write inspection decision. Real concurrency was visible. Serial deliberation still dominated completion time. In the normal run, the missing output prevents a successful-pair speedup estimate.

On four matched ready-to-write replays per alternative, the lean prompt reduced median planner latency from 30.03 to 9.59 s. Both generated the exact eight ready file declarations in two of four samples. One existing-guidance sample drafted about 16,600 characters of chapter text in visible planner content despite its file-only schemas. One lean sample instead produced only `RIDGE.md`. Removing duplicated planning work is promising at the request level. In the first two held-out task runs, the lean arm completed neither task, while normal and guided Tool fork each completed one. It remains a candidate, not a winner. [Planner replays](../results/direct-lean-planner-replay.json.gz) · [End-to-end lean holdout](../results/direct-lean-holdout)

A later lean holdout reproduced a provider schema deviation even with every tool marked `strict: true` on the beta route. The planner chose the correct `customer_view.py` but also generated over 2,500 characters of forbidden content. The runner rejected it at that revision and the package remained partial. The updated runner records and discards any such upstream body and requests the real child continuation. An actual child target mismatch now returns a failed batch receipt for replanning without applying the incomplete batch. The original request and provider response remain available for diagnosis. [Strict violation](../results/direct-lean-holdout/views-2.0.tool-lean.json.gz) · [Replayed child repair](../results/direct-strict-payload-repair.json.gz) · [Current adapter](direct_agent.py)

## Completed benchmark slice

Across eight BIG-Bench Hard bundles, each with six exact-match items, ordinary Chat passed 6/8 whole tasks and 36/48 items. Native fork passed 5/8 whole tasks and 40/48 items. Tool fork passed 6/8 whole tasks and 36/48 items. On jointly successful bundles, the median paired speedup relative to normal was 0.43× for Native fork and 0.55× for Tool fork. Each arm failed all six formal-fallacy items on the same extra parentheses. The underlying labels agree with all six targets. On the Dyck task, Native fork submitted five correct items. The other two submitted none after a normal length cutoff or a deferred target mismatch. These observations explain the opposite ordering of exact item and whole-task scores. [BBH metrics](../results/direct-campaign/summary.md) · [BBH traces](../results/direct-bbh)

## Fixed-brief width control

The two launch policies used the same eight per-file Chat requests within each seed. The focused leaves use non-thinking mode and a local length target of roughly 320 words. That intervention is limited to ready, independent prose. The single-request control still uses ordinary Chat thinking.

- In the transit-stores brief, all eight serial and all eight concurrent artifacts passed. Eight concurrent leaves finished in **4.13 s**, versus **27.93 s** with the same continuations serialized. This is **6.76×** for the write-argument wave. It excludes deciding what to write, collecting prerequisites, and post-execution review. The ordinary single request did not pass all eight, so the fixture supplies a clean speed comparison between the two schedules.
- In the adjacent cold-storage brief, both launch policies passed seven of eight. The failed chapter paraphrased the risk label instead of copying it and lost an exact checker point. The fixture prompt now explicitly names the exact-risk text requirement. Repeated trials are tracked separately to avoid overwriting the original outcome.
- With thinking leaves and only the broad 280–420 word instruction, the first ready brief took 65.51 s serial and 12.05 s concurrent, but neither completed all eight checks. Normal did, in 31.63 s. The measured phase acceleration did not by itself meet the quality requirement. [Thinking-leaf control](../results/direct-frozen-width) · [Focused control](../results/direct-focused-width)

## Seven original repository tasks

The first direct full-task comparison finished all 21 trials using the common no-Bash worktree interface. This development run predates the repaired parent turn boundary and strict-planner payload handling.

| Mode | Verifier success | Median agent time | Sum agent time | API calls | Actual file-argument forks | Overlapping sibling-request seconds |
|---|---:|---:|---:|---:|---:|---:|
| Normal | 5/7 | 54.26 s | 424.32 s | 148 | 0 | 0 |
| Native fork | 5/7 | 107.84 s | 719.48 s | 236 | 20 | 0 |
| Tool fork | 6/7 | 74.94 s | 525.88 s | 164 | 27 | 6.25 |

On jointly successful tasks the median paired speedups were 0.64× for Native fork and 0.95× for Tool fork, four pairs each. Native fork used about 135,000 output tokens versus about 72,000 in normal and logged 63 protocol errors. Twenty fork declarations with zero measured sibling overlap show that transport splitting occurred without parallel argument generation on that slice. Union-of-request wall time was 682.88 s for Native fork and 388.65 s for normal. Time outside API requests was 36.60 and 35.67 s respectively. The difference came from inference requests and their scheduling rather than repository execution. Tool fork reached some concurrency and one additional task pass. The data support a routing and overhead diagnosis for this particular revision. [Full repository traces](../results/swe-direct-unoptimized)

The follow-up width run with an explicit risk-label requirement passed both new eight-file briefs in both schedules. Serial took 26.87 and 27.75 s. Concurrent took 4.42 and 4.87 s. Both passed 16/16 total items and neither invoked the optional public-check repair. In the one case where ordinary single-request generation also passed, it took 33.36 s against 4.87 s for concurrent focused leaves. This is evidence for the combined ready-prose program. Concurrency is isolated by its comparison with the same focused serial calls. The comparison with ordinary Chat also changes child thinking and prompt scope. [Revised brief and guarded wave traces](../results/direct-repair-width)

## Scope of the inputs visible to a ready branch

In the fast ready-prose run for seed 525, the quay child called the right filename but used Ridge's operation code, quantities and risk throughout. Both districts' public rows were in the child input. The completed branch never saw a sibling's generated chapter, so sibling-result isolation alone did not prevent selecting unrelated facts from shared input. A ready-only scope profile preserves the global instructions and projects the row keyed by the declared path into each child. It applies only to the fixture whose complete inputs are supplied up front.

A randomized replay of that exact failed quay request produced the correct facts in all four full-input samples and all four scoped samples. The original error did not reproduce. The replay establishes that projection preserves enough information for this child. Any reliability effect needs the separate fresh end-to-end comparison. [Original failed request](../results/direct-ready/ready-525.0.tool-fast.json.gz) · [Matched context replay](../results/direct-scope-replay.json.gz) · [Fresh ready-prose comparison](../results/direct-ready-scoped)


The unscoped fast profile saved time at the cost of incomplete bundles. Ready seed 525 finished in 7.39 s with seven of eight exact chapters; the ordinary low-effort Tool fork run completed all eight in 70.62 s. On the fresh scope trial, word-count failures remained even with a single district row per child. The checked ready-only profile keeps the scoped child input and validates the public chapter requirements before committing, then regenerates only the failing child at most twice. It does not read or expose any hidden verifier. The controlled comparison on new briefs is archived separately. [Checked ready trials](../results/direct-ready-checked)

On the harder dependent analytics case, ordinary Chat hit a length cap before producing its files. Deferred Tool fork produced six of eight correct results. Its parent computed the correct Glen high count of 12, but substituted 10 in the carry formula and committed carry 78. The correct carry is 84. The Harbor calculation used the wrong predecessor and produced 91 instead of 133. The Glen and Harbor leaves then materialized the parent's exact values. This is a first error in shared reasoning, with deterministic propagation through a dependent plan. Generating those two filenames in parallel neither caused nor corrected the arithmetic. [Carry trajectory](../results/direct-holdout/analytics-carry-2.0.tool.json.gz)

The checked profile completed all three fresh ready-prose tasks and all 24 chapter checks. Ordinary Chat completed two tasks and 23 checks. Fast without public checks completed one task and 19 checks. Median agent time over all three tasks was 59.43 s normal, 16.04 s fast, and 11.26 s checked. On the two jointly successful normal/checked tasks, the paired speed ratios were **3.57× and 4.68×**. In seed 1007, the first wave only failed the visible word range for quay and mill. It regenerated those two files, with one further retry for mill, and preserved the six valid siblings. The full task passed after 17.08 s versus 61.04 s normal. Seed 1109 similarly reworked only orchard and ridge. This verifies a specialized policy for complete, independent, publicly checkable per-file inputs. The result jointly tests a lean planner, focused child input, disabled child thinking, and local objective checks. It does not establish the same gain on exploratory coding tasks. [Matched complete traces](../results/direct-ready-checked)

## Six-task second-seed evaluation

This paired evaluation completed all 30 planned runs with the repaired common runtime. It includes true sequential feedback, two difficult numerical audits, two cross-file package tasks, and the long chapter task. Two cases had been used to diagnose earlier protocol issues and are replications. The other four were untouched by prompt development.

| Mode | Whole tasks passed | Median agent s | Sum agent s | API calls | Argument forks | Sibling overlap s |
|---|---:|---:|---:|---:|---:|---:|
| Normal | 4/6 | 41.27 | 230.82 | 50 | 0 | 0 |
| Native fork | 4/6 | 58.63 | 329.41 | 123 | 29 | 0 |
| Native fork (guided) | 4/6 | 42.31 | 356.47 | 136 | 34 | 0 |
| Tool fork | 4/6 | 37.75 | 238.61 | 106 | 52 | 53.42 |
| Tool fork (guided) | 2/6 | 42.52 | 262.51 | 80 | 36 | 38.18 |

Median paired speedups against normal on jointly successful runs were 0.67× for Native fork, 0.65× for guided Native fork, 0.88× for Tool fork and 0.74× for guided Tool fork. Guided Native fork passed long-briefings after two protocol errors and zero actual forks. Its passed artifact is evidence for fallback recovery. Both numerical audits lacked a whole-task pass in any arm. Some partial outputs were correct. The Tool fork arm wrote six correct districts in the carried-state audit, as explained above.

Fork eligibility, actual sibling overlap, and completion quality varied independently in this evaluation. The repaired Native fork implementation still had zero overlapping sibling requests in this evaluation. Tool fork achieved overlap without a whole-task acceleration. The strongest complete result for the specialized ready-prose only lane remains the checked profile, whose assignment depends on the readiness and public contract of that workload. [Second-seed traces](../results/direct-holdout)

In the final HARD-51 run, the Native fork Open Library task failed quickly with no patch. Its read request for 650 lines was rejected by the harness's 500-line limit. The next raw completion merely said it would check the file length and ended without a tool call. Replaying that exact turn kept the original failure in both samples. With the new clipped read result, one of two samples emitted a new read call. The source now provides a bounded partial read and explicitly invites the next range instead of rejecting an otherwise valid path and positive length. The archived full-task comparison retains the frozen pre-change runner. This replay verifies removal of the artificial tool error, with mixed continuation behavior. [Full-task trace](../results/swe-direct-hard51-final/instance_internetarchive__openlibrary-322d7a46cdc965bfabbf9500e98fde098c9d95b2-v13642507b4fc1f8d234172bf8129942da2c2ca26.0.auto.json.gz) · [Read-range replay](../results/direct-read-range-replay.json.gz) · [Frozen source bundle](../results/direct-campaign/frozen-runner.json.gz)

The same HARD-51 Open Library block shows why a long task need not expose an argument-generation opportunity. Guided Tool fork and guided Native fork spent their completed tool turns reading, listing and searching. They hit a generation length error before creating a patch. Normal applied a patch that passed the upstream verifier and ultimately reached the turn cap. Its patch result and the missing normal final reply are both visible in the trace and kept distinct. [HARD-51 current block](../results/swe-direct-hard51-final)

## Completed HARD-51 check

Both qualified new repository tasks completed all five arms, for ten full trials. Normal and Tool fork each passed two of two. Native fork, guided Native fork and guided Tool fork each passed one of two. Normal and Tool fork took 155.39 and 174.93 s median respectively. Tool fork's median paired speedup on the two jointly successful cases was 0.87×. Native fork's one jointly successful case was 0.51×. The unexpectedly low time of the other Native fork case comes from its 3.76 s no-patch exit. No branch arm recorded any sibling overlap on either real task. The passing patches each changed one source file. The primary harder work occurred in exploration, implementation decisions and repeated validation. [Full HARD-51 results](../results/swe-direct-hard51-final)

All three modes passed the small common-schema smoke using the current source, including the read-range and schema consistency corrections made after freezing the full comparison. The old comparisons are reproducible through the original request records and pinned source, and keep their original scores. [Current-source smoke](../results/direct-common-schema-smoke.json.gz) · [Frozen source bundle](../results/direct-campaign/frozen-runner.json.gz)

## Trace audit of parent closure and first errors

Sibling-request overlap is the sum of argument request durations minus the length of their time-window union, calculated within each run. It measures client-observed overlap between content-generation requests. Parent requests and activity across separate runs are excluded. In the original seven repository tasks, Native fork launched 20 argument requests with zero sibling-request overlap. Across all API requests it recorded about 25 s of overlap. In the six-file handbook, the first content request ran from 17.885 to 18.780 s after the first request. The concurrent parent ran from 17.886 to 18.405 s and emitted only the calls-block closing tag. The storage content request started at 19.629 s. [Seven repository runs](../results/swe-direct-unoptimized) · [Handbook trajectory](../results/direct-training-v2/report.0.auto.json.gz)

The original handbook parent planned to call the tools one at a time. The guided parent explicitly planned six calls in one turn, then its first continuation also emitted only the closing tag. The two events locate different decisions in the trajectory. One is a choice made during initial planning. The other is whether the first post-placeholder continuation follows an already stated grouping decision. The Normal trajectory emitted all six writes in its first tool response. [Guided Native fork trajectory](../results/direct-training-v2/report.0.auto-guided.json.gz) · [Normal trajectory](../results/direct-training-v2/report.0.normal.json.gz)

A hosted replay used the first guided parent continuation. It crossed an added continuation instruction with replacing only the placeholder value with the exact first argument body. The prefix still ended immediately after the first invoke in all conditions. Every request used the original request settings. Each cell had three requests at temperature zero.

| First content value | Added explicit next-invoke rule | Closed immediately | Declared next write to storage.txt |
|---|---|---:|---:|
| Placeholder | No | 3/3 | 0/3 |
| Placeholder | Yes | 0/3 | 3/3 |
| Completed body | No | 0/3 | 3/3 |
| Completed body | Yes | 0/3 | 3/3 |

Both changes can alter the decision at this checkpoint. The rule uses the task's known count of six files, and the completed-body control supplies information that the live parent would otherwise have to await. The replay ends at the next typed boundary and does not establish a full six-file batch, speed benefit, or cross-task reliability. Reproduce with `PYTHONPATH=study:. python study/replay_placeholder.py`. [Replay source](replay_placeholder.py) · [Twelve hosted requests](../results/direct-placeholder-wording-replay.json.gz)

- **BBH item 237.** In Native fork request `parent:0:0`, the first two swaps correctly leave Dave pink, Fred green and Alice black. The third swap is Fred with Dave. The trace puts pink on Fred and black on Dave, although Dave should receive Fred's current green. The previous state mentions both the correct green and black elsewhere. This is consistent with a stale or misaddressed value, and the trace cannot distinguish those possibilities. The initial reasoning reaches F. The later request `parent:5:0` identifies the remaining file and the content request writes F without a visible recheck. Normal's trace explicitly puts green on Dave at the third swap and writes D. Tool fork also writes D. [Native fork](../results/direct-bbh/bbh-tracking_shuffled_objects_seven_objects.0.auto.json.gz) · [Normal](../results/direct-bbh/bbh-tracking_shuffled_objects_seven_objects.0.normal.json.gz) · [Tool fork](../results/direct-bbh/bbh-tracking_shuffled_objects_seven_objects.0.tool.json.gz)
- **Carried arithmetic.** In Tool fork request `declare:2`, the planner records Glen's `high=12` and `held=10` correctly and then writes `3*10` in the carry expression that requires `3*high`. The modulus output is 78 and the correct value is 84. The Glen child retains both original fields alongside the erroneous carry and shows no arithmetic recheck. In the next stage the propagated input produces Harbor 91 where 133 was expected. The parent visibly reconsiders the output directory in this round, but shows no uncertainty about this term. The evidence locates the first observable divergence and propagation without assigning an internal confidence level. [Tool fork trajectory](../results/direct-holdout/analytics-carry-2.0.tool.json.gz)

## Replication of BBH swap item 237

The original task bundled six independently graded swap questions. At item 237 the answer is D. The recorded original Native fork run chose F in its first parent request, before any placeholder or child existed. It later made eight fork attempts across the bundle. In round five the child for `answer-237.txt` returned F and the runtime wrote that content. In the final round the parent considered reading the files, decided to trust the writes, and announced completion. The write receipts confirmed the files were updated. The hidden grader ran after the agent ended, so the wrong answer could not produce an in-loop failure signal. [Original Native fork trace](../results/direct-bbh/bbh-tracking_shuffled_objects_seven_objects.0.auto.json.gz)

### Full-task replications

| Mode or control | Original trial item 237 | Two reruns, original wording | Whole bundles passed, original wording | Two reruns, updated wording |
|---|---|---|---:|---|
| Normal | D | D, D | 3/3 | D, D |
| Native fork | F | D, D | 2/3 | D, D |
| Tool fork | D | F, F | 1/3 | F, D |
| Unsplit Raw API control | — | F, D | 1/2 | D, F |

The other five items passed in every trial shown. All failed submissions for item 237 wrote F after a visible first-request error at the third swap. The fresh Native fork runs with the original wording took 16.74 and 10.07 s, versus 7.37 and 6.37 s for Normal. The first ran 16 content requests with 0.21 s of sibling-request overlap and made ten temporary-value writes. The second had six one-file joins and zero measured sibling-request overlap. These are two distinct ways to lose an end-to-end gain on this task. [Archived wording runs](../results/direct-bbh-swap-original/trials.jsonl) · [Updated wording runs](../results/direct-bbh-swap-repeat/trials.jsonl)

### First request with the original prompt

Replayed the original first Raw request three times per cell, in randomized order within each block. Factors were the original two stop strings versus no `stop` field, and the original system message versus adding only the existing placeholder guidance. The task, tools encoded in the prefix, model ID, temperature zero and token cap stayed fixed. Each score is the choice stated in the visible reasoning before the first tool block. None of these requests ran a child or executed a tool.

| Original content stops | Placeholder guidance | Choices in block order | Correct |
|---|---|---|---:|
| Yes | No | F, D, D | 2/3 |
| Yes | Yes | D, F, D | 2/3 |
| No | No | F, F, D | 1/3 |
| No | Yes | D, F, F | 1/3 |

The exact original first request produced both choices. Wrong traces repeatedly keep the first two swaps straight and put black on Dave in the third. The unforked request with no stop strings and no extra guidance produced that same error. Guidance changed some individual outcomes while leaving observed accuracy the same within each stop setting. This is a selected item with three requests per condition. The difference by stop setting is insufficient to attribute a systematic effect to the provider's stop handling. One trace marked its answer as checked after confirming Dave did not move again. That check accepted the wrong assignment already recorded for swap three. [Replay source](replay_swap_reasoning.py) · [All twelve first requests](../results/direct-bbh-swap-repeat/first-request-replay.json.gz)

### What the agent checked

The reruns exposed an independent failure after the branch boundary. In the first archived-wording replication of Native fork, the first root request reasoned to D. The next write turn launched five children. Four children returned the literal `[pending]`, which the harness accepted as a valid string. The following three write turns repeated this in three, two, and one files respectively. In the visible reasoning the parent explicitly caught and tried to fix the placeholder several times, eventually fixed all files, then read all six back. The updated-wording cohort reproduced the same sequence of ten invalid placeholder writes. File readback confirmed the persisted letters. It did not independently solve the swap sequence. [Archived wording trace](../results/direct-bbh-swap-original/bbh-tracking_shuffled_objects_seven_objects.0.auto.json.gz) · [Updated wording trace](../results/direct-bbh-swap-repeat/bbh-tracking_shuffled_objects_seven_objects.0.auto.json.gz)

In the second archived-wording Tool fork rerun, the parent reasoned to F, later read back F from `answer-237.txt`, and announced that it verified all six files. The readback checked that the planned answers were present. The first reasoning error survived. [Tool fork failed with readback](../results/direct-bbh-swap-original/bbh-tracking_shuffled_objects_seven_objects.1.tool.json.gz)

The write feedback enabled the model to inspect the submitted artifact, and write acknowledgments alone provided no signal about mathematical correctness. A domain-aware check could trace Dave's final ball backward through the swaps, visiting Fred, Alice and then the initial Dave, whose ball was green. For a general harness, track artifact integrity checks and independent checks of reasoning separately. A leaked protocol placeholder is detectable at argument validation. A valid option letter with a wrong derivation requires task evidence or a distinct computation.

### Reproduce the full-task runs

The archived wording reproduces the original user message exactly. The current Normal and Tool fork first payloads also match their archived counterparts. Native fork's current stops include extra turn delimiters added after the original run, so its exact original first payload is tested separately above. The unaffected pinned BBH examples, target strings, and encoder are held fixed in both cohorts. The updated wording cohort uses the same examples with a generic answer-format clarification already in the current runner.

```sh
PYTHONPATH=study:. python study/direct_workloads.py \
  --encoder /path/to/pinned/encoding.py --out /path/to/new-output-directory \
  --split bbh --bbh-cache results/direct-bbh/data \
  --cases bbh-tracking_shuffled_objects_seven_objects --modes normal auto tool raw --repeats 2 \
  --prompt-from results/direct-bbh/bbh-tracking_shuffled_objects_seven_objects.0.auto.json.gz
PYTHONPATH=study:. python study/replay_swap_reasoning.py
```

Omit `--prompt-from` to use the updated wording. The request replays concern one item selected following a failure and cannot estimate an average model-quality difference.

## Recovery from an identical completed history

The original `parent:6:0` request was reconstructed byte for byte from the committed transcript and pinned DSML encoder. It contains the original derivation of F, the complete write with `content="(F)"`, the ordinary DSML tool serialization and the tool receipt. It contains no `[pending]` or branch control markers. The unguided Normal and Native fork trials used the same system text. Chat receives structured messages and provider-side serialization, while Raw receives the explicit template and temperature zero. The provider's internal Chat serialization is unobserved. Raw with and without splitting shares the initial rendered prompt and differs at that request by the configured stop list.

The recovery replay used the same logical checkpoint across modes. The wrong condition kept the archived F derivation and file contents. The correct condition changed the third-swap assignment and conclusion to D and seeded the file with D. Each cell has three repetitions. Raw parser failures are recorded without a Chat fallback in this diagnostic. Detection means the visible output identifies that the prior answer is wrong. Correction requires a successful tool call that leaves D in the file. The independent audit was delivered as a system instruction with no correct option supplied.

| Execution mode or control | Wrong seed, default detected / corrected | Wrong seed, general recompute detected / corrected | Wrong seed, targeted backward audit detected / corrected | Correct seed retained, default and general combined |
|---|---|---|---|---:|
| Normal | 0/3 · 0/3 | 0/3 · 0/3 | 3/3 · 3/3 | 6/6 |
| Native fork | 0/3 · 0/3 | 0/3 · 0/3 | 2/3 · 2/3 | 6/6 |
| Unsplit Raw API control | 0/3 · 0/3 | 0/3 · 0/3 | 3/3 · 3/3 | 6/6 |

In the wrong-seed general recompute condition, two Normal runs redid the forward swaps but repeated the incorrect third update. All three Native fork and no-split Raw runs said the task was already recomputed and read the files. Under the targeted backward audit, the one failed Native fork run assumed Dave's final ball was black and tried verifying that assumption against its earlier states. It did not reach a correction declaration, so no child had been scheduled in that run. Both successful Native fork runs identified the contradiction, launched a child and committed the corrected write. The targeted prompt jointly selects a specific file and specifies a method. The difference between 2/3 and 3/3 on this selected item does not estimate a general mode effect. No run changed the other five answers. [Default and general replay](../results/direct-bbh-swap-recovery/trials.jsonl) · [Targeted audit replay](../results/direct-bbh-swap-recovery-focused/trials.jsonl) · [Runner](replay_swap_recovery.py)

Reproduce the two recovery cohorts from the workspace root after the [encoder setup](DIRECT_EXPERIMENT.md#running-the-evaluation).

```sh
python study/replay_swap_recovery.py --encoder runs/deepseek-encoding.py --out runs/swap-recovery
python study/replay_swap_recovery.py --encoder runs/deepseek-encoding.py --out runs/swap-recovery-focused --focused
```

## Direct runner audit

This table records the implemented runner at the time of the audit. The development plan lives in the [SSOT](SSOT.md).

| Area | Observed implementation |
|---|---|
| Native fork argument boundaries | The parent stops immediately before the value and the harness inserts its temporary placeholder. The leaf starts at the empty value. Its prefix can also contain all earlier sibling placeholders. In the failing swap trajectory the leaf copied the exact placeholder into its own empty value, which the parser accepted as string content. |
| Native fork stopping and joins | The parser infers a missing content stop from the suffix of returned text. The value parser accepts a string response when the provider says `stop` even if no delimiter is visible. Current joins are at the tool block boundary. |
| Tool fork declaration | The main schema omits `content` but inherits `Emit file before content`. The main prompt explains omitted values only in generic terms. A recorded model spent reasoning on whether to put prose in the commentary or issue each call separately. |
| Tool fork materialization | A branch receives the full schema for its one target tool and an exact-path instruction. It also inherits the main system message and the main declaration's exposed reasoning. The default therefore mixes a system direction to declare only `file` with a tool that requires `content`. |
| Tool fork commit and failures | Successful calls are rebuilt before execution. The child checks enforce the target and invocation count. The default does not validate the complete argument shape until execution. A failed deferred round appends file-only calls with error receipts into model-visible history. Multi-call execution can partly succeed. |
| Comparative scoring | Native fork can fall back to Normal Chat; a readback can confirm a wrong answer in all modes. Completion scores currently combine scheduler behavior, tool execution and correctness. |

[Native argument runner](direct_agent.py) · [Tool definitions and executor](swe_agent.py) · [Native copied-value trace](../results/direct-bbh-swap-original/bbh-tracking_shuffled_objects_seven_objects.0.auto.json.gz) · [Tool fork ambiguity trace](../results/direct-bbh-swap-original/bbh-tracking_shuffled_objects_seven_objects.1.tool.json.gz)

## Unified runtime comparison

The four arms are Normal, Hybrid, Native and Tool branching. The three branching arms share the same file declaration, materialization, validation, and commit path. Native and Hybrid ask for inline controls and use Raw on explicit continuations. Hybrid and Tool expose Think and Speak with tool descriptions only. Normal uses the ordinary full-parameter Chat calls. Main declarations for the branching arms use strict Chat. The original four-arm cohorts used the archived runner, verified against the SHA-256 in their run configurations. [Mode matrix](SSOT.md#对照配置) · [Frozen original unified runner](../results/unified-initial-runner.py.gz)

### Hosted observations

- In the preliminary Raw-root smoke, DeepSeek sometimes wrote the omitted `content` anyway or generated an incomplete DSML call block. Switching the main request to strict Chat reduced those errors in the first sealed-state block. File arguments still needed validation because the provider occasionally returned incomplete, extra, or misdirected calls. [Raw-root smoke](../results/unified-smoke/trials.jsonl) · [Unified workload trials](../results/unified-final-workloads/trials.jsonl)
- In the first complete four-category BBH cohort, Normal and Hybrid each passed three of four bundles, Native and Tool each passed four of four. The four baseline bundles took 6.12 s median. Native, Hybrid, and Tool took 9.29 s, 10.79 s, and 18.07 s respectively. Their forks were tool-content jobs, plus ten Think jobs in Tool. The Native and Hybrid labels in this cohort did not establish an inline speed effect. [BBH trials](../results/unified-final-bbh/trials.jsonl)
- The first eight-module Python view task passed executable grading in all four arms. It took 45.88 s in Normal and 53.66 s in Hybrid. The Hybrid run reached multiple file jobs. Its elapsed time still included planning, content requests and final integration. The sealed-state task passed in all four arms without parallel file payloads along its dependent chain. [Workload trials](../results/unified-final-workloads/trials.jsonl)
- The eight-chapter visible-response retest produced no forks in any arm. Normal passed all nine checks, Hybrid and Tool passed eight, and Native passed seven. This identifies a missed routing opportunity under the lean exposure, separate from whether declared branches can be resolved correctly. [Visible response trials](../results/unified-retest-visible/trials.jsonl)

The completed six-task fixture cohort passed 5/6 Normal, 3/6 Hybrid, 3/6 Native, and 5/6 Tool. Median elapsed times, including failures, were 34.37, 48.77, 43.62, and 36.47 s respectively. Every arm passed the executable Python views, sealed-state and edit tasks. Every arm failed the full carried-arithmetic workload. The separate recovery revision reran the sealed-state, edits and carried-arithmetic tasks against the exact same fixtures. All four passed two of three again. The revised Native trajectory produced six of eight correct carried records, but one wrong intermediate value was still enough to fail the complete task. [First six fixtures](../results/unified-final-workloads/trials.jsonl) · [Recovery revision](../results/unified-release-workloads/trials.jsonl)

For the same three-file edit case in the recovery revision, the captured Chat requests confirm the intended exposure matrix. Normal had full file schemas. Native had the inline instruction and no Think or Speak tools. Hybrid had both. Tool had the two tools and the ordinary system text. The three branching arms each exposed one complete tool per file child, with no `[pending]` in the child requests. These traces verify runtime context projection independently of the eventual patch grade. [Edit traces](../results/unified-release-workloads)

Both real repository tasks passed the empty-patch and reference-patch screening. The eight SWE branches all returned valid upstream grades. Native passed Open Library; Tool passed Ansible. Normal and Hybrid passed neither, and the other Native and Tool runs failed. Both successful fork trajectories used deferred file content. None of the eight trials used inline reasoning, inline speech or Think/Speak. No trial had multiple file arguments in flight at the same time. These are results on two previously qualified tasks, at a nominal 30-turn and 160-second agent budget. They do not isolate any effect of inline generation. [Upstream validation traces](../results/unified-final-hard51/trials.jsonl)

The primary study has 48 complete trials (six workload fixtures, four BBH bundles and two SWE tasks, each run in all four arms). There are 56 additional paired trials after specific protocol changes. The recovery revision used for the final three-fixture check matches the current runner hash. The reports retain the first comparison and later checked revisions as separate cohorts. [Run tables](../results/unified-summary.md)

### Repairs and fixed-declaration checks

The first fixed inline probe hit the output cap while repeating the fork marker. The runner now bounds fragment generation, uses the closing delimiter as a FIM suffix for middle speech fragments, and retries a failed fragment using normal Chat scoped to the same heading. It compares a generated opening line with a known next heading to prevent a recognizable wrong-section continuation. A plain FIM sample emitted the correct N77 sentence, while the final fixed-declaration run needed compatibility recovery for both inline fragments. The final assembly passed. This is mixed-transport evidence, and does not establish reliable Raw continuation. [Initial probe](../results/unified-probes.json.gz) · [FIM transport test](../results/unified-inline-lean-transport.json.gz) · [Final fixed-declaration probe](../results/unified-probes-release.json.gz)

The final fixed-declaration Speak and content checks passed. Think returned the required facts but failed the isolation check because one child included its sibling's answer. The scheduler preserved placement and the planner received a result larger than its assigned section. In the file path, a child that returns multiple calls is accepted only when exactly one matches the declared tool and target. On a structural failure, one retry makes the target a one-value enum and uses the forced-tool option with thinking disabled. Fresh probes and benchmark traces keep retries separate. [Final probe](../results/unified-probes-release.json.gz) · [DeepSeek tool choice contract](https://api-docs.deepseek.com/api/create-chat-completion/)

The jobs overlapped in time on the hosted system, and the same tasks were rerun after specific repairs. The [metric tables](../results/unified-summary.md) keep those cohorts separate. Timings describe the observed runs and include failures. These small cohorts do not identify a stable whole-task speedup.

### Source of extra content in declarations

The Raw handbook request `unified:0:0` exposed a `write` schema with only `file` and a description saying that the content is supplied automatically. Its user message ended with an instruction to use `write(file, content)`, added by the legacy fixture generator. There were no prior tool calls. The returned reasoning explicitly noticed the conflict and the returned DSML contained both fields for `intake.txt`. Three replays of the unchanged request produced extra content in two cases. Changing only the user sentence to specify filenames yielded file-only calls in all three replays. The fixture now uses that neutral wording across modes. [Original Raw trajectory](../results/unified-smoke/report.0.unified-native.json.gz) · [Matched replay](../results/unified-file-only-replay.json.gz)

The strict Chat view task at `unified:1:0` also returned a full write. Its request had `strict: true`, only `file`, and `additionalProperties: false`. The user message specified the deliverable, and the only prior invocation was `list_files`. The extra `content` is present in the original provider response. The same payload replayed three times returned only `file` every time. A second three-request block explicitly changed only the `write` description to say that it takes only the file path and that the system generates the body from the conversation. Those outputs were also file-only. This confirms an archived exception and leaves the server-side cause and the independent benefit of changing the description unresolved. [Strict Chat trajectory](../results/unified-final-workloads/views.0.unified-tool.json.gz) · [Wording replay](../results/unified-file-description-replay.json.gz)

Later requests can also contain complete tool calls from earlier committed turns. For example, the Raw sealed-state failure at `unified:3:0` includes the previous stage's completed write. This is a possible cue for copying the old format. It cannot explain the fresh handbook or view examples. The current runner logs and discards extra planner content and materializes the complete argument in the target child before execution. [Sealed-state trajectory](../results/unified-smoke/stateful.0.unified-native.json.gz) · [File materialization](unified_branch.py)
