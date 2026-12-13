"""Prepare the pinned Terminal-Bench recipes used by the rootless study."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
from tempfile import TemporaryDirectory
from threading import Lock


def run(argv, **kwargs):
    return subprocess.run(argv, check=True, **kwargs)


class Builder:
    def __init__(self, crane, out):
        self.crane = crane
        self.out = out
        self.locks = {}
        self.guard = Lock()

    def base(self, ref):
        digest = ref.split("@sha256:", 1)[1]
        if not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise ValueError(f"Unpinned base image {ref}")
        target = self.out / "base" / digest
        with self.guard:
            lock = self.locks.setdefault(digest, Lock())
        with lock:
            if not (target / "image.json").exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                with TemporaryDirectory(dir=target.parent) as temp:
                    stage = Path(temp) / "image"
                    stage.mkdir()
                    (stage / "root").mkdir()
                    image = run([self.crane, "config", "--platform=linux/amd64", ref],
                                capture_output=True).stdout
                    archive = Path(temp) / "image.tar"
                    run([self.crane, "export", "--platform=linux/amd64", ref, str(archive)])
                    run(["tar", "--extract", "--file", str(archive), "--directory", str(stage / "root"),
                         "--no-same-owner"])
                    (stage / "image.json").write_bytes(image)
                    stage.rename(target)
        return target

    def build(self, recipe, target):
        if (target / "image.ref").exists():
            return
        source = recipe.parent
        digest = sha256(recipe.read_bytes()).hexdigest()
        lines = [line.strip() for line in recipe.read_text().replace("\\\n", "").splitlines()
                 if line.strip() and not line.lstrip().startswith("#")]
        instruction, base_ref = lines.pop(0).split(None, 1)
        if instruction != "FROM":
            raise ValueError(f"Expected single-stage recipe in {recipe}")
        base = self.base(base_ref)
        config = json.loads((base / "image.json").read_text())["config"]
        variables = dict(item.split("=", 1) for item in config.get("Env", []) if "=" in item)
        cwd = Path(config.get("WorkingDir") or "/")
        shell = config.get("Shell") or ["/bin/sh", "-c"]
        with TemporaryDirectory(dir=self.out) as temp:
            stage = Path(temp) / "image"
            stage.mkdir()
            root = stage / "root"
            run(["cp", "-a", "--reflink=auto", str(base / "root"), str(root)])
            apt = root / "etc/apt/apt.conf.d"
            if apt.is_dir():
                # The build namespace maps a single host UID, so apt cannot switch to _apt.
                (apt / "99-rootless-builder").write_text(
                    'APT::Sandbox::User "root";\nAcquire::https::CaInfo "/host-ca.pem";\n')
                for sources in (root / "etc/apt").glob("sources*/*"):
                    if sources.is_file() and not sources.is_symlink():
                        original = sources.read_text()
                        sources.write_text(original.replace("http://", "https://"))
            # Package maintainer scripts may reset PATH. Restore the binaries before grading.
            replaced = []
            for name, unmapped_path in (("chgrp", "/usr/bin/ssh-agent"),
                                        ("chown", "/usr/local/share/fonts")):
                binary = root / "usr/bin" / name
                if binary.is_file():
                    original = binary.with_suffix(".rootless-original")
                    binary.rename(original)
                    binary.write_text('#!/bin/sh\nfor argument do last=$argument; done\n'
                                      f'if [ "$last" = {unmapped_path} ]; then exit 0; fi\n'
                                      f'exec /usr/bin/{original.name} "$@"\n')
                    binary.chmod(0o755)
                    replaced.append((binary, original))
            for line in lines:
                command, value = line.split(None, 1)
                if command == "WORKDIR":
                    cwd /= value
                    (root / str(cwd).lstrip("/")).mkdir(parents=True, exist_ok=True)
                elif command == "ENV":
                    for entry in shlex.split(value):
                        name, raw_value = entry.split("=", 1)
                        variables[name] = re.sub(r"\$\{(\w+)\}", lambda m: variables[m[1]], raw_value)
                elif command == "CMD":
                    config["Cmd"] = json.loads(value)
                elif command == "SHELL":
                    shell = json.loads(value)
                elif command == "COPY":
                    files = shlex.split(value)
                    origin = source
                    if files[0].startswith("--from="):
                        origin = self.base(files.pop(0).split("=", 1)[1]) / "root"
                    destination = files.pop()
                    dest = root / str(cwd / destination).lstrip("/")
                    directory = destination.endswith("/") or len(files) > 1 or dest.is_dir()
                    for value in files:
                        original = origin / value.lstrip("/")
                        if not original.resolve().is_relative_to(origin.resolve()):
                            raise ValueError(f"COPY source outside context in {recipe}: {value}")
                        if original.is_dir():
                            shutil.copytree(original, dest, dirs_exist_ok=True, symlinks=True)
                        else:
                            output = dest / original.name if directory else dest
                            output.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(original, output, follow_symlinks=False)
                elif command == "RUN":
                    argv = ["bwrap", "--unshare-all", "--share-net", "--die-with-parent",
                            "--clearenv", "--uid", "0", "--gid", "0", "--bind", str(root), "/",
                            "--ro-bind", "/etc/resolv.conf", "/etc/resolv.conf",
                            "--ro-bind", "/etc/ssl/certs/ca-certificates.crt", "/host-ca.pem",
                            "--proc", "/proc", "--dev", "/dev", "--chdir", str(cwd), "--setenv", "HOME", "/root"]
                    argv += ["--setenv", "SSL_CERT_FILE", "/host-ca.pem", "--setenv", "UV_NATIVE_TLS", "true"]
                    for key, entry in variables.items():
                        argv.extend(("--setenv", key, entry))
                    run([*argv, "--", *shell, value], timeout=600)
                else:
                    raise ValueError(f"Unsupported Dockerfile instruction in {recipe}: {command}")
            config["Env"] = [f"{key}={value}" for key, value in variables.items()]
            config["WorkingDir"] = str(cwd)
            for binary, original in replaced:
                original.replace(binary)
            for mount_point in ("app", "logs", "solution", "tests"):
                (root / mount_point).mkdir(exist_ok=True)
            (stage / "image.json").write_text(json.dumps({"config": config}))
            (stage / "image.ref").write_text(f"{base_ref}\nDockerfile sha256:{digest}\n")
            stage.rename(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tasks-root", required=True, type=Path)
    parser.add_argument("--tasks", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--crane", default="crane")
    parser.add_argument("--workers", default=4, type=int)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    builder = Builder(args.crane, args.out)
    def build_task(name):
        task = args.tasks_root / name
        for directory, suffix in (("environment", ""), ("tests", "-verifier")):
            try:
                builder.build(task / directory / "Dockerfile", args.out / (name + suffix))
                print(f"prepared {name}{suffix}", flush=True)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                print(f"unavailable {name}{suffix}: {exc}", flush=True)
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        list(executor.map(build_task, args.tasks.read_text().split()))


if __name__ == "__main__":
    main()
