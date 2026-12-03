#!/bin/python3

import os
import stat
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from time import sleep

from pm_table import read_pm_snapshot
from processor import read_codename

FS_PATH = "/sys/kernel/ryzen_smu_drv/"
VER_PATH = FS_PATH + "version"
PM_PATH = FS_PATH + "pm_table"
PMV_PATH = FS_PATH + "pm_table_version"
CN_PATH = FS_PATH + "codename"


def is_root():
    return os.getenv("SUDO_USER") is not None or os.geteuid() == 0


def driver_loaded():
    return os.path.isfile(VER_PATH)


def pm_table_supported():
    return os.path.isfile(PM_PATH)


def read_file32(file):
    try:
        with open(file, "rb") as fp:
            result = fp.read(4)
            result = struct.unpack("<I", result)[0]
            fp.close()
    except:
        return False

    return result


def dump(prefix, codename, version, idx):
    model = codename.replace(" ", "_").lower()
    target = Path("pm_dumps") / f"{prefix}_{model}_{version:08x}_{idx}.bin"
    try:
        sample = read_pm_snapshot(PM_PATH)
        if not sample:
            raise OSError("the driver returned an empty PM table")
        target.parent.mkdir(exist_ok=True)
        print(f"Writing file: ./{target} ...")
        # Stage next to the destination even when the capture name is a symlink.
        destination = Path(os.path.realpath(target))
        try:
            previous = destination.stat()
        except FileNotFoundError:
            previous = None
        if previous is not None and not stat.S_ISREG(previous.st_mode):
            destination.write_bytes(sample)
            return
        with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
            staged = Path(tmp) / "sample"
            staged.write_bytes(sample)
            if previous is not None:
                if os.geteuid() == 0:
                    os.chown(staged, previous.st_uid, previous.st_gid)
                staged.chmod(previous.st_mode & 0o777)
            staged.replace(destination)
    except OSError as error:
        print(f"Failed to save {target}: {error}", file=sys.stderr)
        raise SystemExit(5) from error


def findBenchPath():
    SEARCH_PATHS = ["/bin/", "/usr/bin/", "/sbin/", "/usr/sbin/"]
    PROGRAM_LIST = ["pigz", "gzip"]
    pathName = False
    program = False

    for SP in SEARCH_PATHS:
        for PG in PROGRAM_LIST:
            PATH = SP + PG

            if os.path.isfile(PATH):
                pathName = PATH
                program = PG
                break

        if pathName != False:
            break

    if program == False:
        print(
            "Unable to find either gzip or pigz installed on the system for stress testing. Please install one of them."
        )
        exit(6)

    return program, pathName


def dumperPreInit():
    if is_root() == False:
        print("Script must be run as root.")
        exit(1)

    if driver_loaded() == False:
        print("The driver does not seem to be loaded.")
        exit(2)

    if pm_table_supported() == False:
        print("PM Tables are not supported for this model of processor.")
        exit(3)

    codename = read_codename(CN_PATH)

    if codename == False:
        print("Unable to retrieve the processor codename")
        exit(4)

    version = read_file32(PMV_PATH)

    if version == False:
        version = 0

    tester, testerPath = findBenchPath()
    return [codename, version, tester, testerPath]


def main():
    SAMPLES = 15
    DELAY = 1

    codename, version, tester, testerPath = dumperPreInit()

    print("Code Name: {0}".format(codename))
    print("PM Table Version: 0x{:08X}".format(version))
    print('Tester: "{0}"'.format(tester))

    print("Dumping {:d} instances of the PM table while idle ...".format(SAMPLES))

    i = 0
    while i < SAMPLES:
        dump("idle", codename, version, i)
        i = i + 1
        sleep(DELAY)

    print("Dumping {:d} instances of the PM table during full load ...".format(SAMPLES))
    level = "-11" if tester == "pigz" else "-9"
    with open(os.devnull, "wb") as sink, open("/dev/zero", "rb") as source:
        with subprocess.Popen([testerPath, level, "-c", "-f"], stdin=source,
                              stdout=sink, stderr=sink) as worker:
            try:
                for i in range(SAMPLES):
                    if worker.poll() is not None:
                        raise RuntimeError("Compression workload exited before sampling finished")
                    dump("load", codename, version, i)
                    sleep(DELAY)
            finally:
                worker.terminate()
                try:
                    worker.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    worker.kill()
                    worker.wait()
    print("Done!")


if __name__ == "__main__":
    main()

