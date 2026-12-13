# Generation-time branching

<img src="docs/branch.png" width="76" alt="Three generation paths joining into one">

An experimental Python harness for continuing one language model's generation along several short paths. It gives each continuation the relevant shared prefix, keeps sibling outputs isolated, and commits the joined result in declaration order. The experiments ask when independent file writes, response sections, and reasoning segments can shorten the generation critical path while preserving quality.

## Try it offline

On Linux or macOS with Python 3.10+, clone the repository and run the deterministic example. It needs no model, credentials, or Python dependencies.

```sh
git clone https://github.com/ZisIsNotZis/gentimebranch.git
cd gentimebranch
PYTHONPATH=study:. python examples/offline.py
```

The example sends scripted provider output through the native tool branching implementation. It reconstructs two ordinary write calls and compares serial and parallel schedules at 200 tokens per second per continuation. It prints the calls without writing the files.

![Terminal output from the offline branching example](docs/offline.png)

Run the offline tests and qualify the file evaluator locally:

```sh
python -m unittest discover
PYTHONPATH=study:. python -m unittest discover -s study
PYTHONPATH=study:. python study/short_branch_wave24.py
```

## What the experiments found

| Qwen comparison | Quality | Efficiency |
|---|---|---|
| Independent file holdout, eight tasks | Lossless native branching passed 8/8 after evaluator revision. The ordinary baseline passed 6/8. | Median logical speedup was 1.24× across six jointly passing tasks. Estimated uncached API cost was $0.00877 for native branching and $0.00568 for the baseline. |
| Same-prefix scheduling control | Concurrent and serial continuations both passed 8/8. | Two of three multi-file wins depended on overlap. Median wall time was 8.78 s with concurrency, 8.53 s with same-prefix serial execution, and 5.67 s with the ordinary baseline. |
| Dependent reply synthesis, independent replication | The candidate lost one ordinary-mode pass across four tasks. | Median logical speedup was 1.43× across three jointly passing tasks. |

Logical time uses actual generated token counts and the request dependency graph at 200 tokens per second per continuation. Wall time includes the measured runtime overhead. Keep ordinary generation as the default. The strongest result is for already scoped, independent file changes.

[Research SSOT and evidence](study/SSOT.md) · [Earlier DeepSeek pilot](REPORT.md) · [Hosted benchmark runbook](study/STANDARD_BENCHMARKS.md)

## Source and reproduction

- [Native tool continuations](study/qwen_turn_fork.py) implement forking at tool content boundaries and reconstructing ordinary tool calls.
- [Unified harness](study/unified_branch.py) implements inline branches and tool-based continuations.
- [Qwen adapter](study/qwen_provider.py) supplies provider controls, endpoint selection and the logical clock. Native experiments require a compatible server exposing completion, template rendering and tokenization. The public default targets localhost. See the [research SSOT](study/SSOT.md) for configuration.
- [File holdout evaluator](study/short_branch_wave24.py) contains the cases and executable scoring checks. Selected results are included alongside researcher notes. References to private raw captures and unbundled upstream benchmark assets require the original study environment or a fresh live run.

Run the offline path first. Live benchmark runners can execute generated artifacts against isolated workspaces, require additional system tooling and use inference resources. Follow the applicable runbook.

[Contributing](CONTRIBUTING.md) · [Report an issue](https://github.com/ZisIsNotZis/gentimebranch/issues/new) · [MIT license](LICENSE)
