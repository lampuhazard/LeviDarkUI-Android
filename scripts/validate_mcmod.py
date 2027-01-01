#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-only
"""Validate a .mcmod archive for LeviLauncher Android and the Preloader.

This checks more than LeviLauncher's own importer (FileHandler.checkMcmod):
archive layout, manifest schema, overwrite lists, and the arm64 ELF entry
library (AArch64, 16 KB page alignment, exported PLGetModRegistration symbol,
no text relocations, dynamic dependencies).

Only the Python standard library is used.
"""

from __future__ import annotations

import argparse
import json
import re
import struct
import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

MANIFEST_NAME = "manifest.json"
MOD_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
ICON_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp"})
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
REGISTRATION_SYMBOL = "PLGetModRegistration"
RESOURCE_PACKS_PREFIX = "resources/minecraft_resource_packs"
PACK_UUID_PATTERN = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)

MAX_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_ENTRY_BYTES = 32 * 1024 * 1024
MIN_PAGE_ALIGNMENT = 0x4000

# ET_DYN, EM_AARCH64
ELF_TYPE_SHARED = 3
ELF_MACHINE_AARCH64 = 183
SHT_DYNAMIC = 6
SHT_DYNSYM = 11
PT_LOAD = 1
DT_NULL = 0
DT_NEEDED = 1
DT_TEXTREL = 22
DT_FLAGS = 30
DF_TEXTREL = 0x4
STB_GLOBAL = 1
STB_WEAK = 2

KNOWN_SYSTEM_LIBRARIES = frozenset(
    {
        "libEGL.so",
        "libGLESv1_CM.so",
        "libGLESv2.so",
        "libGLESv3.so",
        "libOpenMAXAL.so",
        "libOpenSLES.so",
        "libaaudio.so",
        "libandroid.so",
        "libc.so",
        "libc++_shared.so",
        "libcamera2ndk.so",
        "libdl.so",
        "libjnigraphics.so",
        "liblog.so",
        "libm.so",
        "libmediandk.so",
        "libnativewindow.so",
        "libneuralnetworks.so",
        "libvulkan.so",
        "libz.so",
    }
)


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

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


@dataclass(frozen=True)
class ElfInfo:
    loads: tuple[int, ...]
    needed: tuple[str, ...]
    exports: frozenset[str]
    has_textrel: bool


def normalize_entry_path(value: object) -> str | None:
    """Mirror LeviLauncher's FileHandler.normalizeEntryPath()."""
    if not isinstance(value, str):
        return None
    normalized = value.strip().replace("\\", "/")
    if not normalized or normalized.startswith("/"):
        return None
    if any(part in ("", ".", "..") for part in normalized.split("/")):
        return None
    return normalized


def normalize_folder_path(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip().replace("\\", "/")
    while normalized.endswith("/"):
        normalized = normalized[:-1]
    return normalize_entry_path(normalized)


def load_archive(path: Path, report: Report) -> dict[str, bytes] | None:
    if not path.is_file():
        report.error(f"archive not found: {path}")
        return None
    if not zipfile.is_zipfile(path):
        report.error("file is not a ZIP archive")
        return None

    files: dict[str, bytes] = {}
    try:
        with zipfile.ZipFile(path, mode="r") as archive:
            infos = archive.infolist()
            if not infos:
                report.error("archive is empty")
                return None

            declared_size = sum(max(info.file_size, 0) for info in infos)
            if declared_size > MAX_ARCHIVE_BYTES:
                report.error(
                    f"archive uncompressed size {declared_size} exceeds "
                    f"limit {MAX_ARCHIVE_BYTES}"
                )
                return None

            for info in infos:
                raw_name = info.filename
                if raw_name == "__MACOSX" or raw_name.startswith("__MACOSX/"):
                    report.warn(f"ignoring macOS metadata entry: {raw_name}")
                    continue
                if info.flag_bits & 0x1:
                    report.error(f"encrypted entries are not supported: {raw_name}")
                    continue
                if info.is_dir():
                    report.warn(f"directory entries are ignored by the importer: {raw_name}")
                    continue

                normalized = normalize_entry_path(raw_name)
                if normalized is None:
                    report.error(f"unsafe archive path: {raw_name!r}")
                    continue
                if "\\" in raw_name:
                    report.warn(f"entry uses backslashes: {raw_name!r}")
                if info.file_size > MAX_ENTRY_BYTES:
                    report.error(f"entry is too large ({info.file_size} bytes): {normalized}")
                    continue
                if normalized in files:
                    report.error(f"duplicate archive entry: {normalized}")
                    continue

                files[normalized] = archive.read(info)

            corrupt_entry = archive.testzip()
            if corrupt_entry is not None:
                report.error(f"corrupt archive entry (CRC mismatch): {corrupt_entry}")
    except (OSError, zipfile.BadZipFile, RuntimeError) as error:
        report.error(f"cannot read archive: {error}")
        return None

    if files:
        report.ok(f"ZIP archive readable ({len(files)} files, {declared_size} bytes uncompressed)")
    if not files:
        report.error("archive contains no usable files")
        return None
    return files


def read_png_dimensions(data: bytes) -> tuple[int, int] | None:
    if not data.startswith(PNG_SIGNATURE):
        return None
    if len(data) < 24 or data[12:16] != b"IHDR":
        return None
    return struct.unpack(">II", data[16:24])


def read_string(blob: bytes, offset: int) -> str:
    if offset < 0 or offset >= len(blob):
        raise ValueError(f"string offset {offset} is outside the string table")
    end = blob.find(b"\x00", offset)
    if end < 0:
        end = len(blob)
    return blob[offset:end].decode("utf-8", errors="replace")


def parse_elf64_arm64(data: bytes) -> ElfInfo:
    """Parse the small subset of ELF64 needed for mod validation."""
    if len(data) < 64:
        raise ValueError("file is too small to be an ELF64 header")
    if data[:4] != b"\x7fELF":
        raise ValueError("missing ELF magic")
    if data[4] != 2:
        raise ValueError("not a 64-bit ELF file")
    if data[5] != 1:
        raise ValueError("not a little-endian ELF file")

    (
        elf_type,
        machine,
        _version,
        _entry,
        phoff,
        shoff,
        _flags,
        _ehsize,
        phentsize,
        phnum,
        shentsize,
        shnum,
        _shstrndx,
    ) = struct.unpack_from("<HHIQQQIHHHHHH", data, 16)

    if elf_type != ELF_TYPE_SHARED:
        raise ValueError(f"ELF type is {elf_type}, expected ET_DYN ({ELF_TYPE_SHARED})")
    if machine != ELF_MACHINE_AARCH64:
        raise ValueError(f"ELF machine is {machine}, expected AArch64 ({ELF_MACHINE_AARCH64})")

    loads: list[int] = []
    if phnum:
        if phentsize < 56:
            raise ValueError(f"invalid program header size: {phentsize}")
        for index in range(phnum):
            offset = phoff + index * phentsize
            if offset + 56 > len(data):
                raise ValueError("program header table is truncated")
            (
                p_type,
                _p_flags,
                _p_offset,
                _p_vaddr,
                _p_paddr,
                _p_filesz,
                _p_memsz,
                p_align,
            ) = struct.unpack_from("<IIQQQQQQ", data, offset)
            if p_type == PT_LOAD:
                loads.append(p_align)

    if shnum == 0:
        raise ValueError("ELF has no section headers")
    if shentsize < 64:
        raise ValueError(f"invalid section header size: {shentsize}")
    if shoff + shnum * shentsize > len(data):
        raise ValueError("section header table is truncated")

    sections: list[tuple[int, int, int, int, int, int]] = []
    for index in range(shnum):
        offset = shoff + index * shentsize
        (
            _name,
            sh_type,
            _sh_flags,
            _sh_addr,
            sh_offset,
            sh_size,
            sh_link,
            _sh_info,
            _sh_addralign,
            sh_entsize,
        ) = struct.unpack_from("<IIQQQQIIQQ", data, offset)
        sections.append((sh_type, sh_offset, sh_size, sh_link, sh_entsize, index))

    def section_bytes(section_index: int) -> bytes:
        sh_type, sh_offset, sh_size, _sh_link, _sh_entsize, _index = sections[section_index]
        if sh_offset + sh_size > len(data):
            raise ValueError(f"section {section_index} extends past end of file")
        return data[sh_offset : sh_offset + sh_size]

    needed: list[str] = []
    has_textrel = False
    exports: set[str] = set()

    for sh_type, sh_offset, sh_size, sh_link, sh_entsize, index in sections:
        if sh_type not in (SHT_DYNAMIC, SHT_DYNSYM):
            continue
        if sh_link >= len(sections):
            raise ValueError(f"section {index} links to invalid string table {sh_link}")
        strings = section_bytes(sh_link)
        if sh_offset + sh_size > len(data):
            raise ValueError(f"section {index} extends past end of file")

        if sh_type == SHT_DYNAMIC:
            entry_size = sh_entsize or 16
            if entry_size < 16:
                raise ValueError(f"invalid dynamic entry size: {entry_size}")
            for offset in range(sh_offset, sh_offset + sh_size, entry_size):
                if offset + 16 > len(data):
                    break
                tag, value = struct.unpack_from("<qQ", data, offset)
                if tag == DT_NULL:
                    break
                if tag == DT_NEEDED:
                    needed.append(read_string(strings, value))
                elif tag == DT_TEXTREL or (
                    tag == DT_FLAGS and (value & DF_TEXTREL)
                ):
                    has_textrel = True
        else:  # SHT_DYNSYM
            entry_size = sh_entsize or 24
            if entry_size < 24:
                raise ValueError(f"invalid dynamic symbol entry size: {entry_size}")
            for offset in range(sh_offset, sh_offset + sh_size, entry_size):
                if offset + 24 > len(data):
                    break
                st_name, st_info, _st_other, st_shndx, _st_value, _st_size = (
                    struct.unpack_from("<IBBHQQ", data, offset)
                )
                binding = st_info >> 4
                if st_shndx == 0 or binding not in (STB_GLOBAL, STB_WEAK):
                    continue
                if st_name:
                    exports.add(read_string(strings, st_name))

    return ElfInfo(
        loads=tuple(loads),
        needed=tuple(dict.fromkeys(needed)),
        exports=frozenset(exports),
        has_textrel=has_textrel,
    )


def validate_elf(entry_name: str, data: bytes, report: Report) -> None:
    try:
        info = parse_elf64_arm64(data)
    except ValueError as error:
        report.error(f"ELF checks for {entry_name}: {error}")
        return

    if not info.loads:
        report.error(f"ELF checks for {entry_name}: no PT_LOAD segments")
    else:
        alignments = sorted(set(info.loads))
        rendered = ", ".join(hex(value) for value in alignments)
        if min(alignments) < MIN_PAGE_ALIGNMENT:
            report.error(
                f"ELF checks for {entry_name}: PT_LOAD alignment {rendered} is not "
                "16 KB compatible"
            )
        else:
            report.ok(f"ELF is AArch64 ET_DYN with 16 KB-compatible alignment ({rendered})")

    if info.has_textrel:
        report.error(f"ELF checks for {entry_name}: text relocations are not allowed")
    else:
        report.ok("ELF has no text relocations")

    if REGISTRATION_SYMBOL in info.exports:
        report.ok(f"ELF exports {REGISTRATION_SYMBOL}")
    else:
        report.error(f"ELF does not export {REGISTRATION_SYMBOL}")

    if info.needed:
        report.info("ELF needed libraries: " + ", ".join(info.needed))
        unknown = sorted(
            library for library in info.needed if library not in KNOWN_SYSTEM_LIBRARIES
        )
        for library in unknown:
            report.warn(
                f"ELF needs library {library!r}; verify it exists in the game process"
            )
    else:
        report.warn("ELF declares no DT_NEEDED libraries")


def validate_manifest(files: dict[str, bytes], report: Report) -> dict | None:
    manifest_bytes = files.get(MANIFEST_NAME)
    if manifest_bytes is None:
        report.error("manifest.json is missing from the archive root")
        return None
    try:
        manifest = json.loads(manifest_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        report.error(f"manifest.json is not valid UTF-8 JSON: {error}")
        return None
    if not isinstance(manifest, dict):
        report.error("manifest.json must contain a JSON object")
        return None

    manifest_type = manifest.get("type")
    if manifest_type == "preload-native":
        report.ok('manifest.type is "preload-native"')
    else:
        report.error('manifest.type must be "preload-native"')

    name = manifest.get("name")
    if isinstance(name, str) and MOD_NAME_PATTERN.fullmatch(name):
        report.ok(f"manifest.name is a valid folder name: {name}")
    else:
        report.error(
            "manifest.name must match [A-Za-z0-9][A-Za-z0-9._-]*"
        )

    for key in ("author", "description", "version"):
        value = manifest.get(key)
        if isinstance(value, str) and value.strip():
            report.ok(f"manifest.{key} is present")
        else:
            report.error(f"manifest.{key} must be a non-empty string")

    versions = manifest.get("minecraft_versions")
    if versions is None:
        report.warn("manifest.minecraft_versions is missing")
    elif (
        isinstance(versions, list)
        and versions
        and all(isinstance(item, str) and item.strip() for item in versions)
    ):
        report.ok("manifest.minecraft_versions: " + ", ".join(versions))
    else:
        report.error("manifest.minecraft_versions must be a non-empty array of strings")

    entry = normalize_entry_path(manifest.get("entry"))
    if entry is None:
        report.error("manifest.entry is missing or not a safe relative path")
    elif not entry.endswith(".so"):
        report.error("manifest.entry must name a .so file")
    elif entry not in files:
        report.error(f"manifest.entry {entry!r} is not present in the archive")
    else:
        report.ok(f"manifest.entry resolves to {entry}")

    so_files = sorted(name for name in files if name.endswith(".so"))
    if len(so_files) != 1:
        report.error(f"archive must contain exactly one .so file, found {len(so_files)}")
    elif entry is not None and so_files[0] != entry:
        report.error(
            f"the only .so file is {so_files[0]!r} but manifest.entry is {entry!r}"
        )

    icon = manifest.get("icon")
    if icon is None:
        report.warn("manifest.icon is not set")
    else:
        normalized_icon = normalize_entry_path(icon)
        if normalized_icon is None:
            report.error("manifest.icon is not a safe relative path")
        elif normalized_icon not in files:
            report.error(f"manifest.icon {normalized_icon!r} is not present in the archive")
        elif PurePosixPath(normalized_icon).suffix.lower() not in ICON_EXTENSIONS:
            report.error(f"manifest.icon has an unsupported extension: {normalized_icon}")
        else:
            icon_bytes = files[normalized_icon]
            if normalized_icon.lower().endswith(".png"):
                dimensions = read_png_dimensions(icon_bytes)
                if dimensions is None:
                    report.error(f"manifest.icon {normalized_icon!r} is not a valid PNG")
                else:
                    report.ok(f"manifest.icon is {normalized_icon} ({dimensions[0]}x{dimensions[1]})")
            else:
                report.ok(f"manifest.icon is {normalized_icon}")

    overwrite_files = manifest.get("overwrite_files", [])
    if not isinstance(overwrite_files, list):
        report.error("manifest.overwrite_files must be an array of strings")
    else:
        seen: set[str] = set()
        for index, raw_path in enumerate(overwrite_files):
            path = normalize_entry_path(raw_path)
            if path is None:
                report.error(f"manifest.overwrite_files[{index}] is not a safe relative path")
            elif path in seen:
                report.error(f"manifest.overwrite_files has duplicate path: {path}")
            else:
                seen.add(path)
                if path not in files:
                    report.error(
                        f"manifest.overwrite_files[{index}] ({path}) is not in the archive"
                    )
        if overwrite_files and not any(
            error.startswith("manifest.overwrite_files") for error in report.errors
        ):
            report.ok(f"manifest.overwrite_files resolves ({len(overwrite_files)} entries)")

    overwrite_folders = manifest.get("overwrite_folders", [])
    if not isinstance(overwrite_folders, list):
        report.error("manifest.overwrite_folders must be an array of strings")
    else:
        seen_folders: set[str] = set()
        for index, raw_path in enumerate(overwrite_folders):
            folder = normalize_folder_path(raw_path)
            if folder is None:
                report.error(f"manifest.overwrite_folders[{index}] is not a safe relative path")
                continue
            if folder in seen_folders:
                report.error(f"manifest.overwrite_folders has duplicate path: {folder}")
                continue
            seen_folders.add(folder)
            prefix = folder + "/"
            if not any(path.startswith(prefix) for path in files):
                report.error(
                    f"manifest.overwrite_folders[{index}] ({folder}) has no archive entries"
                )
        if overwrite_folders and not any(
            error.startswith("manifest.overwrite_folders") for error in report.errors
        ):
            report.ok(f"manifest.overwrite_folders resolves ({len(overwrite_folders)} entries)")

        bundles_resources = any(
            path.startswith(RESOURCE_PACKS_PREFIX + "/") for path in files
        )
        if bundles_resources and RESOURCE_PACKS_PREFIX not in seen_folders:
            report.warn(
                f"bundled resource packs exist but manifest.overwrite_folders does not "
                f"list {RESOURCE_PACKS_PREFIX!r}; re-importing over an installed mod "
                "may keep stale pack files"
            )

    return manifest


def validate_bundled_resource_packs(files: dict[str, bytes], report: Report) -> None:
    """Validate packs under resources/minecraft_resource_packs/<folder>/."""
    prefix = RESOURCE_PACKS_PREFIX + "/"
    bundled = sorted(name for name in files if name.startswith(prefix))
    if not bundled:
        report.info("no bundled resource packs")
        return

    folders = sorted({name[len(prefix):].split("/", 1)[0] for name in bundled})
    for folder in folders:
        if not MOD_NAME_PATTERN.fullmatch(folder):
            report.error(f"bundled resource pack folder has an invalid name: {folder!r}")
            continue
        root = f"{prefix}{folder}/"
        if not any(name.startswith(root) for name in files):
            report.error(f"bundled resource pack {folder!r} has no files")
            continue
        pack_manifest_name = root + MANIFEST_NAME
        pack_manifest_bytes = files.get(pack_manifest_name)
        if pack_manifest_bytes is None:
            report.error(
                f"bundled resource pack {folder!r} is missing {pack_manifest_name}"
            )
            continue
        try:
            pack_manifest = json.loads(pack_manifest_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            report.error(
                f"bundled resource pack {folder!r} manifest.json is not valid UTF-8 JSON: "
                f"{error}"
            )
            continue
        if not isinstance(pack_manifest, dict):
            report.error(
                f"bundled resource pack {folder!r} manifest.json must contain an object"
            )
            continue

        header = pack_manifest.get("header")
        uuid = header.get("uuid") if isinstance(header, dict) else None
        version = header.get("version") if isinstance(header, dict) else None
        modules = pack_manifest.get("modules")
        problems: list[str] = []
        if not isinstance(uuid, str) or not PACK_UUID_PATTERN.fullmatch(uuid.strip()):
            problems.append("header.uuid must be a UUID string")
        if (
            not isinstance(version, list)
            or len(version) < 3
            or any(
                isinstance(part, bool) or not isinstance(part, int) or part < 0
                for part in version
            )
        ):
            problems.append("header.version must be an array of at least three integers")
        if not isinstance(modules, list) or not any(
            isinstance(module, dict) and module.get("type") == "resources"
            for module in modules
        ):
            problems.append('modules must include an entry with type "resources"')
        if problems:
            report.error(
                f"bundled resource pack {folder!r} manifest.json is invalid: "
                + "; ".join(problems)
            )
            continue

        pack_file_count = sum(
            1 for name in files if name.startswith(root) and name != pack_manifest_name
        )
        report.ok(
            f"bundled resource pack {folder}: uuid={uuid.strip()}, "
            f"{pack_file_count} files besides manifest.json"
        )


def validate(path: Path) -> Report:
    report = Report()
    print(f"Validating {path}")

    files = load_archive(path, report)
    if files is None:
        return report

    manifest = validate_manifest(files, report)
    if manifest is None:
        return report

    validate_bundled_resource_packs(files, report)

    entry = normalize_entry_path(manifest.get("entry"))
    if entry is not None and entry in files:
        validate_elf(entry, files[entry], report)

    return report


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Validate a .mcmod archive for LeviLauncher Android."
    )
    parser.add_argument("archive", type=Path, help="path to the .mcmod file")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    report = validate(args.archive)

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
