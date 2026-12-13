"""Run an unchanged separate verifier with real Linux UID isolation in QEMU."""
import os
from pathlib import Path
import shlex
import shutil
import subprocess
from tempfile import TemporaryDirectory
from time import perf_counter


def run_vm(environment, task, bundle, timeout):
    start = perf_counter()
    temp_parent = environment.workspace.parent
    bundle = bundle.resolve()
    with TemporaryDirectory(dir=temp_parent) as temp:
        staging = Path(temp)
        root = staging / "root"
        subprocess.run(["cp", "-a", "--reflink=auto", str(environment.root), str(root)], check=True)
        for mount, content in environment.writable.items():
            dest = root / mount.lstrip("/")
            shutil.rmtree(dest, ignore_errors=True)
            shutil.copytree(content, dest, symlinks=True)
        for name in ("dev", "proc", "sys", "run", "tmp", "logs/verifier"):
            (root / name).mkdir(parents=True, exist_ok=True)
        (root / "tmp").chmod(0o1777)
        (root / "logs").chmod(0o755)
        shutil.copytree(task / "tests", root / "tests", dirs_exist_ok=True, symlinks=True)
        cwd = environment.image.get("WorkingDir") or "/"
        variables = [f"export {shlex.quote(entry)}" for entry in environment.image.get("Env", [])]
        init = root / "benchmark-init"
        init.write_text("#!/bin/sh\n"
                        "export PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin\n"
                        "mount -t proc proc /proc\nmount -t devtmpfs devtmpfs /dev\n"
                        "mount -t sysfs sysfs /sys\nmount -t tmpfs -o mode=0755 tmpfs /run\n"
                        "chown 0:0 /logs /logs/verifier /tests /app\n"
                        "[ ! -d /output ] || chown 0:0 /output\n"
                        "export HOME=/root LITELLM_LOCAL_MODEL_COST_MAP=True\n"
                        + "\n".join(variables) + "\n"
                        + f"cd {shlex.quote(cwd)}\n"
                        "bash /tests/test.sh\n"
                        "echo $? > /logs/verifier-exit-code\nsync\n"
                        "python3 -c 'import ctypes; ctypes.CDLL(None).reboot(0x4321fedc)'\n"
                        "exec sh -c 'echo o > /proc/sysrq-trigger'\n")
        init.chmod(0o755)
        disk = staging / "verifier.ext4"
        used = int(subprocess.check_output(["du", "-sm", str(root)]).split()[0])
        disk_size = max(1024, 2 * used + 256)
        with disk.open("wb") as stream:
            stream.truncate(disk_size * 1024**2)
        subprocess.run(["mkfs.ext4", "-q", "-F", "-d", str(root), str(disk)], check=True)
        qemu = bundle / "qemu"
        console = staging / "console.log"
        argv = [str(qemu / "usr/bin/qemu-system-x86_64"), "-L", str(qemu / "usr/share/qemu"),
                "-bios", str(qemu / "usr/share/seabios/bios-256k.bin"),
                "-machine", "pc,accel=tcg",
                "-cpu", "qemu64", "-smp", "1", "-m", "2048",
                "-display", "none", "-serial", f"file:{console}", "-monitor", "none",
                "-vga", "none", "-nic", "none", "-no-reboot",
                "-kernel", str(bundle / "vmlinuz-virt"), "-initrd", str(bundle / "verifier-initramfs"), "-append",
                "console=ttyS0,115200 rdinit=/gentime-boot quiet panic=1",
                "-drive", f"file={disk},id=verifier,if=none,format=raw",
                "-device", "virtio-blk-pci,drive=verifier"]
        library = qemu / "usr/lib/x86_64-linux-gnu"
        try:
            proc = subprocess.run(argv, capture_output=True, timeout=timeout + 35,
                                  env=os.environ | {"LD_LIBRARY_PATH": str(library)})
            result = dict(code=proc.returncode, stdout=proc.stdout.decode(errors="replace"),
                          stderr=proc.stderr.decode(errors="replace"), seconds=perf_counter() - start)
        except subprocess.TimeoutExpired as exc:
            result = dict(code=124, stdout=(exc.stdout or b"").decode(errors="replace"),
                          stderr=(exc.stderr or b"").decode(errors="replace"),
                          seconds=perf_counter() - start, timed_out=True)
        if console.is_file():
            result["stdout"] += console.read_text(errors="replace")
        subprocess.run(["debugfs", "-R", f"rdump /logs {environment.logs}", str(disk)],
                       capture_output=True, check=True)
        extracted = environment.logs / "logs"
        exit_file = extracted / "verifier-exit-code"
        if exit_file.is_file():
            result["code"] = int(exit_file.read_text().strip())
        else:
            result["boot_incomplete"] = True
        if (extracted / "verifier").is_dir():
            shutil.copytree(extracted / "verifier", environment.logs / "verifier", dirs_exist_ok=True)
        return result
