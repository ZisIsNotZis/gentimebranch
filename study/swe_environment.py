"""Run benchmark workspaces and verifiers in fresh rootless sandboxes."""
from contextlib import contextmanager
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter
import tomllib


class Environment:
    def __init__(self, base, temporary, *, host_python=None, source=None, terminal=False):
        self.base = base
        self.host_python = host_python
        self.image = json.loads((base / "image.json").read_text())["config"] if source is None else {}
        self.root = base / "root"
        image_cwd = self.image.get("WorkingDir")
        # A separate verifier may start elsewhere but still receives artifacts in /app.
        self.cwd = image_cwd if image_cwd and not terminal else "/app"
        self.workspace = Path(temporary) / "workspace"
        project = source or self.root / self.cwd.lstrip("/")
        if project.is_dir():
            shutil.copytree(project, self.workspace, symlinks=True)
        else:
            self.workspace.mkdir()
        self.logs = Path(temporary) / "logs"
        self.logs.mkdir()
        self.writable = {self.cwd: self.workspace}
        self.terminal = terminal
        if terminal and (self.root / "output").is_dir():
            self.writable["/output"] = Path(temporary) / "output"
            shutil.copytree(self.root / "output", self.writable["/output"], symlinks=True)

    def run_argv(self, argv, *, time_limit=90, tests=None, solution=None, stdin=None, cwd=None):
        args = ["bwrap", "--unshare-all", "--die-with-parent", "--clearenv", "--new-session"]
        vars = {"HOME": "/tmp", "GIT_CONFIG_NOSYSTEM": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        if self.host_python is None:
            args += ["--ro-bind", str(self.root), "/"]
            vars.update(item.split("=", 1) for item in self.image.get("Env", []) if "=" in item)
            if self.terminal:
                args += ["--uid", "0", "--gid", "0"]
                vars["HOME"] = "/root"
        else:
            executable = self.host_python / "bin" / "python"
            runtime = executable.resolve().parent.parent
            alias = executable.readlink().parent.parent if executable.is_symlink() else runtime
            args += ["--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin",
                     "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64",
                     "--ro-bind", str(self.host_python), str(self.host_python),
                     "--ro-bind", str(runtime), str(runtime)]
            if alias.is_absolute() and alias != runtime:
                args += ["--symlink", str(runtime), str(alias)]
            vars.update(PATH=f"{self.host_python}/bin:/usr/bin", VIRTUAL_ENV=str(self.host_python),
                        PYTHONPATH="/app/lib:/app", LANG="C.UTF-8")
            if self.host_python.name == "ansible":
                # Preserve source-relative pytest node IDs expected by the official parser.
                vars["PYTEST_ADDOPTS"] = "--rootdir=/app"
        args += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp"]
        for mount, host in self.writable.items():
            args += ["--bind", str(host), mount]
        args += ["--chdir", cwd or self.cwd]
        if tests is not None:
            args += ["--ro-bind", str(tests), "/tests", "--bind", str(self.logs), "/logs"]
        if solution is not None:
            args += ["--ro-bind", str(solution), "/solution"]
        for key, value in vars.items():
            args += ["--setenv", key, value]
        start = perf_counter()
        try:
            proc = subprocess.run(args + ["--", *argv], input=stdin,
                                  capture_output=True, timeout=time_limit)
        except subprocess.TimeoutExpired as exc:
            return dict(code=124, stdout=decode(exc.stdout), stderr=decode(exc.stderr),
                        seconds=perf_counter() - start, timed_out=True)
        return dict(code=proc.returncode, stdout=decode(proc.stdout), stderr=decode(proc.stderr),
                    seconds=perf_counter() - start)

    def snapshot(self):
        added = self.run_argv(["git", "add", "-A"])
        if added["code"]:
            return added
        return self.run_argv(["git", "diff", "--cached", "--binary", "--no-ext-diff"])

    def grade(self, task, patch, *, terminal=False, virtual_machine=None):
        if patch:
            applied = self.run_argv(["git", "apply", "--whitespace=nowarn", "-"], stdin=patch.encode())
            if applied["code"]:
                return dict(valid=False, applied=applied)
        (self.logs / "verifier").mkdir(exist_ok=True)
        timeout = 600
        cwd = self.cwd
        if terminal:
            timeout = terminal_config(task)["verifier"]["timeout_sec"]
            cwd = self.image.get("WorkingDir") or "/"
        if virtual_machine is None:
            result = self.run_argv(["bash", "/tests/test.sh"], time_limit=timeout, tests=task / "tests", cwd=cwd)
        else:
            from terminal_vm import run_vm
            result = run_vm(self, task, virtual_machine, timeout)
        evidence = self.logs / "verifier"
        files = {record.name: record.read_text(errors="replace") for record in evidence.iterdir()
                 if record.is_file()} if evidence.exists() else {}
        reward = files.get("reward.txt", "").strip()
        if terminal and reward in {"0.0", "1.0"}:
            reward = reward[0]
        valid = reward in {"0", "1"} and not (result.get("timed_out") or result.get("boot_incomplete")
                                             or "worker-setup-error" in files)
        return dict(valid=bool(valid), success=bool(valid and reward == "1"),
                    verifier=result, reward=reward, logs=files)


def decode(value):
    return (value or b"").decode("utf-8", errors="replace")


@contextmanager
def sandbox(base, *, host_python=None, source=None, terminal=False):
    with TemporaryDirectory(prefix="swe-", dir=base.parent) as temp:
        yield Environment(base, temp, host_python=host_python, source=source, terminal=terminal)


def terminal_config(task):
    return tomllib.loads((task / "task.toml").read_text())


def terminal_artifact(environment, path):
    for mount, directory in environment.writable.items():
        if path.is_relative_to(mount):
            artifact = directory / path.relative_to(mount)
            if artifact.resolve() == artifact:
                return artifact
    raise ValueError(f"Unsupported or unsafe artifact path: {path}")


def transfer_artifact(source, destination):
    if source.is_symlink():
        return
    if destination.is_symlink():
        raise ValueError(f"Artifact would overwrite a verifier symlink: {destination.name}")
    if source.is_dir():
        destination.mkdir(parents=True, exist_ok=True)
        for child in source.iterdir():
            transfer_artifact(child, destination / child.name)
    elif source.is_file():
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)


def verify_terminal(task, working, base, *, virtual_machine=None):
    config = terminal_config(task)
    if config["verifier"]["environment_mode"] != "separate":
        raise ValueError("This runner expects a separate Terminal-Bench verifier")
    with sandbox(base, terminal=True) as verifier:
        for declared in config["artifacts"]:
            path = Path(declared)
            artifact = terminal_artifact(working, path)
            destination = terminal_artifact(verifier, path)
            transfer_artifact(artifact, destination)
        return verifier.grade(task, "", terminal=True, virtual_machine=virtual_machine)
