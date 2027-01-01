# SPDX-License-Identifier: GPL-3.0-only
from __future__ import annotations

import hashlib
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import validate_distribution  # noqa: E402


def make_report() -> validate_distribution.Report:
    return validate_distribution.Report()


class DistributionMetadataTests(unittest.TestCase):
    def test_repository_metadata_is_valid(self) -> None:
        report = make_report()
        version = validate_distribution.validate_metadata(ROOT, report)
        self.assertEqual(report.errors, [])
        self.assertEqual(version, "1.0.0")

    def test_matching_tag_with_release_notes_is_accepted(self) -> None:
        report = make_report()
        validate_distribution.validate_tag("1.0.0", "v1.0.0", ROOT, report)
        self.assertEqual(report.errors, [])

    def test_invalid_or_mismatched_tag_is_rejected(self) -> None:
        for tag in ("1.0.0", "v1.0", "v0.2.0", "v1.0.0-beta"):
            with self.subTest(tag=tag):
                report = make_report()
                validate_distribution.validate_tag("1.0.0", tag, ROOT, report)
                self.assertTrue(report.errors)

    def test_missing_release_notes_are_rejected(self) -> None:
        report = make_report()
        validate_distribution.validate_tag("9.9.9", "v9.9.9", ROOT, report)
        self.assertTrue(any("release notes" in error for error in report.errors))

    def test_lip_and_manifest_version_mismatch_is_detected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            shutil.copy2(ROOT / "manifest.json", root / "manifest.json")
            (root / "assets").mkdir()
            shutil.copy2(ROOT / "assets" / "icon.png", root / "assets" / "icon.png")
            lip_text = (ROOT / "lip.toml").read_text(encoding="utf-8")
            (root / "lip.toml").write_text(
                lip_text.replace('version = "1.0.0"', 'version = "1.0.1"', 1),
                encoding="utf-8",
            )

            report = make_report()
            validate_distribution.validate_metadata(root, report)
            self.assertTrue(
                any("does not match manifest.json" in error for error in report.errors)
            )

    def test_dependencies_in_public_catalog_metadata_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            shutil.copy2(ROOT / "manifest.json", root / "manifest.json")
            (root / "assets").mkdir()
            shutil.copy2(ROOT / "assets" / "icon.png", root / "assets" / "icon.png")
            lip_text = (ROOT / "lip.toml").read_text(encoding="utf-8")
            lip_text = lip_text.replace(
                'preserve = ["mods/LeviDarkUI/config/"]',
                'preserve = ["mods/LeviDarkUI/config/"]\n'
                'deps = { "github.com/LiteLDev/minecraft" = ">=1.26.70 <1.27.0" }',
                1,
            )
            (root / "lip.toml").write_text(lip_text, encoding="utf-8")

            report = make_report()
            validate_distribution.validate_metadata(root, report)
            self.assertTrue(any("must not declare dependencies" in error for error in report.errors))


class DistributionArtifactTests(unittest.TestCase):
    def _write_dist(self, directory: Path, content: bytes) -> Path:
        artifact = directory / "LeviDarkUI-1.0.0-arm64-v8a.mcmod"
        artifact.write_bytes(content)
        digest = hashlib.sha256(content).hexdigest()
        (directory / "SHA256SUMS").write_text(
            f"{digest}  {artifact.name}\n", encoding="utf-8"
        )
        return artifact

    def test_matching_artifact_and_checksum_pass(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            dist = Path(temp_dir)
            self._write_dist(dist, b"archive bytes")
            report = make_report()
            validate_distribution.validate_dist(dist, "1.0.0", report)
            self.assertEqual(report.errors, [])

    def test_checksum_mismatch_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            dist = Path(temp_dir)
            artifact = self._write_dist(dist, b"archive bytes")
            artifact.write_bytes(b"tampered bytes")

            report = make_report()
            validate_distribution.validate_dist(dist, "1.0.0", report)
            self.assertTrue(any("does not match" in error for error in report.errors))

    def test_unexpected_archive_name_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            dist = Path(temp_dir)
            self._write_dist(dist, b"archive bytes")
            (dist / "Other-1.0.0-arm64-v8a.mcmod").write_bytes(b"extra")

            report = make_report()
            validate_distribution.validate_dist(dist, "1.0.0", report)
            self.assertTrue(any("expected exactly one archive" in error for error in report.errors))


if __name__ == "__main__":
    unittest.main()
