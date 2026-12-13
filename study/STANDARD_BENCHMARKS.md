# Reproduce the standard benchmark campaign

The [SSOT](SSOT.md) defines the four modes, the shared structured tools and the acceptance gate. The commands below use the upstream task text and verifier. The [historical trajectory audit](../results/formal-summary.md) records the earlier Bash-enabled runs and their tool-routing effects.

## Setup

Use Python 3.11+, Bubblewrap on Linux and DeepSeek authentication as described in the [README](../README.md#environment-and-initial-pilot). Download and verify the [pinned DeepSeek encoder](DIRECT_EXPERIMENT.md#running-the-evaluation). The runs in this campaign used `deepseek-flash` with `reasoning_effort=low` through Chat. Inline expansions may use the pinned template and prefix completion. [DeepSeek model configuration](https://api-docs.deepseek.com/guides/thinking_mode/)

Set the paths below to new output directories. All commands are run from the project root.

```sh
export PYTHONPATH=study:.
python -m unittest -q test_harness
python -m unittest discover -s study -p 'test_*.py' -q
python study/probe_unified.py --encoder "$encoder" --out "$runs/protocol.json.gz"
python study/probe_prefix.py --probe "$runs/protocol.json.gz" --encoder "$encoder" \
  --out "$runs/prefix-transports.json.gz"
python study/run_standard.py --suite reasoning --tasks-root results/direct-bbh/data \
  --encoder "$encoder" --out "$runs/reasoning" --workers 4 --repeats 3
```

## SWE-bench Pro V2

Use revision `66f92766bba642462d4bbe5479e83f91f9211862`. `fetch_image.sh` prepares each published image with Crane. On hosts where registry downloads fail, `--host-fallback` can select an adapted source checkout and virtual environment by task ID. The format is `{"TASK_ID": {"source": "/absolute/source/path", "host_python": "/absolute/venv/path"}}`. The [campaign mapping](../results/formal-swe/environment-paths.json) records the local paths used. Environment dependency lists and source-fetch scripts are under [study](.). The launcher grades the untouched workspace and the official gold patch in separate clean copies before enrolling a task.

```sh
python study/run_standard.py --suite swe --tasks-root "$swe/v2/tasks" \
  --tasks study/formal-swe-tasks.txt --images "$swe_images" --host-fallback "$host_fallback" \
  --encoder "$encoder" --out "$runs/swe" --workers 8 --max-tasks 12 --turns 36 --seconds 160
```

Reproduce the declaration wording probe with
`python study/replay_declarations.py results/formal-swe --out "$runs/declaration-replay.json.gz"`.

These settings impose this study's agent budget. An applied patch accepted at the budget limit counts as a functional pass and the termination status remains visible. Each launched request may finish before the runner checks the wall limit again. The default per-turn output cap is 10,000 tokens. `GENTIME_TURN_MAX_TOKENS` overrides it and is recorded by the runner. This sample measures the local experimental harness. [Upstream SWE-bench Pro V2](https://github.com/scaleapi/SWE-bench_Pro-os/tree/66f92766bba642462d4bbe5479e83f91f9211862/v2)

## Terminal-Bench 4.1

`fetch_terminal.py` downloads selected task files and verifies Git blob hashes. `prepare_terminal.py` builds the agent and separate verifier images from their pinned bases on Linux with Crane. It supports the Dockerfile instructions used by the selected tasks. Preserve the declared artifact transfer and independent verifier. The QEMU option gives upstream verifiers a Linux VM that supports real unprivileged UIDs. It expects an extracted `qemu/usr` tree containing the QEMU executable, shared libraries and firmware, with `vmlinuz-virt` and `verifier-initramfs` in the bundle. The campaign uses Alpine 3.22's virt kernel and initramfs. Extract `crc16.ko`, `mbcache.ko`, `jbd2.ko` and `ext4.ko` from the matching modloop under `alpine-modules/` in the bundle, then run `python study/prepare_terminal_vm.py "$vm"`. The guest runs offline. For the Music Harmony oracle, preinstall `music21==7.3.3` in the agent image because the upstream oracle normally fetches it itself.

```sh
python study/fetch_terminal.py --tasks study/formal-terminal-tasks.txt --out "$terminal_tasks"
python study/prepare_terminal.py --tasks-root "$terminal_tasks" \
  --tasks study/formal-terminal-tasks.txt --out "$terminal_images"
mkdir -p "$runs/terminal"
seed=41025
while IFS= read -r task; do
  seed=$((seed + 1))
  case "$task" in
    cargo-flight-dispatch|production-planning|session-window-debug|sound-change-cascade) ;;
    *) continue ;;
  esac
  task_list=$(mktemp)
  printf '%s\n' "$task" > "$task_list"
  vm_args=(--terminal-vm "$vm")
  case "$task" in
    production-planning|sound-change-cascade) vm_args=() ;;
  esac
  python study/run_standard.py --suite terminal --tasks-root "$terminal_tasks" \
    --tasks "$task_list" --images "$terminal_images" "${vm_args[@]}" \
    --encoder "$encoder" --out "$runs/terminal/$task" --workers 1 \
    --seed "$seed" --turns 36 --seconds 160 &
done < study/formal-terminal-tasks.txt
wait
```

The per-task processes let short qualification checks proceed independently of long ones. Each starts with the same grading gate and runs one mode at a time for its task. Artifact-only verifiers use Bubblewrap. Verifiers that start unprivileged workers use the VM. The structured-tool cohort covers four tasks that can deliver text files. The Music Harmony task requires a compressed binary artifact.

[Terminal-Bench 4.1 pinned source](https://github.com/harbor-framework/terminal-bench/tree/4070d6cef56a7d20cb5dc98d5e10ada88a6b9440)

## Compare

```sh
python study/formal_summary.py "$runs/reasoning" "$runs/swe" "$runs/terminal" --details "$runs/metrics.json"
```

Each output directory records harness hashes, frozen order, task text hashes, per-arm outcome, and original requests and responses. Workspace suites additionally record qualification evidence and independent verifier receipts. Timing includes agent calls and its local tools. Verifier time is separate. Maximum context is the largest provider-reported input per request. Total cache hits and usage are measured. Cost is a token-based estimate using the public off-peak and peak rates. [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/)
