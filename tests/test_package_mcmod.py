# SPDX-License-Identifier: GPL-3.0-only

from __future__ import annotations

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import package_mcmod  # noqa: E402
import validate_mcmod  # noqa: E402

ICON_PATH = ROOT / "assets" / "icon.png"
PACK_UUID = "c273e4b7-3dd8-4926-9fc3-8ef42b4a193f"


def make_pack_manifest(**overrides: object) -> dict[str, object]:
    manifest: dict[str, object] = {
        "format_version": 2,
        "header": {
            "name": "Test Pack",
            "description": "Test pack",
            "uuid": PACK_UUID,
            "version": [1, 0, 0],
        },
        "modules": [
            {
                "type": "resources",
                "uuid": "ab7ff8a7-e5bf-4632-aaba-92090c58efa1",
                "version": [1, 0, 0],
            }
        ],
    }
    manifest.update(overrides)
    return manifest


def write_pack(path: Path, files: dict[str, bytes] | None = None) -> Path:
    if files is None:
        files = {
            "manifest.json": (
                json.dumps(make_pack_manifest(), indent=2) + "\n"
            ).encode("utf-8"),
            "ui/root_panel.json": b'{"namespace": "root_panel"}\n',
            "textures/ui/icon.png": b"not really a png",
        }
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return path


def make_manifest(**overrides: object) -> dict[str, object]:
    manifest: dict[str, object] = {
        "type": "preload-native",
        "name": "TestMod",
        "author": "Tester",
        "description": "Test mod for packaging unit tests.",
        "version": "0.1.0",
        "minecraft_versions": ["1.26.71*"],
        "entry": "libtest.so",
        "icon": "icon.png",
        "overwrite_files": ["icon.png"],
        "overwrite_folders": [],
    }
    manifest.update(overrides)
    return manifest


class PackagingTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.temp_dir = Path(self._temp.name)
        self.library = self.temp_dir / "libtest.so"
        self.library.write_bytes(b"\x7fELF not a real library, only package bytes")
        self.manifest_path = self.temp_dir / "manifest.json"
        self.manifest_path.write_text(
            json.dumps(make_manifest(), indent=2) + "\n", encoding="utf-8"
        )

    def run_package(
        self, output: Path, resource_pack: Path | None = None
    ) -> int:
        args = [
            "--manifest",
            str(self.manifest_path),
            "--library",
            str(self.library),
            "--icon",
            str(ICON_PATH),
            "--output",
            str(output),
        ]
        if resource_pack is not None:
            args += ["--resource-pack", str(resource_pack)]
        return package_mcmod.main(args)

    def write_manifest(self, **overrides: object) -> None:
        self.manifest_path.write_text(
            json.dumps(make_manifest(**overrides), indent=2) + "\n",
            encoding="utf-8",
        )

    def test_package_layout_is_deterministic(self) -> None:
        first = self.temp_dir / "first.mcmod"
        second = self.temp_dir / "second.mcmod"

        self.assertEqual(self.run_package(first), 0)
        self.assertEqual(self.run_package(second), 0)
        self.assertEqual(first.read_bytes(), second.read_bytes())

        with zipfile.ZipFile(first) as archive:
            self.assertEqual(
                archive.namelist(),
                ["manifest.json", "icon.png", "libtest.so"],
            )
            packaged = json.loads(archive.read("manifest.json").decode("utf-8"))
            self.assertEqual(packaged, make_manifest())

    def test_rejects_invalid_mod_name(self) -> None:
        with self.assertRaises(package_mcmod.PackageError):
            package_mcmod.validate_manifest(make_manifest(name="../evil"))

    def test_rejects_unlisted_overwrite_file(self) -> None:
        manifest = package_mcmod.validate_manifest(
            make_manifest(overwrite_files=["icon.png", "missing.png"])
        )
        with self.assertRaises(package_mcmod.PackageError):
            package_mcmod.build_entries(self.library, ICON_PATH, manifest)

    def test_rejects_library_name_mismatch(self) -> None:
        other_library = self.temp_dir / "libother.so"
        other_library.write_bytes(self.library.read_bytes())
        manifest = package_mcmod.validate_manifest(make_manifest())
        with self.assertRaises(package_mcmod.PackageError):
            package_mcmod.build_entries(other_library, ICON_PATH, manifest)

    def test_rejects_icon_name_mismatch(self) -> None:
        other_icon = self.temp_dir / "pack_icon.png"
        other_icon.write_bytes(ICON_PATH.read_bytes())
        manifest = package_mcmod.validate_manifest(make_manifest())
        with self.assertRaises(package_mcmod.PackageError):
            package_mcmod.build_entries(self.library, other_icon, manifest)

    def test_validator_accepts_manifest_and_rejects_fake_elf(self) -> None:
        output = self.temp_dir / "test.mcmod"
        self.assertEqual(self.run_package(output), 0)

        report = validate_mcmod.validate(output)
        self.assertTrue(report.errors)
        self.assertTrue(all(error.startswith("ELF") for error in report.errors))

    def test_package_bundles_resource_pack_deterministically(self) -> None:
        self.write_manifest(overwrite_folders=["resources/minecraft_resource_packs"])
        pack = write_pack(self.temp_dir / "Dark-UI-1.0.0.mcpack")
        first = self.temp_dir / "first.mcmod"
        second = self.temp_dir / "second.mcmod"

        self.assertEqual(self.run_package(first, pack), 0)
        self.assertEqual(self.run_package(second, pack), 0)
        self.assertEqual(first.read_bytes(), second.read_bytes())

        prefix = "resources/minecraft_resource_packs/Dark-UI-1.0.0/"
        with zipfile.ZipFile(first) as archive:
            names = archive.namelist()
            self.assertEqual(names[0], "manifest.json")
            for expected in (
                prefix + "manifest.json",
                prefix + "ui/root_panel.json",
                prefix + "textures/ui/icon.png",
            ):
                self.assertIn(expected, names)
            pack_manifest = json.loads(
                archive.read(prefix + "manifest.json").decode("utf-8")
            )
            self.assertEqual(pack_manifest["header"]["uuid"], PACK_UUID)

    def test_rejects_missing_resource_pack_manifest(self) -> None:
        pack = write_pack(
            self.temp_dir / "Broken.mcpack",
            {"ui/root_panel.json": b"{}\n"},
        )
        with self.assertRaises(package_mcmod.PackageError):
            package_mcmod.build_resource_pack_entries(pack)

    def test_rejects_resource_pack_without_resources_module(self) -> None:
        pack = write_pack(
            self.temp_dir / "Broken.mcpack",
            {
                "manifest.json": json.dumps(
                    make_pack_manifest(
                        modules=[{"type": "data", "uuid": PACK_UUID, "version": [1, 0, 0]}]
                    )
                ).encode("utf-8"),
            },
        )
        with self.assertRaises(package_mcmod.PackageError):
            package_mcmod.build_resource_pack_entries(pack)

    def test_rejects_resource_pack_with_invalid_uuid(self) -> None:
        manifest = make_pack_manifest()
        manifest["header"] = {
            "uuid": "not-a-uuid",
            "version": [1, 0, 0],
        }
        pack = write_pack(
            self.temp_dir / "Broken.mcpack",
            {"manifest.json": json.dumps(manifest).encode("utf-8")},
        )
        with self.assertRaises(package_mcmod.PackageError):
            package_mcmod.build_resource_pack_entries(pack)

    def test_rejects_unsafe_resource_pack_entry(self) -> None:
        pack = self.temp_dir / "Broken.mcpack"
        with zipfile.ZipFile(pack, "w") as archive:
            archive.writestr(
                "manifest.json", json.dumps(make_pack_manifest()).encode("utf-8")
            )
            archive.writestr("../escape.json", b"{}")
        with self.assertRaises(package_mcmod.PackageError):
            package_mcmod.build_resource_pack_entries(pack)

    def test_rejects_overwrite_folder_missing_from_archive(self) -> None:
        self.write_manifest(overwrite_folders=["resources/minecraft_resource_packs"])
        manifest = package_mcmod.validate_manifest(
            package_mcmod.load_manifest(self.manifest_path)
        )
        with self.assertRaises(package_mcmod.PackageError):
            package_mcmod.build_entries(self.library, ICON_PATH, manifest)


class ValidatorArchiveTests(unittest.TestCase):
    def test_bundled_resource_pack_is_validated(self) -> None:
        prefix = "resources/minecraft_resource_packs/Dark-UI/"
        files = {
            prefix + "manifest.json": json.dumps(make_pack_manifest()).encode("utf-8"),
            prefix + "ui/root_panel.json": b"{}\n",
        }
        report = validate_mcmod.Report()
        validate_mcmod.validate_bundled_resource_packs(files, report)
        self.assertEqual(report.errors, [])

    def test_bundled_resource_pack_requires_manifest(self) -> None:
        files = {
            "resources/minecraft_resource_packs/Dark-UI/ui/root_panel.json": b"{}\n"
        }
        report = validate_mcmod.Report()
        validate_mcmod.validate_bundled_resource_packs(files, report)
        self.assertTrue(any("missing" in error for error in report.errors))

    def test_bundled_resource_pack_requires_resources_module(self) -> None:
        prefix = "resources/minecraft_resource_packs/Dark-UI/"
        files = {
            prefix + "manifest.json": json.dumps(
                make_pack_manifest(
                    modules=[{"type": "data", "uuid": PACK_UUID, "version": [1, 0, 0]}]
                )
            ).encode("utf-8"),
        }
        report = validate_mcmod.Report()
        validate_mcmod.validate_bundled_resource_packs(files, report)
        self.assertTrue(
            any("resources" in error for error in report.errors)
        )

    def test_missing_manifest_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            archive = Path(temp_dir) / "empty.mcmod"
            with zipfile.ZipFile(archive, "w") as zf:
                zf.writestr("readme.txt", "no manifest here")

            report = validate_mcmod.validate(archive)
            self.assertTrue(any("manifest.json is missing" in error for error in report.errors))

    def test_unsafe_archive_path_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            archive = Path(temp_dir) / "unsafe.mcmod"
            with zipfile.ZipFile(archive, "w") as zf:
                zf.writestr("../escape.txt", "nope")

            report = validate_mcmod.validate(archive)
            self.assertTrue(any("unsafe archive path" in error for error in report.errors))


if __name__ == "__main__":
    unittest.main()
