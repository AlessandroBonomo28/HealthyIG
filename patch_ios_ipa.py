#!/usr/bin/env python3
"""Automated iOS IPA binary patcher for HealthyIG (Windows, Linux, macOS, WSL).

Replaces manual Linux VM + 7z + Ghidra patching by parsing ARM64 Mach-O string
sections directly, breaking toxic Instagram endpoints (Home, Explore, Reels,
and Reel chaining) in-place without shifting binary offsets, preserving POSIX
0755 executable permissions even when repacked on Windows, and optionally
injecting HealthyIGSideloadFix.dylib to solve the iOS force-quit logout issue.
"""

from __future__ import annotations

import argparse
import logging
import plistlib
import shutil
import struct
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile, ZipInfo

LOGGER = logging.getLogger("healthyig_ios")

EXECUTABLE_PATH = "Payload/Instagram.app/Instagram"
INFO_PLIST_PATH = "Payload/Instagram.app/Info.plist"
FRAMEWORKS_PREFIX = "Payload/Instagram.app/Frameworks/"

SIDELOAD_FIX_NAME = "HealthyIGSideloadFix.dylib"
SIDELOAD_FIX_ARCHIVE_PATH = f"{FRAMEWORKS_PREFIX}{SIDELOAD_FIX_NAME}"
SIDELOAD_FIX_MAIN_INSTALL_NAME = f"@executable_path/Frameworks/{SIDELOAD_FIX_NAME}"
SIDELOAD_FIX_EXT_INSTALL_NAME = (
    f"@executable_path/../../Frameworks/{SIDELOAD_FIX_NAME}"
)

EXTENSION_PREFIXES = (
    "Payload/Instagram.app/Extensions/",
    "Payload/Instagram.app/PlugIns/",
)
UNSUPPORTED_EXTENSION_POINTS = {
    "com.apple.usernotifications.content-extension",
    "com.apple.usernotifications.service",
}
UNSUPPORTED_EXTENSION_BUNDLE_IDS = {
    "com.burbn.instagram.lockscreencamera",
}

# Mach-O constants
MH_MAGIC_64 = 0xFEEDFACF
FAT_MAGIC = 0xCAFEBABE
FAT_MAGIC_64 = 0xCAFEBABF
CPU_TYPE_ARM64 = 0x0100000C
MH_DYLIB = 0x6

LC_LOAD_DYLIB = 0xC
LC_SEGMENT_64 = 0x19
LC_ENCRYPTION_INFO = 0x21
LC_ENCRYPTION_INFO_64 = 0x2C

S_ZEROFILL = 0x1
S_GB_ZEROFILL = 0xC
S_ATTR_PURE_INSTRUCTIONS = 0x80000000
S_ATTR_SOME_INSTRUCTIONS = 0x00000400

# Restrict patching to read-only string/constant sections so ARM64 machine code
# and Objective-C selector tables cannot be corrupted.
PATCHABLE_SECTION_NAMES = {
    "__cstring",
    "__const",
    "__ustring",
    "__rodata",
}

# Core 13 iOS endpoints from HealthyIG's Ghidra guide (matched without requiring
# a leading slash so both '/clips/...' and 'clips/...' routes are neutralized).
IOS_CLASSIC_ENDPOINTS: tuple[tuple[bytes, bytes], ...] = (
    (b"clips/discover/stream/", b"xlips/discover/stream/"),
    (b"clips/ads_discover_sync_flow/", b"xlips/ads_discover_sync_flow/"),
    (b"clips/discover/social/", b"xlips/discover/social/"),
    (b"clips/discover/", b"xlips/discover/"),
    (b"discover/interest_grid/clips/", b"xiscover/interest_grid/clips/"),
    (b"clips/trends_media_feed/", b"xlips/trends_media_feed/"),
    (b"clips/trend_only/", b"xlips/trend_only/"),
    (b"clips/trending_add_yours_prompts", b"xlips/trending_add_yours_prompts"),
    (
        b"discover/chaining_experience_contextual_ads/",
        b"xiscover/chaining_experience_contextual_ads/",
    ),
    (b"discover/chaining/", b"xiscover/chaining/"),
    (b"discover/topical_explore/", b"xiscover/topical_explore/"),
    (b"feed/injected_reels_media/", b"xeed/injected_reels_media/"),
    (b"feed/timeline", b"xeed/timeline"),
)

# Additional Reels/Explore endpoints from HealthyIG's script.sh that preserve
# Stories (feed/reels_tray/), DMs, Search, Profiles, and DM-shared Reels.
EXTRA_REELS_ENDPOINTS: tuple[tuple[bytes, bytes], ...] = (
    (b"discover/explore_clips/", b"xiscover/explore_clips/"),
    (b"discover/discover_similar_clips/", b"xiscover/discover_similar_clips/"),
    (b"clips/suggested_template", b"xlips/suggested_template"),
    (b"clips/recommended_label/", b"xlips/recommended_label/"),
    (b"clips/trend/", b"xlips/trend/"),
    (b"clips/home/", b"xlips/home/"),
    (b"clips/chaining/", b"xlips/chaining/"),
    (b"clips_media_feed/", b"xlips_media_feed/"),
    (b"/suggested_content/", b"/xuggested_content/"),
)

STORIES_ENDPOINT: tuple[bytes, bytes] = (
    b"feed/reels_tray/",
    b"xeed/reels_tray/",
)


@dataclass(frozen=True)
class MachOSection:
    """File-backed section inside a 64-bit ARM64 Mach-O slice."""

    segname: str
    sectname: str
    file_offset: int
    size: int
    flags: int


@dataclass(frozen=True)
class MachOInfo:
    """Parsed ARM64 Mach-O metadata."""

    slice_offset: int
    slice_size: int
    crypt_id: int
    sections: tuple[MachOSection, ...]


def find_arm64_slice(data: memoryview) -> tuple[int, int]:
    """Locate the ARM64 slice in a thin or Universal FAT Mach-O binary."""
    if len(data) < 32:
        raise ValueError("Binary is too small to be a valid Mach-O executable.")

    le_magic = struct.unpack_from("<I", data, 0)[0]
    if le_magic == MH_MAGIC_64:
        cpu_type = struct.unpack_from("<i", data, 4)[0]
        if cpu_type != CPU_TYPE_ARM64:
            raise ValueError(
                f"Unsupported Mach-O architecture (cputype=0x{cpu_type:x}); expected ARM64."
            )
        return 0, len(data)

    be_magic = struct.unpack_from(">I", data, 0)[0]
    if be_magic in (FAT_MAGIC, FAT_MAGIC_64):
        nfat_arch = struct.unpack_from(">I", data, 4)[0]
        cursor = 8
        for _ in range(nfat_arch):
            if be_magic == FAT_MAGIC:
                if cursor + 20 > len(data):
                    raise ValueError("Truncated FAT Mach-O header.")
                cpu_type, _, offset, size, _ = struct.unpack_from(">iiIII", data, cursor)
                cursor += 20
            else:
                if cursor + 32 > len(data):
                    raise ValueError("Truncated FAT64 Mach-O header.")
                cpu_type, _, offset, size, _, _ = struct.unpack_from(
                    ">iiQQII", data, cursor
                )
                cursor += 32

            if cpu_type == CPU_TYPE_ARM64:
                if offset + size > len(data):
                    raise ValueError("ARM64 slice exceeds FAT binary bounds.")
                return offset, size

        raise ValueError("No ARM64 slice found in Universal FAT binary.")

    raise ValueError(
        f"Unrecognized binary format (magic=0x{le_magic:08x}); expected ARM64 Mach-O."
    )


def inspect_macho(binary_bytes: bytearray) -> MachOInfo:
    """Parse Mach-O load commands to verify FairPlay decryption and map sections."""
    view = memoryview(binary_bytes)
    slice_offset, slice_size = find_arm64_slice(view)
    slice_end = slice_offset + slice_size

    magic, cpu_type, _, _, ncmds, sizeofcmds, _, _ = struct.unpack_from(
        "<IiiIIIII", view, slice_offset
    )
    if magic != MH_MAGIC_64 or cpu_type != CPU_TYPE_ARM64:
        raise ValueError("Selected slice is not a valid 64-bit ARM64 Mach-O.")

    cmd_cursor = slice_offset + 32
    cmd_end = cmd_cursor + sizeofcmds
    if cmd_end > slice_end:
        raise ValueError("Truncated Mach-O load commands table.")

    crypt_id = 0
    sections: list[MachOSection] = []

    for _ in range(ncmds):
        if cmd_cursor + 8 > cmd_end:
            raise ValueError("Incomplete Mach-O load command.")
        cmd, cmdsize = struct.unpack_from("<II", view, cmd_cursor)
        if cmdsize < 8 or cmd_cursor + cmdsize > cmd_end:
            raise ValueError(f"Invalid Mach-O load command size ({cmdsize}).")

        if cmd in (LC_ENCRYPTION_INFO, LC_ENCRYPTION_INFO_64):
            if cmdsize < 20:
                raise ValueError("Truncated LC_ENCRYPTION_INFO load command.")
            _, _, crypt_id = struct.unpack_from("<III", view, cmd_cursor + 8)

        elif cmd == LC_SEGMENT_64:
            if cmdsize < 72:
                raise ValueError("Truncated LC_SEGMENT_64 load command.")
            nsects = struct.unpack_from("<I", view, cmd_cursor + 64)[0]
            if 72 + nsects * 80 > cmdsize:
                raise ValueError("LC_SEGMENT_64 section table exceeds command size.")

            for idx in range(nsects):
                sect_base = cmd_cursor + 72 + idx * 80
                sectname = (
                    bytes(view[sect_base : sect_base + 16])
                    .split(b"\0", 1)[0]
                    .decode("ascii", "replace")
                )
                segname = (
                    bytes(view[sect_base + 16 : sect_base + 32])
                    .split(b"\0", 1)[0]
                    .decode("ascii", "replace")
                )
                size = struct.unpack_from("<Q", view, sect_base + 40)[0]
                rel_offset = struct.unpack_from("<I", view, sect_base + 48)[0]
                flags = struct.unpack_from("<I", view, sect_base + 64)[0]

                if (
                    rel_offset > 0
                    and size > 0
                    and (flags & 0xFF) not in (S_ZEROFILL, S_GB_ZEROFILL)
                ):
                    abs_offset = slice_offset + rel_offset
                    if abs_offset + size <= slice_end:
                        sections.append(
                            MachOSection(
                                segname=segname,
                                sectname=sectname,
                                file_offset=abs_offset,
                                size=size,
                                flags=flags,
                            )
                        )

        cmd_cursor += cmdsize

    return MachOInfo(
        slice_offset=slice_offset,
        slice_size=slice_size,
        crypt_id=crypt_id,
        sections=tuple(sections),
    )


def build_replacement_table(
    preset: str,
    keep_home: bool,
    block_stories: bool,
) -> list[tuple[bytes, bytes]]:
    """Build length-sorted, equal-length byte replacement pairs."""
    pairs: list[tuple[bytes, bytes]] = list(IOS_CLASSIC_ENDPOINTS)
    if preset == "healthyig-full":
        pairs.extend(EXTRA_REELS_ENDPOINTS)

    if keep_home:
        pairs = [
            (old, new)
            for (old, new) in pairs
            if old not in (b"feed/timeline", b"feed/injected_reels_media/")
        ]

    if block_stories:
        pairs.append(STORIES_ENDPOINT)

    for old, new in pairs:
        if len(old) != len(new):
            raise ValueError(
                f"Unsafe replacement {old!r} -> {new!r}: byte lengths must match."
            )

    pairs.sort(key=lambda item: len(item[0]), reverse=True)
    return pairs


def patch_macho_endpoints(
    binary_bytes: bytearray,
    replacements: list[tuple[bytes, bytes]],
) -> dict[str, int]:
    """Patch target API endpoints in-place inside non-executable string sections."""
    info = inspect_macho(binary_bytes)
    if info.crypt_id != 0:
        raise ValueError(
            f"Executable is FairPlay-encrypted (cryptid={info.crypt_id}). "
            "Please provide a decrypted Instagram IPA."
        )

    patchable_sections = [
        section
        for section in info.sections
        if (section.flags & (S_ATTR_PURE_INSTRUCTIONS | S_ATTR_SOME_INSTRUCTIONS)) == 0
        and section.sectname in PATCHABLE_SECTION_NAMES
    ]
    if not patchable_sections:
        raise ValueError("No patchable string sections found in Mach-O binary.")

    hit_counts: dict[str, int] = {}
    for section in patchable_sections:
        start = section.file_offset
        end = start + section.size
        chunk = bytes(binary_bytes[start:end])

        for old, new in replacements:
            search_pos = 0
            modified = False
            while True:
                idx = chunk.find(old, search_pos)
                if idx == -1:
                    break
                abs_pos = start + idx
                binary_bytes[abs_pos : abs_pos + len(new)] = new
                key = old.decode("ascii", "replace")
                hit_counts[key] = hit_counts.get(key, 0) + 1
                modified = True
                search_pos = idx + len(new)
            if modified:
                chunk = bytes(binary_bytes[start:end])

    return hit_counts


def validate_sideload_fix_dylib(dylib_path: Path) -> None:
    """Verify that the supplied runtime fix library is an ARM64 Mach-O dylib."""
    header = dylib_path.read_bytes()[:32]
    if len(header) != 32:
        raise ValueError(f"Truncated runtime fix dylib: {dylib_path}")
    magic, cpu_type, _, file_type, _, _, _, _ = struct.unpack("<IiiIIIII", header)
    if magic != MH_MAGIC_64 or cpu_type != CPU_TYPE_ARM64 or file_type != MH_DYLIB:
        raise ValueError(f"{dylib_path.name} is not a valid ARM64 Mach-O dylib.")


def inject_load_dylib(binary_bytes: bytearray, install_name: str) -> None:
    """Append an LC_LOAD_DYLIB command into Mach-O header padding."""
    info = inspect_macho(binary_bytes)
    if info.crypt_id != 0:
        raise ValueError("Cannot inject dylib into an encrypted executable.")

    base = info.slice_offset
    encoded_name = install_name.encode("utf-8") + b"\0"
    cmd_size = (24 + len(encoded_name) + 7) & ~7
    dylib_cmd = (
        struct.pack("<IIIIII", LC_LOAD_DYLIB, cmd_size, 24, 0, 0, 0) + encoded_name
    ).ljust(cmd_size, b"\0")

    _, _, _, _, ncmds, sizeofcmds, _, _ = struct.unpack_from(
        "<IiiIIIII", binary_bytes, base
    )
    cmd_area_start = base + 32
    cmd_area_end = cmd_area_start + sizeofcmds
    if encoded_name[:-1] in binary_bytes[cmd_area_start:cmd_area_end]:
        return

    min_section_offset = base + info.slice_size
    for section in info.sections:
        min_section_offset = min(min_section_offset, section.file_offset)

    new_cmd_end = cmd_area_end + cmd_size
    if new_cmd_end > min_section_offset:
        raise ValueError("Insufficient Mach-O header padding for LC_LOAD_DYLIB.")
    if any(binary_bytes[cmd_area_end:new_cmd_end]):
        raise ValueError("Mach-O load command padding is not empty.")

    binary_bytes[cmd_area_end:new_cmd_end] = dylib_cmd
    struct.pack_into("<II", binary_bytes, base + 16, ncmds + 1, sizeofcmds + cmd_size)


def ensure_posix_executable_attr(info: ZipInfo) -> ZipInfo:
    """Enforce Unix 0o100755 permissions on executables even when repacking on Windows."""
    cloned = ZipInfo(filename=info.filename, date_time=info.date_time)
    cloned.compress_type = info.compress_type or ZIP_DEFLATED
    cloned.comment = info.comment
    cloned.extra = info.extra
    cloned.internal_attr = info.internal_attr
    cloned.create_system = 3
    existing_mode = info.external_attr >> 16
    file_type_bits = existing_mode & 0o170000
    if file_type_bits == 0:
        file_type_bits = 0o100000
    perm_bits = (existing_mode & 0o7777) | 0o755
    cloned.external_attr = (file_type_bits | perm_bits) << 16
    return cloned


def discover_extension_bundles(source: ZipFile) -> list[dict[str, str]]:
    """Inspect embedded .appex Info.plist files to classify App Extensions."""
    bundles: list[dict[str, str]] = []
    for name in source.namelist():
        if not name.endswith(".appex/Info.plist") or not name.startswith(
            EXTENSION_PREFIXES
        ):
            continue
        try:
            plist_data = plistlib.loads(source.read(name))
        except plistlib.InvalidFileException as exc:
            raise ValueError(f"Invalid extension Info.plist: {name}") from exc

        executable = plist_data.get("CFBundleExecutable", "")
        if not isinstance(executable, str) or not executable:
            continue
        root = name.removesuffix("Info.plist")
        bundles.append(
            {
                "root": root,
                "bundle_id": str(plist_data.get("CFBundleIdentifier", "")),
                "executable": root + executable,
                "point": str(
                    plist_data.get("NSExtension", {}).get(
                        "NSExtensionPointIdentifier", ""
                    )
                ),
            }
        )
    return bundles


def is_framework_macho_candidate(entry_name: str) -> bool:
    """Identify embedded Mach-O framework binaries inside Payload/Instagram.app/Frameworks/."""
    if not entry_name.startswith(FRAMEWORKS_PREFIX) or entry_name.endswith("/"):
        return False
    relative = entry_name[len(FRAMEWORKS_PREFIX) :]
    if relative.endswith(".dylib") and "/" not in relative:
        return True
    parts = relative.split("/")
    if len(parts) == 2 and parts[0].endswith(".framework"):
        return parts[1] == parts[0].removesuffix(".framework")
    return False


def build_healthyig_ipa(
    input_ipa: Path,
    output_ipa: Path,
    preset: str = "healthyig-full",
    keep_home: bool = False,
    block_stories: bool = False,
    scan_frameworks: bool = True,
    sideload_fix_dylib: Path | None = None,
) -> dict[str, int]:
    """Patch a decrypted Instagram IPA and repack it cleanly for iOS sideloading."""
    input_ipa = input_ipa.resolve()
    output_ipa = output_ipa.resolve()
    if not input_ipa.is_file():
        raise FileNotFoundError(f"Source IPA not found: {input_ipa}")
    if input_ipa == output_ipa:
        raise ValueError("Input and output IPA paths must differ.")

    if sideload_fix_dylib is not None:
        sideload_fix_dylib = sideload_fix_dylib.resolve()
        if not sideload_fix_dylib.is_file():
            raise FileNotFoundError(
                f"Sideload fix dylib not found: {sideload_fix_dylib}"
            )
        validate_sideload_fix_dylib(sideload_fix_dylib)

    replacements = build_replacement_table(
        preset=preset,
        keep_home=keep_home,
        block_stories=block_stories,
    )
    output_ipa.parent.mkdir(parents=True, exist_ok=True)

    total_hits: dict[str, int] = {}
    patched_frameworks: dict[str, bytearray] = {}
    patched_extensions: dict[str, bytearray] = {}

    with tempfile.TemporaryDirectory(
        prefix=".healthyig-ios-", dir=output_ipa.parent
    ) as tmp_dir:
        staged_zip = Path(tmp_dir) / output_ipa.name

        try:
            with ZipFile(input_ipa, "r") as source:
                names = set(source.namelist())
                if EXECUTABLE_PATH not in names or INFO_PLIST_PATH not in names:
                    raise ValueError(
                        f"Invalid Instagram IPA: missing {EXECUTABLE_PATH} or {INFO_PLIST_PATH}."
                    )

                LOGGER.info("Inspecting and patching %s...", EXECUTABLE_PATH)
                main_binary = bytearray(source.read(EXECUTABLE_PATH))
                for key, count in patch_macho_endpoints(
                    main_binary, replacements
                ).items():
                    total_hits[key] = total_hits.get(key, 0) + count

                if scan_frameworks:
                    for name in sorted(names):
                        if not is_framework_macho_candidate(name):
                            continue
                        if name == SIDELOAD_FIX_ARCHIVE_PATH:
                            continue
                        fw_blob = bytearray(source.read(name))
                        try:
                            fw_hits = patch_macho_endpoints(fw_blob, replacements)
                        except ValueError:
                            continue
                        if fw_hits:
                            LOGGER.info(
                                "Patched %d endpoint(s) in %s",
                                sum(fw_hits.values()),
                                name,
                            )
                            patched_frameworks[name] = fw_blob
                            for key, count in fw_hits.items():
                                total_hits[key] = total_hits.get(key, 0) + count

                if not total_hits:
                    raise ValueError(
                        "No target API endpoints were found in the IPA binaries."
                    )

                removed_roots: set[str] = set()
                empty_ext_dirs: set[str] = set()
                if sideload_fix_dylib is None:
                    removed_roots.update(EXTENSION_PREFIXES)
                else:
                    inject_load_dylib(main_binary, SIDELOAD_FIX_MAIN_INSTALL_NAME)
                    ext_bundles = discover_extension_bundles(source)
                    removed_roots = {
                        b["root"]
                        for b in ext_bundles
                        if b["point"] in UNSUPPORTED_EXTENSION_POINTS
                        or b["bundle_id"] in UNSUPPORTED_EXTENSION_BUNDLE_IDS
                    }
                    kept_bundles = [
                        b for b in ext_bundles if b["root"] not in removed_roots
                    ]
                    empty_ext_dirs = {
                        prefix
                        for prefix in EXTENSION_PREFIXES
                        if not any(b["root"].startswith(prefix) for b in kept_bundles)
                    }
                    for bundle in kept_bundles:
                        ext_exec = bundle["executable"]
                        if ext_exec in names:
                            ext_blob = bytearray(source.read(ext_exec))
                            inject_load_dylib(ext_blob, SIDELOAD_FIX_EXT_INSTALL_NAME)
                            patched_extensions[ext_exec] = ext_blob

                removed_entries = 0
                LOGGER.info("Repacking IPA with POSIX 0755 executable permissions...")
                with ZipFile(staged_zip, "w", allowZip64=True) as target:
                    for info in source.infolist():
                        fname = info.filename
                        if fname == SIDELOAD_FIX_ARCHIVE_PATH:
                            continue
                        if fname in empty_ext_dirs or any(
                            fname.startswith(root) for root in removed_roots
                        ):
                            removed_entries += 1
                            continue
                        if fname == EXECUTABLE_PATH:
                            with target.open(
                                ensure_posix_executable_attr(info), "w"
                            ) as writer:
                                writer.write(main_binary)
                        elif fname in patched_frameworks:
                            with target.open(
                                ensure_posix_executable_attr(info), "w"
                            ) as writer:
                                writer.write(patched_frameworks[fname])
                        elif fname in patched_extensions:
                            with target.open(
                                ensure_posix_executable_attr(info), "w"
                            ) as writer:
                                writer.write(patched_extensions[fname])
                        elif info.is_dir():
                            target.writestr(info, b"")
                        else:
                            with (
                                source.open(info, "r") as reader,
                                target.open(info, "w") as writer,
                            ):
                                shutil.copyfileobj(reader, writer, length=1024 * 1024)

                    if sideload_fix_dylib is not None:
                        dylib_info = ZipInfo(SIDELOAD_FIX_ARCHIVE_PATH)
                        dylib_info.create_system = 3
                        dylib_info.compress_type = ZIP_DEFLATED
                        dylib_info.external_attr = 0o100755 << 16
                        with (
                            sideload_fix_dylib.open("rb") as reader,
                            target.open(dylib_info, "w") as writer,
                        ):
                            shutil.copyfileobj(reader, writer)
        except BadZipFile as exc:
            raise ValueError(f"Invalid IPA/ZIP archive: {exc}") from exc

        LOGGER.info("Verifying output IPA CRC integrity...")
        with ZipFile(staged_zip, "r") as verification:
            bad_entry = verification.testzip()
            if bad_entry is not None:
                raise ValueError(f"CRC validation failed on entry: {bad_entry}")

        staged_zip.replace(output_ipa)

    LOGGER.info(
        "Done! Patched %d occurrences across %d unique endpoints (removed %d extension entries).",
        sum(total_hits.values()),
        len(total_hits),
        removed_entries,
    )
    if sideload_fix_dylib is not None:
        LOGGER.info(
            "Injected %s (anti-logout fix) into main app and %d compatible extensions.",
            SIDELOAD_FIX_NAME,
            len(patched_extensions),
        )
    LOGGER.info("Output IPA: %s", output_ipa)
    return total_hits


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    parser = argparse.ArgumentParser(
        description=(
            "Automatically patch a decrypted Instagram iOS IPA for HealthyIG "
            "without needing a Linux VM or Ghidra."
        )
    )
    parser.add_argument("input_ipa", type=Path, help="Path to decrypted Instagram IPA")
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Output IPA path (default: HealthyIG-iOS.ipa alongside input)",
    )
    parser.add_argument(
        "--preset",
        choices=("healthyig-full", "ios-classic"),
        default="healthyig-full",
        help="Endpoint preset to neutralize (default: healthyig-full)",
    )
    parser.add_argument(
        "--keep-home",
        action="store_true",
        help="Keep Home feed active while blocking Explore and Reels",
    )
    parser.add_argument(
        "--block-stories",
        action="store_true",
        help="Also block the Stories tray (feed/reels_tray/)",
    )
    parser.add_argument(
        "--no-scan-frameworks",
        action="store_true",
        help="Only patch Payload/Instagram.app/Instagram without scanning Frameworks/",
    )
    parser.add_argument(
        "--sideload-fix",
        type=Path,
        default=None,
        help="Optional HealthyIGSideloadFix.dylib to fix the iOS force-quit logout issue (#7)",
    )
    parser.add_argument("-v", "--verbose", action="store_true", help="Verbose output")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="[%(levelname)s] %(message)s",
    )

    if args.output is not None:
        output_path = args.output
    else:
        suffix = "-NoLogout" if args.sideload_fix else ""
        output_path = args.input_ipa.resolve().parent / f"HealthyIG-iOS{suffix}.ipa"

    try:
        hits = build_healthyig_ipa(
            input_ipa=args.input_ipa,
            output_ipa=output_path,
            preset=args.preset,
            keep_home=args.keep_home,
            block_stories=args.block_stories,
            scan_frameworks=not args.no_scan_frameworks,
            sideload_fix_dylib=args.sideload_fix,
        )
        if args.verbose:
            for pattern, count in sorted(hits.items()):
                LOGGER.debug("  - %s : %d", pattern, count)
        return 0
    except (FileNotFoundError, OSError, ValueError) as exc:
        LOGGER.error("%s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
