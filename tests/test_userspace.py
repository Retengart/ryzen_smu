"""Offline regression tests for libsmu and the kernel PM-table read callback."""

import errno
import os
import shlex
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
CC = shlex.split(os.environ.get("CC", "cc"))


def compile_program(output, *args):
    subprocess.run([*CC, "-o", output, *args], check=True)


class UserspaceTests(unittest.TestCase):
    def lib_case(self, test, version, omit=()):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            source = (ROOT / "lib/libsmu.c").read_text()
            sysfs_root = '"/sys/kernel/ryzen_smu_drv/"'
            self.assertEqual(source.count(sysfs_root), 1)
            source = source.replace(sysfs_root, f'"{path}/"')
            (path / "libsmu.c").write_text(source)
            files = {
                "drv_version": version,
                "version": "1.2.3\n",
                "codename": "22\n",
                "mp1_if_version": "4\n",
                "smn": "",
                "mp1_smu_cmd": "",
                "hsmp_smu_cmd": "",
                "smu_args": "",
            }
            for name, value in files.items():
                if name not in omit:
                    (path / name).write_text(value)
            if test == "pm-restart":
                (path / "rsmu_cmd").touch()
                (path / "pm_table_version").write_bytes(struct.pack("<I", 1))
                (path / "pm_table_size").write_bytes(struct.pack("<I", 8192))
                (path / "pm_table").write_bytes(b"B" * 8192)
            program = path / "libsmu_test"
            compile_program(
                program, "-std=c11", "-pthread", "-I", ROOT / "lib", path / "libsmu.c",
                ROOT / "tests/libsmu_test.c", "-Wl,--wrap=read",
            )
            subprocess.run([program, test], check=True)

    def test_driver_versions(self):
        for version in ("0.1.7\n", "0.2.0\n", "0.2.1\n"):
            with self.subTest(version=version):
                self.lib_case("version", version)
        self.lib_case("unsupported", "0.3.0\n")
        self.lib_case("malformed", "0.2.1x\n")

    def test_partial_initialization_closes_descriptors(self):
        self.lib_case("incomplete", "0.1.7\n", omit=("hsmp_smu_cmd",))

    def test_descriptor_zero_is_valid_and_closed(self):
        self.lib_case("fd-zero", "0.1.7\n")

    def test_libsmu_restarts_full_table_after_stale_chunk(self):
        self.lib_case("pm-restart", "0.2.1\n")

    def test_python_reader_reopens_after_stale_chunk(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            from pm_table import read_pm_snapshot
        finally:
            sys.path.pop(0)

        with patch("builtins.open") as open_file, patch("pm_table.os.read") as read:
            read.side_effect = (
                b"A" * 4096,
                BlockingIOError(errno.EAGAIN, "stale PM snapshot"),
                b"B" * 4096,
                b"B" * 4096,
                b"",
            )
            self.assertEqual(read_pm_snapshot("pm_table"), b"B" * 8192)
            self.assertEqual(open_file.call_count, 2)

    def test_chunked_reads_keep_their_snapshot(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            source = (ROOT / "drv.c").read_text()
            start = source.index("/* Serialises readers of the shared table buffer. */")
            end = source.index("static struct bin_attribute dev_battr_pm_table", start)
            (path / "pm_table_callback.inc").write_text(source[start:end])
            program = path / "pm_table_test"
            compile_program(program, "-std=c11", "-I", path, ROOT / "tests/pm_table_test.c")
            subprocess.run([program], check=True)


if __name__ == "__main__":
    unittest.main()
