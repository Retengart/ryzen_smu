"""Both DKMS entry points must select an artifact for the intended architecture."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
KERNEL = "6.10.0-fixture"

# Without -a, DKMS status lists foreign architectures as well. A version
# registered for another architecture is already added, but not installed here.
DKMS = """#!/bin/sh
set -eu
action=$1
shift
printf '%s %s\\n' "$action" "$*" >> "$FIXTURE/calls"
kernel= arch= force=
while [ "$#" -gt 0 ]; do
    case "$1" in
        -k) kernel=$2; shift ;;
        -a) arch=$2; shift ;;
        --force|--force-version-override) force=yes ;;
    esac
    shift
done
disk=
if [ -f "$FIXTURE/disk" ]; then read -r disk < "$FIXTURE/disk"; fi
case "$action" in
    status)
        if [ -z "$arch" ]; then
            echo "ryzen_smu/0.3.0, $KERNEL, $FOREIGN: installed"
        elif [ "$arch" = "$FOREIGN" ] || { [ "$arch" = "$EXPECTED" ] && [ -f "$FIXTURE/installed" ]; }; then
            note=
            if [ "$arch" = "$FOREIGN" ] && [ -f "$FIXTURE/invalid-conf" ]; then
                echo 'Error reading dkms.conf' >&2
            fi
            if [ -n "$disk" ] && [ "$disk" != "$arch" ]; then
                note=' (WARNING! Diff between built and installed module!)'
            fi
            echo "ryzen_smu/0.3.0, $KERNEL, $arch: installed$note"
        elif [ "$arch" = "$EXPECTED" ] && [ -f "$FIXTURE/built" ]; then
            echo "ryzen_smu/0.3.0, $KERNEL, $arch: built"
        else
            echo 'ryzen_smu/0.3.0: added'
        fi ;;
    build) [ "$kernel:$arch" = "$KERNEL:$EXPECTED" ] && : > "$FIXTURE/built" ;;
    install)
        [ "$kernel:$arch" = "$KERNEL:$EXPECTED" ] && [ -f "$FIXTURE/built" ] || exit 99
        # A stale native registration also makes DKMS 2.8 skip a forced install.
        if [ -f "$FIXTURE/false-success" ] && [ -f "$FIXTURE/installed" ]; then exit 0; fi
        if [ -n "$disk" ] && [ "$disk" != "$arch" ] && [ -z "$force" ]; then
            # DKMS 2.8 can mark the target installed even when it skipped the copy.
            if [ -f "$FIXTURE/false-success" ]; then : > "$FIXTURE/installed"; exit 0; fi
            exit 6
        fi
        echo "$arch" > "$FIXTURE/disk"
        : > "$FIXTURE/installed" ;;
    uninstall)
        [ "$kernel:$arch" = "$KERNEL:$EXPECTED" ] && [ -f "$FIXTURE/installed" ] || exit 99
        rm "$FIXTURE/installed" ;;
    *) exit 99 ;;
esac
"""


class DkmsArchitectureTests(unittest.TestCase):
    def exercise(
        self, entry, expected, distro="debian", rpm="", rpm_status=0, override=None
    ):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            binaries = path / "bin"
            binaries.mkdir()
            for name in ("grep", "awk", "make"):
                (binaries / name).symlink_to(shutil.which(name))
            for name, script in {
                "dkms": DKMS,
                "uname": '#!/bin/sh\ncase "$1" in -m) echo x86_64 ;; -r) echo "$KERNEL" ;; esac\n',
                "rpm": '#!/bin/sh\n[ "$#" = 4 ] && [ "$1" = -qf ] && [ "$4" = "/lib/modules/$KERNEL" ] || exit 99\n: > "$FIXTURE/rpm-called"\nprintf "%s\\n" "$RPM_OWNERS"\nexit "$RPM_STATUS"\n',
                "stat": "#!/bin/sh\nexit 1\n",
                "modprobe": "#!/bin/sh\nexit 0\n",
                "rm": "#!/bin/sh\nexit 0\n",
            }.items():
                binary = binaries / name
                binary.write_text(script)
                binary.chmod(0o700)
            staged = path / "source"
            staged.mkdir()
            (path / "os-release").write_text(f"ID={distro}\n")
            makefile = (
                (ROOT / "Makefile")
                .read_text()
                .replace("/etc/os-release", str(path / "os-release"))
            )
            (staged / "Makefile").write_text(makefile)
            env = dict(
                os.environ,
                PATH=str(binaries),
                FIXTURE=temp,
                KERNEL=KERNEL,
                FOREIGN="i686" if expected != "i686" else "x86_64",
                EXPECTED=expected,
                RPM_OWNERS=rpm,
                RPM_STATUS=str(rpm_status),
            )
            env.pop("DKMS_ARCH", None)
            env.pop("DKMS_REPLACE_ARCH", None)
            if entry == "make":
                cmd = [
                    shutil.which("make"),
                    "-f",
                    str(staged / "Makefile"),
                    "dkms-install",
                    f"TARGET={KERNEL}",
                    f"DKMS_ROOT_PATH={path}/source",
                ]
                if override:
                    cmd.append(f"DKMS_ARCH={override}")
            else:
                script = (ROOT / "packaging/nfpm/postinstall.sh.in").read_text()
                hook = path / "postinstall"
                hook.write_text(
                    script.replace("@VERSION@", "0.3.0")
                    .replace("/usr/src/ryzen_smu-$VER", str(staged))
                    .replace("/sys/module/ryzen_smu", str(path / "module"))
                    .replace("/run/ryzen-smu-dkms.reload", str(path / "pending"))
                )
                cmd = ["/bin/sh", str(hook), "configure" if entry == "deb" else "2"]
            for _ in range(2):
                subprocess.run(cmd, env=env, cwd=path, capture_output=True, check=True)
            calls = (path / "calls").read_text().splitlines()
            if distro == "debian" or entry == "deb" or override:
                self.assertFalse((path / "rpm-called").exists())
            self.assertEqual(sum(call.startswith("build ") for call in calls), 1)
            self.assertEqual(sum(call.startswith("install ") for call in calls), 1)
            self.assertFalse(any(call.startswith("add ") for call in calls))
            for call in calls:
                if " -k " in call:
                    self.assertIn(f"-k {KERNEL} -a {expected}", call)
                elif call.startswith("status "):
                    self.assertNotIn(" -a ", call)

    def test_make_and_standalone_hooks_ignore_foreign_installs(self):
        for entry in ("make", "deb", "rpm"):
            with self.subTest(entry=entry):
                self.exercise(entry, "x86_64")

    def test_kernel_rpm_architecture_and_manual_target_override(self):
        owners = "kernel-tools noarch\nkernel-default i586"
        for entry in ("make", "rpm"):
            self.exercise(entry, "i586", distro="opensuse", rpm=owners)
            self.exercise(
                entry, "x86_64", distro="fedora", rpm="kernel i586\nkernel-core i686"
            )
            self.exercise(
                entry, "x86_64", distro="fedora", rpm="kernel i586", rpm_status=1
            )
            self.exercise(entry, "x86_64", rpm=owners)
        self.exercise("make", "i686", distro="fedora", rpm=owners, override="i686")
        self.exercise("deb", "x86_64", rpm=owners)

    def test_make_recovers_after_a_same_version_install_refusal(self):
        self.check_architecture_replacement(false_success=False)

    def test_make_recovers_when_dkms_skips_the_copy_but_reports_success(self):
        self.check_architecture_replacement(false_success=True)

    def check_architecture_replacement(self, false_success):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            tool = root / "dkms"
            tool.write_text(DKMS)
            tool.chmod(0o700)
            disk = root / "disk"
            disk.write_text("i686\n")
            if false_success:
                (root / "false-success").touch()
            env = dict(
                os.environ,
                PATH=f"{root}:{os.defpath}",
                FIXTURE=temp,
                KERNEL=KERNEL,
                EXPECTED="x86_64",
                FOREIGN="i686",
            )
            cmd = [
                "make",
                "dkms-install",
                "VERSION=0.3.0",
                f"TARGET={KERNEL}",
                "DKMS_ARCH=x86_64",
                f"DKMS_ROOT_PATH={root}/source",
            ]

            def install(old_arch=""):
                return subprocess.run(
                    [*cmd, f"DKMS_REPLACE_ARCH={old_arch}"],
                    cwd=ROOT,
                    env=env,
                    text=True,
                    capture_output=True,
                    check=False,
                )

            result = install()
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("DKMS_REPLACE_ARCH", result.stderr)
            self.assertEqual(disk.read_text(), "i686\n")
            self.assertNotEqual(install("i586").returncode, 0)
            disk.write_text("untracked\n")
            self.assertNotEqual(install("i686").returncode, 0)
            self.assertEqual(disk.read_text(), "untracked\n")
            disk.write_text("i686\n")
            (root / "invalid-conf").touch()
            self.assertNotEqual(install("i686").returncode, 0)
            self.assertEqual(disk.read_text(), "i686\n")
            (root / "invalid-conf").unlink()
            result = install("i686")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(disk.read_text(), "x86_64\n")
            calls = (root / "calls").read_text().splitlines()
            self.assertEqual(sum(call.startswith("build ") for call in calls), 1)
            overrides = [call.split()[-1] for call in calls if "--force" in call]
            self.assertEqual(overrides, ["--force-version-override"])
            uninstalls = [call for call in calls if call.startswith("uninstall ")]
            self.assertEqual(
                uninstalls,
                [f"uninstall -m ryzen_smu -v 0.3.0 -k {KERNEL} -a x86_64"]
                if false_success
                else [],
            )
            self.assertEqual(install().returncode, 0)
            self.assertFalse(
                any(
                    call.startswith("install ")
                    for call in (root / "calls").read_text().splitlines()[len(calls) :]
                )
            )
