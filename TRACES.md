# Representative traces from the initial pilot

Each repeat number is zero-based. The linked archives contain the original request bodies, generated data and timing. The descriptions below use the recorded order and values.

| Archive and trial | What happened |
|---|---|
| [Bundled software](results/bundled.jsonl.gz), repeat 0, parallel | Planned six files. The completion order was `stats.py`, `main.py`, `render.py`, `normalize.py`, `ledger.py`, `ingest.py`. The commit order was `normalize.py`, `ingest.py`, `ledger.py`, `stats.py`, `render.py`, `main.py`. All seven test groups passed on the first attempt in 7.38 s. |
| [Bundled software](results/bundled.jsonl.gz), repeat 1, isolated | The first acceptance run hit `AttributeError: 'dict' object has no attribute 'add'` in the ledger. The repair request got the current files and exact test output. Final validation passed, with 33.30 s elapsed. |
| [Bundled handbook](results/bundled.jsonl.gz), repeat 0, parallel | Six isolated sections arrived in 7.10 s total. The storage and returns sections failed their literal acceptance checks. The parallel run was quick to return, while its joined output still missed requirements. |
| [Optional handbook](results/compat.jsonl.gz), repeat 0, parallel | The model wrote six full sections in its planner turn. The join recorded an empty target list. It took 20.47 s and missed the storage and outreach checks. No branch was launched. |
| [Runtime dependency](results/dependency.jsonl.gz), repeat 0, premature | The three branch requests lacked the manifest result. At least one returned no submission tool call, and no validation receipt was issued. All three gated parallel trials passed. |
| [Original hosted visible](results/native.jsonl.gz), repeat 0, parallel | Three branches closed, and the root regenerated from the expanded prefix. The closing paragraph used “incident in the log” instead of the required adjacent term “incident log,” and the strict checker failed it. |
| [Original hosted reasoning](results/native.jsonl.gz), repeat 0, parallel | A quoted example in the planning stream triggered a fork at 0.99 s and a join at 1.05 s. The post-join reasoning continued quoting controls and eventually hit the generation cap. The original SSE records retain the discarded text. |
| [Focused hosted text](results/native-focused.jsonl.gz), repeat 0, serial | The parent opened four forks and sent a joined transcript to the final request. The model repeated three IDs in a made-up `join_ids` call and failed the exact readback. |
| [Local typed arguments](results/local-tool.jsonl.gz), repeat 0, parallel | llama.cpp identified the exact boundary it had removed. The parent continued with `null` in the pending slot. The joined result contained a typed edit list replacing `Closed` with `Open` and a write string with quotes and a newline. |

Render the successful software commit or check the reversible edit representation with these commands.

```sh
python reconstruct.py results/bundled.jsonl.gz software parallel 0
python reconstruct.py results/bundled.jsonl.gz edits parallel 0 --fold
```
