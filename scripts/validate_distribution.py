#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Validate LeviDarkUI distribution metadata and release artifacts.

This keeps ``manifest.json``, ``lip.toml``, the Git tag, ``release-notes/``,
and the packaged ``.mcmod`` name/checksum in sync. Catalog metadata for
levimc.org is read from ``lip.toml`` at the release tag, not from the mod
manifest, so both files must agree before a release is published.

Only the Python standard library is used (Python 3.11+ for ``tomllib``).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tomllib
from pathlib import Path
from typing import Any, Mapping

EXPECTED_ID = "github.com/lampuhazard/LeviDarkUI-Android"
EXPECTED_REPO_PATH = EXPECTED_ID.removeprefix("github.com/")
EXPECTED_MOD_NAME = "LeviDarkUI"
EXPECTED_ENTRY = "liblevidarkui.so"
EXPECTED_ICON = "icon.png"
EXPECTED_SOURCE_ICON = "assets/icon.png"
EXPECTED_PRESERVE = "mods/LeviDarkUI/config/"

VERSION_PATTERN = re.compile(r"^\d+\.\d+\.\d+$")
TAG_PATTERN = re.compile(r"^v(\d+\.\d+\.\d+)$")
CHECKSUM_LINE_PATTERN = re.compile(r"^([0-9a-f]{64}) [ *](.+)$")

# {{version}} is a lip template resolved from the package version. Keep the
# logo pinned to the tag so old releases keep showing their own icon.
EXPECTED_LOGO_URL = (
    f"https://raw.githubusercontent.com/{EXPECTED_REPO_PATH}/v{{{{version}}}}/"
    f"{EXPECTED_SOURCE_ICON}"
)
EXPECTED_ASSET_URL = (
    f"https://github.com/{EXPECTED_REPO_PATH}/releases/download/v{{{{version}}}}/"
    f"{EXPECTED_MOD_NAME}-{{{{version}}}}-arm64-v8a.mcmod"
)


class Report:
    """Collects validation results and prints a readable checklist."""

    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def ok(self, message: str) -> None:
        print(f"  [ok]   {message}")

    def info(self, message: str) -> None:
        print(f"  [info] {message}")

    def warn(self, message: str) -> None:
        self.warnings.append(message)
        print(f"  [warn] {message}")

    def error(self, message: str) -> None:
        self.errors.append(message)
        print(f"  [FAIL] {message}")


def _load_json_object(path: Path, label: str, report: Report) -> dict[str, Any] | None:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        report.error(f"cannot read {label}: {error}")
        return None
    try:
        value = json.loads(text)
    except json.JSONDecodeError as error:
        report.error(f"{label} is not valid JSON: {error}")
        return None
    if not isinstance(value, dict):
        report.error(f"{label} root must be a JSON object")
        return None
    return value


def _load_toml_object(path: Path, label: str, report: Report) -> dict[str, Any] | None:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        report.error(f"cannot read {label}: {error}")
        return None
    try:
        value = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        report.error(f"{label} is not valid TOML: {error}")
        return None
    if not isinstance(value, dict):
        report.error(f"{label} root must be a TOML table")
        return None
    return value


def _non_empty_string(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _validate_manifest(
    manifest: Mapping[str, Any],
    root: Path,
    report: Report,
) -> str | None:
    if manifest.get("type") != "preload-native":
        report.error('manifest.json type must be "preload-native"')
    else:
        report.ok("manifest.json type is preload-native")

    if manifest.get("name") != EXPECTED_MOD_NAME:
        report.error(f"manifest.json name must be {EXPECTED_MOD_NAME!r}")
    else:
        report.ok(f"manifest.json name is {EXPECTED_MOD_NAME}")

    if manifest.get("entry") != EXPECTED_ENTRY:
        report.error(f"manifest.json entry must be {EXPECTED_ENTRY!r}")
    else:
        report.ok(f"manifest.json entry is {EXPECTED_ENTRY}")

    if manifest.get("icon") != EXPECTED_ICON:
        report.error(f"manifest.json icon must be {EXPECTED_ICON!r}")
    else:
        report.ok(f"manifest.json icon is {EXPECTED_ICON}")

    if not (root / EXPECTED_SOURCE_ICON).is_file():
        report.error(f"icon source is missing: {EXPECTED_SOURCE_ICON}")
    else:
        report.ok(f"icon source exists: {EXPECTED_SOURCE_ICON}")

    raw_version = manifest.get("version")
    if not isinstance(raw_version, str) or not VERSION_PATTERN.fullmatch(raw_version):
        report.error("manifest.json version must use the numeric form X.Y.Z")
        return None
    report.ok(f"manifest.json version is {raw_version}")
    return raw_version


def _validate_lip(
    lip: Mapping[str, Any],
    manifest_version: str | None,
    report: Report,
) -> None:
    if lip.get("format") != 4:
        report.error("lip.toml format must be 4")
    else:
        report.ok("lip.toml format is 4")

    if lip.get("id") != EXPECTED_ID:
        report.error(f"lip.toml id must be {EXPECTED_ID!r}")
    else:
        report.ok(f"lip.toml id is {EXPECTED_ID}")

    lip_version = lip.get("version")
    if not isinstance(lip_version, str) or not VERSION_PATTERN.fullmatch(lip_version):
        report.error("lip.toml version must use the numeric form X.Y.Z")
    elif manifest_version is not None and lip_version != manifest_version:
        report.error(
            f"lip.toml version {lip_version!r} does not match "
            f"manifest.json version {manifest_version!r}"
        )
    else:
        report.ok(f"lip.toml version matches manifest.json ({lip_version})")

    info = lip.get("info")
    if not isinstance(info, dict):
        report.error("lip.toml [info] table is missing")
    else:
        if info.get("name") != EXPECTED_MOD_NAME:
            report.error(f"lip.toml info.name must be {EXPECTED_MOD_NAME!r}")
        else:
            report.ok(f"lip.toml info.name is {EXPECTED_MOD_NAME}")

        if not _non_empty_string(info.get("description")):
            report.error("lip.toml info.description must be a non-empty string")
        else:
            report.ok("lip.toml info.description is present")

        tags = info.get("tags")
        if (
            not isinstance(tags, list)
            or not tags
            or any(not _non_empty_string(tag) for tag in tags)
        ):
            report.error("lip.toml info.tags must be a non-empty array of strings")
        else:
            report.ok("lip.toml info.tags: " + ", ".join(tags))

        if info.get("logo") != EXPECTED_LOGO_URL:
            report.error(
                f"lip.toml info.logo must be {EXPECTED_LOGO_URL!r} "
                "(pinned to the release tag)"
            )
        else:
            report.ok("lip.toml info.logo is pinned to the release tag")

    variants = lip.get("variants")
    if not isinstance(variants, dict) or set(variants) != {""}:
        report.error("lip.toml must define only the default variant ([[variants.\"\"]] )")
        return

    entries = variants.get("")
    if not isinstance(entries, list) or len(entries) != 1:
        report.error("lip.toml default variant must contain exactly one entry")
        return

    entry = entries[0]
    if not isinstance(entry, dict):
        report.error("lip.toml variant entry must be a table")
        return

    if entry.get("side") != "client":
        report.error("lip.toml variant side must be 'client'")
    elif entry.get("platform") != "android-arm64":
        report.error("lip.toml variant platform must be 'android-arm64'")
    else:
        report.ok("lip.toml variant targets client/android-arm64")

    deps = entry.get("deps", {})
    if not isinstance(deps, dict) or deps:
        report.error(
            "lip.toml public catalog entry must not declare dependencies "
            "(Android preloader mods are dependency-free)"
        )
    else:
        report.ok("lip.toml entry declares no dependencies")

    preserve = entry.get("preserve")
    if not isinstance(preserve, list) or EXPECTED_PRESERVE not in preserve:
        report.error(
            f"lip.toml preserve must include {EXPECTED_PRESERVE!r} so mod "
            "configuration survives updates and uninstall"
        )
    else:
        report.ok(f"lip.toml preserves {EXPECTED_PRESERVE}")

    assets = entry.get("assets")
    if not isinstance(assets, list) or len(assets) != 1:
        report.error("lip.toml default variant must contain exactly one asset")
        return

    asset = assets[0]
    if not isinstance(asset, dict) or asset.get("type") != "mcmod":
        report.error("lip.toml asset type must be 'mcmod'")
        return
    if asset.get("urls") != [EXPECTED_ASSET_URL]:
        report.error(f"lip.toml asset URL must be {EXPECTED_ASSET_URL!r}")
    else:
        report.ok("lip.toml mcmod asset URL matches the release naming scheme")


def validate_metadata(root: Path, report: Report) -> str | None:
    """Validate manifest.json and lip.toml; return the manifest version if valid."""
    manifest = _load_json_object(root / "manifest.json", "manifest.json", report)
    lip = _load_toml_object(root / "lip.toml", "lip.toml", report)

    manifest_version: str | None = None
    if manifest is not None:
        manifest_version = _validate_manifest(manifest, root, report)
    if lip is not None:
        _validate_lip(lip, manifest_version, report)
    return manifest_version


def validate_tag(version: str, tag: str, root: Path, report: Report) -> None:
    """Check that a release tag matches the package version and has notes."""
    match = TAG_PATTERN.fullmatch(tag)
    if match is None:
        report.error(f"release tag {tag!r} must use the form vX.Y.Z")
        return
    if match.group(1) != version:
        report.error(f"release tag {tag!r} does not match version {version!r}")
    else:
        report.ok(f"release tag {tag} matches version {version}")

    notes_path = root / "release-notes" / f"{tag}.md"
    if not notes_path.is_file():
        report.error(f"release notes are missing: release-notes/{tag}.md")
        return
    try:
        content = notes_path.read_text(encoding="utf-8").strip()
    except OSError as error:
        report.error(f"cannot read release-notes/{tag}.md: {error}")
        return
    if not content:
        report.error(f"release-notes/{tag}.md is empty")
    else:
        report.ok(f"release notes exist: release-notes/{tag}.md")


def _sha256_file(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def validate_dist(dist: Path, version: str, report: Report) -> None:
    """Check the packaged .mcmod filename and its SHA256SUMS entry."""
    expected_name = f"{EXPECTED_MOD_NAME}-{version}-arm64-v8a.mcmod"
    if not dist.is_dir():
        report.error(f"artifact directory not found: {dist}")
        return

    mcmods = sorted(
        path.name
        for path in dist.iterdir()
        if path.is_file() and path.suffix == ".mcmod"
    )
    if mcmods != [expected_name]:
        report.error(
            f"expected exactly one archive {expected_name!r} in {dist}, "
            f"found {mcmods}"
        )
    else:
        report.ok(f"artifact name is {expected_name}")

    checksum_path = dist / "SHA256SUMS"
    if not checksum_path.is_file():
        report.error(f"SHA256SUMS is missing from {dist}")
        return
    try:
        lines = [
            line.strip()
            for line in checksum_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    except OSError as error:
        report.error(f"cannot read {checksum_path}: {error}")
        return

    if len(lines) != 1:
        report.error(f"SHA256SUMS must contain exactly one line, found {len(lines)}")
        return
    match = CHECKSUM_LINE_PATTERN.fullmatch(lines[0])
    if match is None:
        report.error("SHA256SUMS must use the '<sha256>  <filename>' format")
        return
    expected_digest, listed_name = match.groups()
    if listed_name.removeprefix("./") != expected_name:
        report.error(
            f"SHA256SUMS names {listed_name!r}, expected {expected_name!r}"
        )
        return

    artifact = dist / expected_name
    if not artifact.is_file():
        return  # The missing archive was already reported above.
    actual_digest = _sha256_file(artifact)
    if actual_digest != expected_digest:
        report.error(
            f"SHA256SUMS digest {expected_digest} does not match {expected_name} "
            f"({actual_digest})"
        )
    else:
        report.ok(f"SHA256SUMS matches {expected_name} ({actual_digest})")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Validate LeviDarkUI distribution metadata and release artifacts."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="repository root containing manifest.json and lip.toml",
    )
    parser.add_argument(
        "--tag",
        help="Git release tag (vX.Y.Z) to verify against metadata and release-notes/",
    )
    parser.add_argument(
        "--dist",
        type=Path,
        help="directory containing the packaged .mcmod and SHA256SUMS",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    root: Path = args.root.resolve()
    report = Report()
    print(f"Validating distribution metadata in {root}")

    version = validate_metadata(root, report)
    if args.tag is not None:
        if version is None:
            report.error("cannot validate release tag without a valid manifest version")
        else:
            validate_tag(version, args.tag, root, report)
    if args.dist is not None:
        if version is None:
            report.error("cannot validate artifacts without a valid manifest version")
        else:
            validate_dist(args.dist, version, report)

    if report.errors:
        print(f"Result: FAIL ({len(report.errors)} errors, {len(report.warnings)} warnings)")
        for error in report.errors:
            print(f"  - {error}", file=sys.stderr)
        return 1

    suffix = f", {len(report.warnings)} warnings" if report.warnings else ""
    print(f"Result: PASS{suffix}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
