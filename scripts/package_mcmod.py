#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Package the LeviDarkUI native Android mod as a .mcmod archive.

A .mcmod is a ZIP whose root is exactly the folder LeviLauncher extracts to
``mods/<name>/``: ``manifest.json``, the library named by ``entry``, the
``icon`` file, and any bundled resources. Archive layout follows
QYCottage/BedrockTools' ``scripts/package_mcmod.py``, with deterministic
output and stricter validation.

An optional ``--resource-pack`` bundles a ``.mcpack`` under
``resources/minecraft_resource_packs/<pack name>/``. LeviLauncher Android
(v1.5.19+) discovers packs in that folder for enabled, loaded native mods,
installs them into the game's ``resource_packs/`` directory, and activates
them through ``global_resource_packs.json`` before Minecraft starts.

Only the Python standard library is used.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import struct
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Mapping

MANIFEST_NAME = "manifest.json"
MOD_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
VERSION_PATTERN = re.compile(r"^\d+\.\d+\.\d+$")
ICON_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp"})
FIXED_ZIP_DATE_TIME = (1980, 1, 1, 0, 0, 0)
FILE_MODE = 0o100644
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
RESOURCE_PACKS_PREFIX = "resources/minecraft_resource_packs"
PACK_UUID_PATTERN = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
MAX_PACK_BYTES = 64 * 1024 * 1024
MAX_PACK_ENTRY_BYTES = 32 * 1024 * 1024


class PackageError(Exception):
    """Raised when packaging inputs do not satisfy the .mcmod contract."""


@dataclass(frozen=True)
class Manifest:
    """Validated manifest data needed by the packager."""

    raw: dict[str, Any]
    name: str
    entry: str
    icon: str
    overwrite_files: tuple[str, ...]
    overwrite_folders: tuple[str, ...]


def normalize_archive_path(value: Any, field_name: str) -> str:
    """Validate a safe relative archive path and return it with '/' separators."""
    if not isinstance(value, str):
        raise PackageError(f"{field_name} must be a string")
    normalized = value.strip().replace("\\", "/")
    if not normalized or normalized.startswith("/"):
        raise PackageError(
            f"{field_name} must be a non-empty relative path: {value!r}"
        )
    if ":" in normalized:
        raise PackageError(f"{field_name} must not contain ':': {value!r}")
    if any(part in ("", ".", "..") for part in normalized.split("/")):
        raise PackageError(f"{field_name} contains an unsafe path: {value!r}")
    return normalized


def normalize_folder_path(value: Any, field_name: str) -> str:
    """Like normalize_archive_path, but accepts a trailing slash."""
    if not isinstance(value, str):
        raise PackageError(f"{field_name} must be a string")
    normalized = value.strip().replace("\\", "/").rstrip("/")
    return normalize_archive_path(normalized, field_name)


def _require_string(manifest: Mapping[str, Any], key: str) -> str:
    value = manifest.get(key)
    if not isinstance(value, str) or not value.strip():
        raise PackageError(f"manifest.{key} must be a non-empty string")
    return value.strip()


def _parse_path_list(
    manifest: Mapping[str, Any],
    key: str,
    normalizer: Any,
) -> tuple[str, ...]:
    value = manifest.get(key, [])
    if not isinstance(value, list):
        raise PackageError(f"manifest.{key} must be an array of strings")
    parsed: list[str] = []
    for index, item in enumerate(value):
        item_path = normalizer(item, f"manifest.{key}[{index}]")
        if item_path in parsed:
            raise PackageError(f"manifest.{key} contains duplicate path: {item_path!r}")
        parsed.append(item_path)
    return tuple(parsed)


def validate_manifest(raw: Any) -> Manifest:
    """Validate the fields used by LeviLauncher, the Preloader, and this packager."""
    if not isinstance(raw, dict):
        raise PackageError("manifest root must be a JSON object")

    manifest_type = raw.get("type")
    if manifest_type != "preload-native":
        raise PackageError('manifest.type must be "preload-native"')

    name = _require_string(raw, "name")
    if not MOD_NAME_PATTERN.fullmatch(name):
        raise PackageError(
            "manifest.name must be a valid mod folder name "
            "(letters, digits, '.', '_' or '-', starting with a letter or digit)"
        )

    author = _require_string(raw, "author")
    description = _require_string(raw, "description")
    version = _require_string(raw, "version")
    if not VERSION_PATTERN.fullmatch(version):
        raise PackageError("manifest.version must use the numeric form X.Y.Z")

    entry = normalize_archive_path(raw.get("entry"), "manifest.entry")
    if not entry.endswith(".so"):
        raise PackageError("manifest.entry must name a .so file")

    icon = normalize_archive_path(raw.get("icon"), "manifest.icon")
    if PurePosixPath(icon).suffix.lower() not in ICON_EXTENSIONS:
        raise PackageError(
            "manifest.icon must use one of: "
            + ", ".join(sorted(ICON_EXTENSIONS))
        )

    if len({MANIFEST_NAME, entry, icon}) != 3:
        raise PackageError("manifest.entry and manifest.icon must be distinct files")

    minecraft_versions = raw.get("minecraft_versions")
    if (
        not isinstance(minecraft_versions, list)
        or not minecraft_versions
        or any(
            not isinstance(item, str) or not item.strip()
            for item in minecraft_versions
        )
    ):
        raise PackageError(
            "manifest.minecraft_versions must be a non-empty array of strings"
        )

    overwrite_files = _parse_path_list(raw, "overwrite_files", normalize_archive_path)
    overwrite_folders = _parse_path_list(
        raw, "overwrite_folders", normalize_folder_path
    )

    # Keep the normalized values in the written manifest as well.
    normalized_raw = dict(raw)
    normalized_raw.update(
        {
            "name": name,
            "author": author,
            "description": description,
            "version": version,
            "entry": entry,
            "icon": icon,
            "minecraft_versions": [item.strip() for item in minecraft_versions],
            "overwrite_files": list(overwrite_files),
            "overwrite_folders": list(overwrite_folders),
        }
    )

    return Manifest(
        raw=normalized_raw,
        name=name,
        entry=entry,
        icon=icon,
        overwrite_files=overwrite_files,
        overwrite_folders=overwrite_folders,
    )


def load_manifest(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise PackageError(f"cannot read manifest {path}: {error}") from error
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as error:
        raise PackageError(f"manifest {path} is not valid JSON: {error}") from error
    if not isinstance(raw, dict):
        raise PackageError("manifest root must be a JSON object")
    return raw


def read_png_dimensions(data: bytes, label: str) -> tuple[int, int] | None:
    """Return (width, height) for PNG data, or None if it is not a PNG."""
    if not data.startswith(PNG_SIGNATURE):
        return None
    if len(data) < 24 or data[12:16] != b"IHDR":
        raise PackageError(f"{label} has a PNG signature but no valid IHDR chunk")
    width, height = struct.unpack(">II", data[16:24])
    if width == 0 or height == 0:
        raise PackageError(f"{label} has invalid PNG dimensions: {width}x{height}")
    return width, height


def read_resource_pack(pack_path: Path) -> tuple[str, dict[str, bytes]]:
    """Read and validate a .mcpack, returning its UUID and normalized files."""
    if not pack_path.is_file():
        raise PackageError(f"resource pack not found: {pack_path}")
    if not zipfile.is_zipfile(pack_path):
        raise PackageError(f"resource pack is not a ZIP archive: {pack_path}")

    entries: dict[str, bytes] = {}
    try:
        with zipfile.ZipFile(pack_path, mode="r") as archive:
            infos = archive.infolist()
            if not infos:
                raise PackageError(f"resource pack archive is empty: {pack_path}")
            declared_size = sum(max(info.file_size, 0) for info in infos)
            if declared_size > MAX_PACK_BYTES:
                raise PackageError(
                    f"resource pack uncompressed size {declared_size} exceeds "
                    f"limit {MAX_PACK_BYTES}"
                )
            for info in infos:
                raw_name = info.filename
                if raw_name == "__MACOSX" or raw_name.startswith("__MACOSX/"):
                    continue
                if info.flag_bits & 0x1:
                    raise PackageError(
                        f"resource pack contains an encrypted entry: {raw_name!r}"
                    )
                if info.is_dir():
                    continue
                normalized = normalize_archive_path(raw_name, "resource pack entry")
                if normalized != raw_name:
                    raise PackageError(
                        f"resource pack entry is not a normalized path: {raw_name!r}"
                    )
                if info.file_size > MAX_PACK_ENTRY_BYTES:
                    raise PackageError(
                        f"resource pack entry is too large ({info.file_size} bytes): "
                        f"{normalized}"
                    )
                if normalized in entries:
                    raise PackageError(
                        f"resource pack contains duplicate entry: {normalized}"
                    )
                entries[normalized] = archive.read(info)
            corrupt_entry = archive.testzip()
            if corrupt_entry is not None:
                raise PackageError(
                    f"resource pack entry failed CRC check: {corrupt_entry}"
                )
    except (OSError, zipfile.BadZipFile, RuntimeError) as error:
        raise PackageError(f"cannot read resource pack {pack_path}: {error}") from error

    if not entries:
        raise PackageError(f"resource pack contains no usable files: {pack_path}")

    manifest_bytes = entries.get(MANIFEST_NAME)
    if manifest_bytes is None:
        raise PackageError(
            f"resource pack manifest.json is missing from the archive root: {pack_path}"
        )
    try:
        pack_manifest = json.loads(manifest_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise PackageError(
            f"resource pack manifest.json is not valid UTF-8 JSON: {error}"
        ) from error
    if not isinstance(pack_manifest, dict):
        raise PackageError("resource pack manifest.json must contain a JSON object")

    header = pack_manifest.get("header")
    if not isinstance(header, dict):
        raise PackageError("resource pack manifest.json has no header object")
    uuid = header.get("uuid")
    if not isinstance(uuid, str) or not PACK_UUID_PATTERN.fullmatch(uuid.strip()):
        raise PackageError("resource pack header.uuid must be a UUID string")
    version = header.get("version")
    if (
        not isinstance(version, list)
        or len(version) < 3
        or any(
            isinstance(part, bool) or not isinstance(part, int) or part < 0
            for part in version
        )
    ):
        raise PackageError(
            "resource pack header.version must be an array of at least three integers"
        )
    modules = pack_manifest.get("modules")
    if not isinstance(modules, list) or not any(
        isinstance(module, dict) and module.get("type") == "resources"
        for module in modules
    ):
        raise PackageError(
            'resource pack manifest.json must declare a module with type "resources"'
        )

    return uuid.strip(), entries


def build_resource_pack_entries(pack_path: Path) -> dict[str, bytes]:
    """Bundle a .mcpack under resources/minecraft_resource_packs/<name>/."""
    folder = pack_path.name
    for suffix in (".mcpack", ".zip"):
        if folder.lower().endswith(suffix):
            folder = folder[: -len(suffix)]
            break
    if not MOD_NAME_PATTERN.fullmatch(folder):
        raise PackageError(
            f"resource pack file name {pack_path.name!r} does not yield a valid "
            "folder name"
        )

    _uuid, pack_entries = read_resource_pack(pack_path)
    prefix = f"{RESOURCE_PACKS_PREFIX}/{folder}/"
    return {prefix + name: data for name, data in pack_entries.items()}


def build_entries(
    library: Path,
    icon: Path,
    manifest: Manifest,
    resource_pack: Path | None = None,
) -> dict[str, bytes]:
    """Collect archive entries and verify that manifest references resolve."""
    if not library.is_file():
        raise PackageError(f"library not found: {library}")
    if not icon.is_file():
        raise PackageError(f"icon not found: {icon}")

    expected_library_name = PurePosixPath(manifest.entry).name
    if library.name != expected_library_name:
        raise PackageError(
            f"library filename {library.name!r} does not match manifest.entry "
            f"({expected_library_name!r})"
        )
    expected_icon_name = PurePosixPath(manifest.icon).name
    if icon.name != expected_icon_name:
        raise PackageError(
            f"icon filename {icon.name!r} does not match manifest.icon "
            f"({expected_icon_name!r})"
        )
    if icon.suffix.lower() != PurePosixPath(manifest.icon).suffix.lower():
        raise PackageError(
            f"icon extension {icon.suffix!r} does not match manifest.icon "
            f"({manifest.icon!r})"
        )

    library_bytes = library.read_bytes()
    if not library_bytes:
        raise PackageError(f"library is empty: {library}")

    icon_bytes = icon.read_bytes()
    dimensions = read_png_dimensions(icon_bytes, f"icon {icon}")
    if icon.suffix.lower() == ".png" and dimensions is None:
        raise PackageError(f"icon {icon} is not a valid PNG file")

    manifest_bytes = (
        json.dumps(manifest.raw, indent=2, ensure_ascii=False, sort_keys=False) + "\n"
    ).encode("utf-8")

    entries: dict[str, bytes] = {
        MANIFEST_NAME: manifest_bytes,
        manifest.entry: library_bytes,
        manifest.icon: icon_bytes,
    }

    if resource_pack is not None:
        bundled = build_resource_pack_entries(resource_pack)
        overlap = sorted(set(entries) & set(bundled))
        if overlap:
            raise PackageError(
                "resource pack entries collide with mod files: " + ", ".join(overlap)
            )
        entries.update(bundled)

    for path in manifest.overwrite_files:
        if path not in entries:
            raise PackageError(
                f"manifest.overwrite_files lists {path!r}, which is not in the archive"
            )
    for folder in manifest.overwrite_folders:
        prefix = folder + "/"
        if not any(name.startswith(prefix) for name in entries):
            raise PackageError(
                f"manifest.overwrite_folders lists {folder!r}, which has no archive entries"
            )

    return entries


def write_archive(output: Path, entries: Mapping[str, bytes]) -> None:
    """Write a deterministic ZIP atomically, keeping manifest.json first."""
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    ordered_names = [MANIFEST_NAME] + sorted(
        name for name in entries if name != MANIFEST_NAME
    )

    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=output.parent,
            prefix=output.name + ".",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary_path = Path(handle.name)

        with zipfile.ZipFile(
            temporary_path,
            mode="w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=9,
        ) as archive:
            for name in ordered_names:
                info = zipfile.ZipInfo(name, date_time=FIXED_ZIP_DATE_TIME)
                info.compress_type = zipfile.ZIP_DEFLATED
                info.create_system = 3  # Unix, keeps permissions stable.
                info.external_attr = FILE_MODE << 16
                archive.writestr(info, entries[name], compresslevel=9)

        os.replace(temporary_path, output)
        temporary_path = None
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink(missing_ok=True)


def verify_archive(
    archive_path: Path,
    manifest: Manifest,
    entries: Mapping[str, bytes],
) -> None:
    """Re-open the written archive and check every packaged byte."""
    try:
        with zipfile.ZipFile(archive_path, mode="r") as archive:
            names = archive.namelist()
            if len(names) != len(set(names)):
                raise PackageError("archive contains duplicate entries")
            if set(names) != set(entries):
                raise PackageError(
                    "archive entries do not match the expected file set: "
                    f"extra={sorted(set(names) - set(entries))}, "
                    f"missing={sorted(set(entries) - set(names))}"
                )
            if archive.testzip() is not None:
                raise PackageError("archive integrity check failed")

            for name in sorted(entries):
                info = archive.getinfo(name)
                if info.is_dir():
                    raise PackageError(f"archive entry is a directory: {name}")
                if tuple(info.date_time) != FIXED_ZIP_DATE_TIME:
                    raise PackageError(f"archive entry has unexpected timestamp: {name}")
                data = archive.read(name)
                if data != entries[name]:
                    raise PackageError(f"archive entry content mismatch: {name}")

            packaged_manifest = json.loads(
                archive.read(MANIFEST_NAME).decode("utf-8")
            )
            if packaged_manifest != manifest.raw:
                raise PackageError("packaged manifest does not match the input manifest")
            if archive.comment:
                raise PackageError("archive comment must be empty")
    except (OSError, zipfile.BadZipFile, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise PackageError(f"written archive failed verification: {error}") from error


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build a deterministic .mcmod from a manifest, library, and icon."
    )
    parser.add_argument("--manifest", required=True, type=Path, help="manifest.json source")
    parser.add_argument("--library", required=True, type=Path, help="built arm64 .so library")
    parser.add_argument("--icon", required=True, type=Path, help="mod icon image")
    parser.add_argument(
        "--resource-pack",
        type=Path,
        help=(
            "optional .mcpack to bundle under "
            "resources/minecraft_resource_packs/<file stem>/"
        ),
    )
    parser.add_argument("--output", required=True, type=Path, help="output .mcmod path")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        manifest = validate_manifest(load_manifest(args.manifest))
        entries = build_entries(
            args.library, args.icon, manifest, args.resource_pack
        )
        write_archive(args.output, entries)
        verify_archive(args.output, manifest, entries)
    except (PackageError, OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1

    print(
        f"Packaged {manifest.name} {manifest.raw['version']} -> {args.output} "
        f"({len(entries)} files, {args.output.stat().st_size} bytes)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
