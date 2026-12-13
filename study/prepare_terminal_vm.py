"""Append the filesystem driver and boot entry to the Alpine verifier initramfs."""
import argparse
import gzip
from pathlib import Path


BOOT = b"""#!/bin/busybox sh
/bin/busybox mkdir -p /dev /guest
/bin/busybox mount -t devtmpfs devtmpfs /dev
/bin/busybox modprobe virtio_blk
for module in crc16 mbcache jbd2 ext4; do
    /bin/busybox insmod /gentime-$module.ko || exit 1
done
/bin/busybox mount -t ext4 -o rw /dev/vda /guest || exit 1
exec /bin/busybox switch_root /guest /benchmark-init
"""


def archive_entry(name, data, mode, inode):
    name = name.encode() + b"\0"
    fields = (inode, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(name), 0)
    header = b"070701" + "".join(f"{value:08x}" for value in fields).encode()
    return header + name + bytes((-(len(header) + len(name))) % 4) + data + bytes(-len(data) % 4)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    args = parser.parse_args()
    base = args.bundle
    suffix = archive_entry("gentime-boot", BOOT, 0o100755, 1)
    for index, name in enumerate(("crc16", "mbcache", "jbd2", "ext4"), 2):
        module, = (base / "alpine-modules").rglob(f"{name}.ko")
        suffix += archive_entry(f"gentime-{name}.ko", module.read_bytes(), 0o100644, index)
    suffix += archive_entry("TRAILER!!!", b"", 0, 0)
    original = (base / "initramfs-virt").read_bytes()
    (base / "verifier-initramfs").write_bytes(original + gzip.compress(suffix, mtime=0))


if __name__ == "__main__":
    main()
