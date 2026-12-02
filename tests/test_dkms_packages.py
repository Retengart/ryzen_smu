"""Exercise the generated maintainer hooks with separately modeled DKMS and kernel state."""

import json
import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

RENDER_HOOKS = Path(__file__).resolve().parents[1] / "packaging/nfpm/render-hooks.sh"
OLD = "0.3.0"
NEW = "0.3.1"
KERNEL = "6.12.0-fixture"
OTHER_KERNEL = "6.11.0-fixture"
ARCH = "x86_64"
SOURCE_FILES = (
    "drv.c",
    "smu.c",
    "smu.h",
    "ryzen_smu_ioctl.h",
    "Makefile",
    "LICENSE",
    "dkms.conf",
    "VERSION",
)


FAKE_COMMAND = r"""
import json
import os
import shutil
import struct
import sys
from pathlib import Path

root = Path(os.environ["FIXTURE"])
name = Path(sys.argv[0]).name
args = sys.argv[1:]
with (root / "commands").open("a") as trace:
    trace.write(json.dumps([name, *args]) + "\n")
dkms_tree = Path(os.environ["EXPECTED_DKMS_TREE"])
source_tree = Path(os.environ["EXPECTED_SOURCE_TREE"])
release = os.environ["DKMS_RELEASE"]
fault = os.environ["FAULT"]
old = "0.3.0"
new = "0.3.1"
kernel = "6.12.0-fixture"
arch = "x86_64"


def option(key, default=None):
    return args[args.index(key) + 1] if key in args else default


def read(name):
    return (root / name).read_text() if (root / name).exists() else None


def write_disk(version):
    (root / "disk").unlink(missing_ok=True)
    (root / "resolved.ko").unlink(missing_ok=True)
    if version is not None:
        (root / "disk").write_text(version)
        artifact = dkms_tree / f"ryzen_smu/{version}/{kernel}/{arch}/module/ryzen_smu.ko"
        shutil.copyfile(artifact, root / "resolved.ko")


def write_live(version, healthy=True):
    (root / "live").unlink(missing_ok=True)
    shutil.rmtree(root / "module", ignore_errors=True)
    shutil.rmtree(root / "interface", ignore_errors=True)
    if version is not None:
        (root / "live").write_text(version)
        notes = root / "module/notes"
        notes.mkdir(parents=True)
        build = (root / "resolved.ko").read_text() if version != "foreign" else "33" * 20
        build_bytes = bytes.fromhex(build)
        (notes / ".note.gnu.build-id").write_bytes(
            struct.pack("=III4s", 4, len(build_bytes), 3, b"GNU\0") + build_bytes
        )
        if healthy:
            (root / "interface").mkdir()


if name == "dkms":
    if args == ["--version"]:
        print(f"dkms-{release}")
        sys.exit(0)
    assert Path(option("--dkmstree")) == dkms_tree, args
    assert Path(option("--sourcetree")) == source_tree, args
    action = args[0]
    version = option("-v")
    module = dkms_tree / "ryzen_smu"
    registry = module / version if version else module
    if action == "status":
        if fault == "status":
            sys.exit(1)
        if option("-k"):
            assert option("-a") == arch
        disk = read("disk")
        other = read("other-kernel")
        for registered, target in [(disk, kernel), (other, "6.11.0-fixture")]:
            if registered is None or (version is not None and version != registered):
                continue
            if option("-k") is not None and option("-k") != target:
                continue
            mark = "/" if not release.startswith("2.8.") else ", "
            print(f"ryzen_smu{mark}{registered}, {target}, {arch}: installed")
        if version and version not in (disk, other) and (registry / "source").is_dir():
            builds = sorted(registry.glob(f"*/{arch}/module/ryzen_smu.ko"))
            for artifact in builds:
                target = artifact.parents[2].name
                if option("-k") in (None, target):
                    print(f"ryzen_smu/{version}, {target}, {arch}: built")
            if not builds:
                print(f"ryzen_smu/{version}: added")
    elif action == "add":
        registry.mkdir(parents=True, exist_ok=True)
        (registry / "source").symlink_to(source_tree / f"ryzen_smu-{version}")
        if fault == "add":
            sys.exit(1)
    elif action == "build":
        assert (registry / "source/dkms.conf").is_file(), (registry, args)
        if fault == "build":
            sys.exit(1)
        artifact = registry / f"{kernel}/{arch}/module/ryzen_smu.ko"
        artifact.parent.mkdir(parents=True, exist_ok=True)
        artifact.write_text("22" * 20)
    elif action == "install":
        assert (registry / "source/dkms.conf").is_file(), (registry, args)
        disk_before = read("disk")
        live_before = read("live")
        with (root / "disk-transitions").open("a") as trace:
            trace.write(json.dumps([version, disk_before, live_before]) + "\n")
        if version == new and fault in ("depmod", "rollback"):
            write_disk(None)
            sys.exit(1)
        if version == old and fault == "rollback":
            sys.exit(1)
        write_disk(version)
        if version == new and fault == "foreign-after-promotion":
            write_live("foreign")
        if version == new and fault == "wrong-disk-build":
            (root / "resolved.ko").write_text("44" * 20)
    elif action == "remove":
        if fault == "remove":
            sys.exit(1)
        if read("disk") == version:
            write_disk(None)
        if read("other-kernel") == version:
            (root / "other-kernel").unlink()
        shutil.rmtree(registry)
    else:
        sys.exit(90)
elif name == "modprobe":
    if args == ["-r", "ryzen_smu"]:
        if fault == "unload":
            sys.exit(1)
        write_live(None)
    elif args == ["ryzen_smu"]:
        if read("live") is not None:
            sys.exit(0)
        disk = read("disk")
        if disk is None:
            sys.exit(1)
        if fault in ("activate", "partial-activate") and disk == new:
            if fault == "partial-activate":
                write_live(new, healthy=False)
            sys.exit(1)
        write_live(disk)
    else:
        sys.exit(90)
elif name == "modinfo":
    assert args == ["-n", "ryzen_smu"]
    if not (root / "resolved.ko").is_file():
        sys.exit(1)
    print(root / "resolved.ko")
elif name == "uname":
    print({"-r": kernel, "-m": arch, "-s": "Linux"}[args[0]])
elif name == "readelf":
    assert args[0] == "--notes"
    print("Build ID:", Path(args[1]).read_text())
elif name in ("dpkg-query", "rpm"):
    path = args[-1]
    owners = json.loads((root / "owners").read_text())
    if path not in owners:
        sys.exit(1)
    owner = owners[path]
    if name == "dpkg-query":
        print(f"{owner}: {path}")
    else:
        print(owner)
else:
    sys.exit(90)
"""


class PackageFixture:
    def __init__(self, root, release="3.2.2", custom=False):
        self.root = root
        self.release = release
        self.default_tree = root / "default dkms"
        self.legacy_root = root / "legacy sources"
        self.dkms = root / "configured dkms" if custom else self.default_tree
        self.source = root / "configured sources" if custom else self.legacy_root
        self.payload = root / "package payload"
        self.hooks = root / "generated hooks"
        for directory in (
            self.default_tree,
            self.dkms,
            self.legacy_root,
            self.source,
            self.payload,
            root / "bin",
            root / "config.d",
        ):
            directory.mkdir(exist_ok=True)
        self.write_sources(self.payload)
        self.set_owners({})
        if custom:
            settings = 'dkms_tree="$FIXTURE/configured dkms"\nsource_tree="$FIXTURE/configured sources"\n'
            if tuple(map(int, release.split("."))) < (3, 0, 4):
                (root / "framework.conf").write_text(settings)
                (root / "config.d/99-local.conf").write_text(
                    'dkms_tree="$FIXTURE/not effective"\n'
                )
            else:
                (root / "framework.conf").write_text(
                    'dkms_tree="$FIXTURE/not effective"\n'
                )
                (root / "config.d/99-local.conf").write_text(settings)
        subprocess.run(["sh", RENDER_HOOKS, NEW, self.hooks], check=True)
        # The installed scripts have fixed system paths. Redirect only the
        # fixture copies and pass their root via the environment, with spaces.
        for hook in self.hooks.glob("*.sh"):
            script = hook.read_text()
            for system, fixture in (
                ("/etc/dkms/framework.conf.d/*.conf", '"$FIXTURE/config.d"/*.conf'),
                ("/etc/dkms/framework.conf", '"$FIXTURE/framework.conf"'),
                ("/usr/share/ryzen-smu-dkms", '"$FIXTURE/package payload"'),
                ("/sys/kernel/ryzen_smu_drv", '"$FIXTURE/interface"'),
                ("/sys/module/ryzen_smu", '"$FIXTURE/module"'),
                ("/var/lib/dkms", '"$FIXTURE/default dkms"'),
                ("/usr/src", '"$FIXTURE/legacy sources"'),
            ):
                script = script.replace(system, fixture)
            hook.write_text(script)

        stub = root / "fake-command"
        stub.write_text("#!/usr/bin/env python3\n" + FAKE_COMMAND)
        stub.chmod(0o700)
        for command in [
            "dkms",
            "modprobe",
            "modinfo",
            "uname",
            "readelf",
            "dpkg-query",
            "rpm",
        ]:
            (root / "bin" / command).symlink_to(stub)

    @staticmethod
    def write_sources(directory):
        directory.mkdir(parents=True, exist_ok=True)
        for file in SOURCE_FILES:
            (directory / file).write_text(f"original {file}\n")

    def set_owners(self, owners):
        (self.root / "owners").write_text(
            json.dumps({str(path): owner for path, owner in owners.items()})
        )

    def seed_legacy(
        self, *, registered=True, live=OLD, other_kernel=False, owner="ryzen-smu-dkms"
    ):
        legacy = self.legacy_root / f"ryzen_smu-{OLD}"
        self.write_sources(legacy)
        self.set_owners({legacy / file: owner for file in SOURCE_FILES})
        if registered:
            registry = self.dkms / "ryzen_smu" / OLD
            build = registry / f"{KERNEL}/{ARCH}/module"
            build.mkdir(parents=True)
            (registry / "source").symlink_to(legacy)
            (build / "ryzen_smu.ko").write_text("11" * 20)
            if other_kernel:
                (self.root / "other-kernel").write_text(OLD)
            else:
                (self.root / "disk").write_text(OLD)
                (self.root / "resolved.ko").write_text("11" * 20)
        if live is not None:
            self.seed_live(live)
        return legacy

    def seed_live(self, version):
        (self.root / "live").write_text(version)
        notes = self.root / "module/notes"
        notes.mkdir(parents=True, exist_ok=True)
        byte = 0x11 if version == OLD else 0x33
        (notes / ".note.gnu.build-id").write_bytes(
            struct.pack("=III4s", 4, 20, 3, b"GNU\0") + bytes([byte]) * 20
        )
        (self.root / "interface").mkdir(exist_ok=True)

    def run(self, hook, action, fault=""):
        return subprocess.run(
            ["sh", self.hooks / f"{hook}.sh", action],
            capture_output=True,
            text=True,
            env={
                **os.environ,
                "FIXTURE": str(self.root),
                "FAULT": fault,
                "EXPECTED_DKMS_TREE": str(self.dkms),
                "EXPECTED_SOURCE_TREE": str(self.source),
                "DKMS_RELEASE": self.release,
                "PATH": f"{self.root / 'bin'}:/usr/bin:/bin",
            },
            timeout=10,
            check=False,
        )

    def state(self):
        return tuple(
            (self.root / part).read_text() if (self.root / part).exists() else None
            for part in ("disk", "live")
        )

    def commands(self):
        return [
            json.loads(line)
            for line in (self.root / "commands").read_text().splitlines()
        ]


class DkmsPackageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="ryzen smu packages ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def fixture(self, index, **kwargs):
        root = self.root / str(index)
        root.mkdir()
        return PackageFixture(root, **kwargs)

    def assert_ok(self, output):
        self.assertEqual(output.returncode, 0, output.stderr)

    def assert_failed(self, output, message):
        self.assertNotEqual(output.returncode, 0, output.stderr)
        self.assertIn(message, output.stderr)

    def upgrade(self, fixture, manager="deb", fault=""):
        legacy = fixture.seed_legacy()
        args = ("upgrade", "configure") if manager == "deb" else ("2", "2")
        self.assert_ok(fixture.run("preinstall", args[0]))
        registered_source = fixture.dkms / f"ryzen_smu/{OLD}/source"
        self.assertNotEqual(registered_source.resolve(), legacy)
        self.assertEqual((registered_source / "drv.c").read_text(), "original drv.c\n")
        if manager == "deb":
            self.remove_legacy_payload(legacy)
        result = fixture.run("postinstall", args[1], fault=fault)
        if manager == "rpm":
            self.remove_legacy_payload(legacy)
        self.assertEqual((registered_source / "drv.c").read_text(), "original drv.c\n")
        return result

    @staticmethod
    def remove_legacy_payload(legacy):
        for file in legacy.iterdir():
            file.unlink()
        legacy.rmdir()

    def test_upgrades_an_official_legacy_package_on_deb_and_rpm(self):
        for index, (manager, version) in enumerate(
            (("deb", "2.8.8"), ("rpm", "3.2.2"))
        ):
            with self.subTest(manager=manager):
                fixture = self.fixture(index, release=version, custom=True)
                self.assert_ok(self.upgrade(fixture, manager))
                self.assertEqual(fixture.state(), (NEW, NEW))
                self.assertTrue(
                    (fixture.source / f"ryzen_smu-{NEW}/ryzen_smu_ioctl.h").is_file()
                )

    def test_preserves_other_kernel_legacy_registration_when_running_kernel_has_no_driver(
        self,
    ):
        fixture = self.fixture(0)
        legacy = fixture.seed_legacy(live=None, other_kernel=True)
        self.assert_ok(fixture.run("preinstall", "upgrade"))
        self.remove_legacy_payload(legacy)
        self.assert_ok(fixture.run("postinstall", "configure"))
        self.assertEqual(fixture.state(), (NEW, NEW))
        self.assertEqual((fixture.root / "other-kernel").read_text(), OLD)
        self.assertTrue((fixture.dkms / f"ryzen_smu/{OLD}/source/dkms.conf").is_file())

    def test_failure_after_build_or_promotion_restores_the_installed_and_live_old_driver(
        self,
    ):
        faults = {
            "build": "could not build",
            "depmod": "verified the previous",
            "activate": "restored the previous",
            "partial-activate": "restored the previous",
            "wrong-disk-build": "verified the previous",
        }
        for index, (fault, message) in enumerate(faults.items()):
            with self.subTest(fault=fault):
                fixture = self.fixture(index, custom=True)
                self.assert_failed(self.upgrade(fixture, fault=fault), message)
                self.assertEqual(fixture.state(), (OLD, OLD))
                self.assertFalse((fixture.source / f"ryzen_smu-{NEW}").exists())
                if fault in ("build", "depmod", "wrong-disk-build"):
                    self.assertNotIn(
                        ["modprobe", "-r", "ryzen_smu"], fixture.commands()
                    )

    def test_unrelated_live_module_is_never_unloaded(self):
        fixture = self.fixture(0)
        old = fixture.seed_legacy(live="foreign")
        self.assert_failed(
            fixture.run("preinstall", "upgrade"), "differs from the installed"
        )
        self.assertEqual((fixture.dkms / f"ryzen_smu/{OLD}/source").resolve(), old)
        self.assertEqual(fixture.state(), (OLD, "foreign"))
        self.assertNotIn(["modprobe", "-r", "ryzen_smu"], fixture.commands())

        fixture = self.fixture(1)
        self.assert_failed(
            self.upgrade(fixture, fault="foreign-after-promotion"),
            "verified the previous",
        )
        self.assertEqual(fixture.state(), (OLD, "foreign"))
        self.assertNotIn(["modprobe", "-r", "ryzen_smu"], fixture.commands())

    def test_checks_package_ownership_before_snapshotting_a_legacy_tree(self):
        fixture = self.fixture(0)
        legacy = fixture.seed_legacy(owner="external-package")
        self.assert_failed(fixture.run("preinstall", "upgrade"), "managed externally")
        self.assertEqual((fixture.dkms / f"ryzen_smu/{OLD}/source").resolve(), legacy)
        self.assertEqual(fixture.state(), (OLD, OLD))

        fixture = self.fixture(1)
        legacy = fixture.seed_legacy()
        fixture.set_owners(
            {
                legacy / file: "external-package"
                if file == "smu.h"
                else "ryzen-smu-dkms"
                for file in SOURCE_FILES
            }
        )
        self.assert_failed(fixture.run("preinstall", "2"), "could not safely retain")
        self.assertEqual((fixture.dkms / f"ryzen_smu/{OLD}/source").resolve(), legacy)
        self.assertEqual(fixture.state(), (OLD, OLD))

    def test_custom_tree_never_uses_an_artifact_from_the_default_tree(self):
        fixture = self.fixture(0, custom=True)
        legacy = fixture.seed_legacy()
        build = f"ryzen_smu/{OLD}/{KERNEL}/{ARCH}/module/ryzen_smu.ko"
        stale = fixture.default_tree / build
        stale.parent.mkdir(parents=True)
        stale.write_text("11" * 20)
        (fixture.dkms / build).write_text("55" * 20)
        self.assert_failed(
            fixture.run("preinstall", "upgrade"), "no verified DKMS build"
        )
        self.assertEqual((fixture.dkms / f"ryzen_smu/{OLD}/source").resolve(), legacy)
        self.assertEqual(fixture.state(), (OLD, OLD))
        self.assertNotIn(["modprobe", "-r", "ryzen_smu"], fixture.commands())

    def test_reads_dropins_only_since_dkms_3_0_4(self):
        for index, version in enumerate(("3.0.3", "3.0.4")):
            with self.subTest(version=version):
                fixture = self.fixture(index, release=version, custom=True)
                self.assert_ok(fixture.run("preinstall", "install"))
                self.assert_ok(fixture.run("postinstall", "configure"))
                self.assertEqual(fixture.state(), (NEW, NEW))

    def test_framework_variables_flow_across_files_in_the_supported_scope(self):
        for index, version in enumerate(("3.0.8", "3.0.9", "3.2.2")):
            with self.subTest(version=version):
                fixture = self.fixture(index, release=version, custom=True)
                base = fixture.root / "framework.conf"
                if version == "3.0.8":
                    base.write_text('helper_root="$FIXTURE"\n')
                    dropin = 'root="$helper_root"\n'
                else:
                    base.write_text(
                        'install_tree="$FIXTURE"\nhelper_root="$FIXTURE/not effective"\n'
                    )
                    dropin = 'root="${helper_root:-$install_tree}"\n'
                (fixture.root / "config.d/99-local.conf").write_text(
                    dropin
                    + 'dkms_tree="$root/configured dkms"\n'
                    + 'source_tree="$root/configured sources"\n'
                )
                self.assert_ok(fixture.run("preinstall", "install"))
                self.assert_ok(fixture.run("postinstall", "configure"))
                self.assertEqual(fixture.state(), (NEW, NEW))

    def test_does_not_fall_back_to_default_when_framework_config_cannot_be_read(self):
        for index, config in enumerate(
            ("exit 0\n", "return 1\n", "source_tree=/tmp/..\n")
        ):
            with self.subTest(config=config):
                fixture = self.fixture(index)
                (fixture.root / "framework.conf").write_text(config)
                self.assert_failed(
                    fixture.run("preinstall", "upgrade"),
                    "could not determine the configured DKMS paths",
                )
                self.assertEqual(fixture.state(), (None, None))
                self.assertNotIn(["modprobe", "-r", "ryzen_smu"], fixture.commands())

    def test_reports_rollback_failure_and_keeps_a_recoverable_old_build(self):
        fixture = self.fixture(0)
        self.assert_failed(
            self.upgrade(fixture, fault="rollback"), "could not verify restoration"
        )
        self.assertEqual(fixture.state(), (None, OLD))
        self.assertTrue((fixture.dkms / f"ryzen_smu/{OLD}/source/dkms.conf").exists())

    def test_fresh_load_failure_fails_configuration_and_retains_verified_disk(self):
        for index, fault in enumerate(("activate", "partial-activate")):
            with self.subTest(fault=fault):
                fixture = self.fixture(index)
                self.assert_ok(fixture.run("preinstall", "install"))
                self.assert_failed(
                    fixture.run("postinstall", "configure", fault=fault),
                    "loading failed",
                )
                self.assertEqual(fixture.state(), (NEW, None))
                self.assert_ok(fixture.run("postinstall", "configure"))
                self.assertEqual(fixture.state(), (NEW, NEW))

    def test_failed_registration_keeps_sources_for_retry(self):
        fixture = self.fixture(0)
        self.assert_ok(fixture.run("preinstall", "install"))
        self.assert_failed(
            fixture.run("postinstall", "configure", fault="add"), "could not register"
        )
        self.assertTrue((fixture.dkms / f"ryzen_smu/{NEW}/source/dkms.conf").is_file())
        self.assertEqual(fixture.state(), (None, None))
        self.assert_ok(fixture.run("postinstall", "configure"))
        self.assertEqual(fixture.state(), (NEW, NEW))

    def test_failed_install_keeps_preexisting_sources_and_other_kernel_builds(self):
        for index, fault in enumerate(("build", "depmod")):
            with self.subTest(fault=fault):
                fixture = self.fixture(index)
                source = fixture.source / f"ryzen_smu-{NEW}"
                fixture.write_sources(source)
                (source / ".ryzen-smu-dkms").write_text(NEW)
                registry = fixture.dkms / f"ryzen_smu/{NEW}"
                old_build = registry / f"{OTHER_KERNEL}/{ARCH}/module/ryzen_smu.ko"
                old_build.parent.mkdir(parents=True)
                old_build.write_text("77" * 20)
                (registry / "source").symlink_to(source)

                self.assert_failed(self.upgrade(fixture, fault=fault), "could not")
                self.assertEqual(fixture.state(), (OLD, OLD))
                self.assertEqual((registry / "source").resolve(), source)
                self.assertEqual(old_build.read_text(), "77" * 20)
                self.assertFalse(
                    any(
                        call[:2] == ["dkms", "remove"] and NEW in call
                        for call in fixture.commands()
                    )
                )

    def test_failed_install_keeps_a_source_tree_staged_by_an_earlier_attempt(self):
        fixture = self.fixture(0)
        source = fixture.source / f"ryzen_smu-{NEW}"
        fixture.write_sources(source)
        (source / ".ryzen-smu-dkms").write_text(NEW)
        (source / "drv.c").write_text("previously staged\n")

        self.assert_failed(
            fixture.run("postinstall", "configure", fault="build"), "could not build"
        )
        self.assertEqual((source / "drv.c").read_text(), "previously staged\n")
        self.assertFalse((fixture.dkms / f"ryzen_smu/{NEW}").exists())

    def test_removal_preserves_sources_on_error_and_never_unloads_foreign_module(self):
        fixture = self.fixture(0)
        self.assert_ok(self.upgrade(fixture))
        fixture.seed_live("foreign")
        self.assert_ok(fixture.run("preremove", "remove"))
        self.assertEqual(fixture.state(), (None, "foreign"))
        # The successful upgrade unloaded the old module exactly once.
        self.assertEqual(fixture.commands().count(["modprobe", "-r", "ryzen_smu"]), 1)

        fixture = self.fixture(1)
        self.assert_ok(self.upgrade(fixture, "rpm"))
        self.assert_ok(fixture.run("preremove", "1"))
        source = fixture.source / f"ryzen_smu-{NEW}"
        self.assert_failed(fixture.run("preremove", "0", fault="remove"), "kept")
        self.assertTrue(source.is_dir())
        self.assert_ok(fixture.run("preremove", "0"))
        self.assertFalse(source.exists())


if __name__ == "__main__":
    unittest.main()
