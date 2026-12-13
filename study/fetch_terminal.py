"""Fetch the frozen Terminal-Bench task directories without cloning the full corpus."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha1
import json
from pathlib import Path
from time import sleep
from urllib.request import Request, urlopen


REVISION = "4070d6cef56a7d20cb5dc98d5e10ada88a6b9440"
REPO = "harbor-framework/terminal-bench"


def download(url):
    for attempt in range(4):
        try:
            with urlopen(Request(url, headers={"User-Agent": "gentimebranch-research"}), timeout=35) as stream:
                return stream.read()
        except OSError:
            if attempt == 3:
                raise
            sleep(attempt + 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    selected = set(args.tasks.read_text().split())
    tree = json.loads(download(f"https://api.github.com/repos/{REPO}/git/trees/{REVISION}?recursive=1"))
    if tree.get("truncated"):
        raise ValueError("Incomplete Terminal-Bench repository tree")
    entries = []
    for entry in tree["tree"]:
        prefix, _, path = entry["path"].partition("/")
        if prefix == "tasks" and path.split("/", 1)[0] in selected and entry["type"] == "blob":
            entries.append(entry)

    def transfer(entry):
        path = args.out / entry["path"].removeprefix("tasks/")
        def digest(data):
            return sha1(f"blob {len(data)}\0".encode() + data, usedforsecurity=False).hexdigest()
        if path.is_file() and digest(path.read_bytes()) == entry["sha"]:
            return
        data = download(f"https://raw.githubusercontent.com/{REPO}/{REVISION}/{entry['path']}")
        if digest(data) != entry["sha"]:
            raise ValueError(f"Git blob mismatch: {entry['path']}")
        path.parent.mkdir(parents=True, exist_ok=True)
        if entry["mode"] == "120000":
            path.symlink_to(data.decode())
        else:
            path.write_bytes(data)
            path.chmod(0o755 if entry["mode"] == "100755" else 0o644)

    with ThreadPoolExecutor(max_workers=8) as executor:
        list(executor.map(transfer, entries))
    for task in selected:
        if not (args.out / task / "instruction.md").is_file():
            raise ValueError(f"Task not present in the frozen tree: {task}")


if __name__ == "__main__":
    main()
