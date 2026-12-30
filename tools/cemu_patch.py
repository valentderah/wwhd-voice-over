"""Compile cemu/cemu_mod.c for PPC32 and emit Cemu's patch_voiceover.asm.

Supports both USA (0005000010143500, CRC 0x475BD29F) and EU (0005000010143600, CRC 0xB7E748DE)
builds of The Legend of Zelda: The Wind Waker HD.

Can be imported by tools/build.py or run directly:
    python tools/cemu_patch.py --out build/cemu/WindWakerHD_VoiceOver/patch_voiceover.asm
"""
from __future__ import annotations

import argparse
import re
import struct
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

MOD = Path(__file__).resolve().parents[1]
SRC = MOD / "src"
CEMU_SRC = MOD / "cemu"
BUILD = MOD / "build"

CEMU_CFLAGS = [
    "--target=powerpc-unknown-eabi",
    "-mcpu=750",
    "-O2",
    "-ffreestanding",
    "-fno-builtin",
    "-nostdlib",
    "-fno-jump-tables",
    "-fno-common",
    "-fno-stack-protector",
    "-ffunction-sections",
    "-fdata-sections",
    "-std=c99",
    "-Wall",
    "-Wextra",
    "-Werror",
]

# ELF32 PPC relocation types
R_PPC_NONE = 0
R_PPC_ADDR32 = 1
R_PPC_ADDR16_LO = 4
R_PPC_ADDR16_HI = 5
R_PPC_ADDR16_HA = 6
R_PPC_REL24 = 10
R_PPC_PLTREL24 = 18

ALLOWED_IMPORT_LIBS = {"coreinit", "snd_core"}
COMPILER_LIBCALL_MAP = {
    "memcpy": ("coreinit", "memcpy"),
    "memmove": ("coreinit", "memmove"),
    "memset": ("coreinit", "memset"),
}

EXPORTED_FUNCS = {
    "_vo_hook_advance_typing",
    "cemu_message_only_typing",
    "cemu_on_picture_message",
    "cemu_heartbeat",
}

REGION_CODE_SYMS = {
    "_vo_game_advance_typing_orig",
    "_vo_game_message_status",
}

REGION_DATA_SYMS = {
    "_vo_game_message_core",
    "_vo_game_only_fast_factor",
    "_vo_game_sys_setting",
}

# Verified against ext/recomp/tools/recomp/builds/eu.json and cking.rpx
REGIONS = {
    "USA": {
        "group": "VoiceOverUSA",
        "crc": "0x475BD29F",
        "advance_typing": 0x026FCB00,
        "advance_typing_cont": 0x026FCB04,
        "msg_only_open": 0x026AEFF4,
        "msg_only_open_cont": 0x026AEFF8,
        "pic_set_number_call": 0x026BE688,
        "set_number": 0x025F6B18,
        "mesg_update": 0x025F77B0,
        "mesg_update_cont": 0x025F77B4,
        "message_status": 0x025F795C,
        "message_core": 0x101F4B5C,
        "only_fast_factor": 0x100FD0A8,
        "sys_setting": 0x101F4BAC,
    },
    "EU": {
        "group": "VoiceOverEU",
        "crc": "0xB7E748DE",
        "advance_typing": 0x026FD344,
        "advance_typing_cont": 0x026FD348,
        "msg_only_open": 0x026AF748,
        "msg_only_open_cont": 0x026AF74C,
        "pic_set_number_call": 0x026BEECC,
        "set_number": 0x025F6AD8,
        "mesg_update": 0x025F7770,
        "mesg_update_cont": 0x025F7774,
        "message_status": 0x025F791C,
        "message_core": 0x101F4B5C,
        "only_fast_factor": 0x100FD0B8,
        "sys_setting": 0x101F4BAC,
    },
}

DFORM_GPR_OPS = {
    14: "addi",
    32: "lwz",
    33: "lwzu",
    34: "lbz",
    35: "lbzu",
    36: "stw",
    37: "stwu",
    38: "stb",
    39: "stbu",
    40: "lhz",
    41: "lhzu",
    42: "lha",
    43: "lhau",
    44: "sth",
    45: "sthu",
}
DFORM_FPR_OPS = {
    48: "lfs",
    49: "lfsu",
    50: "lfd",
    51: "lfdu",
    52: "stfs",
    53: "stfsu",
    54: "stfd",
    55: "stfdu",
}

SHT_PROGBITS = 1
SHT_SYMTAB = 2
SHT_RELA = 4
SHT_NOBITS = 8
SHF_ALLOC = 0x2
SHF_EXECINSTR = 0x4
SHN_UNDEF = 0
STT_SECTION = 3


@dataclass
class Section:
    index: int
    name: str
    sh_type: int
    flags: int
    size: int
    align: int
    data: bytes


@dataclass
class Symbol:
    index: int
    name: str
    value: int
    size: int
    sym_type: int
    shndx: int


@dataclass
class Reloc:
    offset: int
    sym_idx: int
    rel_type: int
    addend: int


def _cstr(table: bytes, offset: int) -> str:
    end = table.find(b"\x00", offset)
    return table[offset:] .decode("ascii") if end < 0 else table[offset:end].decode("ascii")


def _align_up(value: int, align: int) -> int:
    if align <= 1:
        return value
    return (value + align - 1) & ~(align - 1)


def parse_elf32_be(raw: bytes) -> tuple[list[Section], list[Symbol], dict[int, list[Reloc]]]:
    if raw[:4] != b"\x7fELF" or raw[4] != 1 or raw[5] != 2:
        raise ValueError("Expected 32-bit big-endian ELF (elf32ppc)")
    e_shoff = struct.unpack_from(">I", raw, 32)[0]
    e_shentsize, e_shnum, e_shstrndx = struct.unpack_from(">HHH", raw, 46)

    raw_shdrs = []
    for i in range(e_shnum):
        off = e_shoff + i * e_shentsize
        raw_shdrs.append(struct.unpack_from(">IIIIIIIIII", raw, off))

    shstr_off, shstr_sz = raw_shdrs[e_shstrndx][4], raw_shdrs[e_shstrndx][5]
    shstrtab = raw[shstr_off:shstr_off + shstr_sz]

    sections: list[Section] = []
    symtab_sh = None
    for i, sh in enumerate(raw_shdrs):
        sh_name, sh_type, sh_flags, _addr, sh_offset, sh_size, sh_link, sh_info, sh_addralign, sh_entsize = sh
        name = _cstr(shstrtab, sh_name)
        data = b"" if sh_type == SHT_NOBITS else raw[sh_offset:sh_offset + sh_size]
        sections.append(Section(i, name, sh_type, sh_flags, sh_size, max(sh_addralign, 1), data))
        if sh_type == SHT_SYMTAB:
            symtab_sh = (sh_offset, sh_size, sh_link, sh_entsize)

    if symtab_sh is None:
        raise ValueError("ELF is missing .symtab")
    sym_off, sym_sz, str_idx, sym_entsize = symtab_sh
    str_sh = raw_shdrs[str_idx]
    strtab = raw[str_sh[4]:str_sh[4] + str_sh[5]]

    symbols: list[Symbol] = []
    count = sym_sz // sym_entsize
    for i in range(count):
        off = sym_off + i * sym_entsize
        st_name, st_value, st_size, st_info, _st_other, st_shndx = struct.unpack_from(">IIIBBH", raw, off)
        symbols.append(Symbol(i, _cstr(strtab, st_name), st_value, st_size, st_info & 0x0F, st_shndx))

    relocs: dict[int, list[Reloc]] = {}
    for sh in raw_shdrs:
        _name, sh_type, _flags, _addr, sh_offset, sh_size, _sh_link, sh_info, _align, sh_entsize = sh
        if sh_type != SHT_RELA:
            continue
        entries = []
        for pos in range(sh_offset, sh_offset + sh_size, sh_entsize):
            r_offset, r_info, r_addend = struct.unpack_from(">IIi", raw, pos)
            entries.append(Reloc(r_offset, r_info >> 8, r_info & 0xFF, r_addend))
        relocs[sh_info] = entries

    return sections, symbols, relocs


def _import_target(name: str) -> str | None:
    if name in COMPILER_LIBCALL_MAP:
        lib, fn = COMPILER_LIBCALL_MAP[name]
        return f"import.{lib}.{fn}"
    m = re.match(r"^import_([a-z0-9_]+?)_([A-Za-z0-9_]+)$", name)
    if not m:
        return None
    lib, fn = m.group(1), m.group(2)
    # Handle snd_core (underscore inside library name)
    if name.startswith("import_snd_core_"):
        lib, fn = "snd_core", name[len("import_snd_core_"):]
    if lib not in ALLOWED_IMPORT_LIBS:
        raise ValueError(f"Unsupported import library {lib!r} in symbol {name!r}")
    return f"import.{lib}.{fn}"


def _section_bucket(sec: Section) -> str | None:
    if not (sec.flags & SHF_ALLOC):
        return None
    if sec.sh_type == SHT_PROGBITS and (sec.flags & SHF_EXECINSTR):
        return "text"
    if sec.sh_type == SHT_NOBITS:
        return "bss"
    if sec.name.startswith(".rodata") or sec.name.startswith(".sdata2"):
        return "rodata"
    if sec.name.startswith(".data") or sec.name.startswith(".sdata"):
        return "data"
    raise ValueError(f"Unsupported allocatable ELF section {sec.name!r} (type={sec.sh_type}, flags={sec.flags:#x})")


def _decode_ha_insn(word: int, label: str) -> str:
    op = word >> 26
    rd = (word >> 21) & 0x1F
    ra = (word >> 16) & 0x1F
    if op != 15:
        raise ValueError(f"Unsupported R_PPC_ADDR16_HA instruction opcode {op} ({word:#010x})")
    if ra == 0:
        return f"    lis r{rd}, {label}@ha"
    return f"    addis r{rd}, r{ra}, {label}@ha"


def _decode_lo_insn(word: int, label: str) -> str:
    op = word >> 26
    rd = (word >> 21) & 0x1F
    ra = (word >> 16) & 0x1F
    if op == 14:
        return f"    addi r{rd}, r{ra}, {label}@l"
    if op in DFORM_GPR_OPS:
        return f"    {DFORM_GPR_OPS[op]} r{rd}, {label}@l(r{ra})"
    if op in DFORM_FPR_OPS:
        return f"    {DFORM_FPR_OPS[op]} f{rd}, {label}@l(r{ra})"
    raise ValueError(f"Unsupported R_PPC_ADDR16_LO instruction opcode {op} ({word:#010x})")


def _emit_data_bytes(lines: list[str], data: bytes, base_off: int, labels_at: dict[int, list[str]],
                     reloc_by_off: dict[int, Reloc], resolve_label, is_bss: bool) -> None:
    size = len(data)
    pos = 0
    while pos < size:
        for lbl in labels_at.get(base_off + pos, []):
            lines.append(f"{lbl}:")
        if pos in reloc_by_off:
            r = reloc_by_off[pos]
            if r.rel_type != R_PPC_ADDR32:
                raise ValueError(f"Unsupported data relocation type {r.rel_type} at offset {pos:#x}")
            target = resolve_label(r)
            lines.append(f"    .ptr {target}")
            pos += 4
            continue

        # Find next label or relocation offset within this section
        next_stop = size
        for off in labels_at:
            rel = off - base_off
            if pos < rel < next_stop:
                next_stop = rel
        for off in reloc_by_off:
            if pos < off < next_stop:
                next_stop = off

        chunk_len = next_stop - pos
        if is_bss:
            # Emit compact 4-byte zero words where aligned
            while chunk_len >= 4 and (pos % 4 == 0):
                lines.append("    .int 0")
                pos += 4
                chunk_len -= 4
            while chunk_len > 0:
                lines.append("    .byte 0")
                pos += 1
                chunk_len -= 1
        elif chunk_len >= 4 and (pos % 4 == 0):
            word = struct.unpack_from(">I", data, pos)[0]
            lines.append(f"    .int 0x{word:08X}")
            pos += 4
        else:
            b = data[pos]
            lines.append(f"    .byte 0x{b:02X}")
            pos += 1


def generate_patch_asm(elf_path: Path) -> str:
    raw = elf_path.read_bytes()
    sections, symbols, relocs = parse_elf32_be(raw)

    buckets: dict[str, list[Section]] = {"text": [], "rodata": [], "data": [], "bss": []}
    sec_by_idx = {s.index: s for s in sections}
    for s in sections:
        if s.size == 0:
            continue
        b = _section_bucket(s)
        if b is not None:
            buckets[b].append(s)

    # Assign contiguous offsets within the single codecave stream
    sec_base: dict[int, int] = {}
    stream_pos = 0
    for bname in ("text", "rodata", "data", "bss"):
        for s in buckets[bname]:
            align = max(s.align, 4)
            stream_pos = _align_up(stream_pos, align)
            sec_base[s.index] = stream_pos
            stream_pos += s.size
    total_stream = _align_up(stream_pos, 4)

    # Map stream offsets -> list of labels to emit
    labels_at: dict[int, list[str]] = {}
    internal_label_cache: dict[int, str] = {}
    used_extern_cfg_offsets: set[int] = set()

    def add_label(stream_off: int, name: str) -> None:
        lst = labels_at.setdefault(stream_off, [])
        if name not in lst:
            lst.append(name)

    def get_internal_label(stream_off: int) -> str:
        if stream_off not in internal_label_cache:
            name = f"_vo_l_{stream_off:04X}"
            internal_label_cache[stream_off] = name
            add_label(stream_off, name)
        return internal_label_cache[stream_off]

    # Seed exported entry point labels
    sym_by_name = {sym.name: sym for sym in symbols if sym.name}
    for fn in sorted(EXPORTED_FUNCS):
        if fn not in sym_by_name:
            raise ValueError(f"Missing exported hook function {fn!r} in {elf_path}")
        sym = sym_by_name[fn]
        if sym.shndx not in sec_base:
            raise ValueError(f"Exported function {fn!r} is not in an emitted section")
        add_label(sec_base[sym.shndx] + sym.value, fn)

    def resolve_target_label(r: Reloc) -> str:
        sym = symbols[r.sym_idx]
        if sym.shndx == SHN_UNDEF:
            if sym.name == "_vo_cfg":
                if r.addend not in (0, 4, 8, 12):
                    raise ValueError(f"Unexpected _vo_cfg offset {r.addend}")
                used_extern_cfg_offsets.add(r.addend)
                return f"_vo_cfg_{r.addend}"
            if sym.name in REGION_DATA_SYMS or sym.name in REGION_CODE_SYMS:
                if r.addend != 0:
                    raise ValueError(f"Unexpected non-zero addend {r.addend} on extern symbol {sym.name!r}")
                return sym.name
            imp = _import_target(sym.name)
            if imp is not None:
                if r.addend != 0:
                    raise ValueError(f"Unexpected non-zero addend {r.addend} on import {sym.name!r}")
                return imp
            raise ValueError(f"Unresolved external symbol {sym.name!r} (reloc type {r.rel_type}, addend {r.addend})")
        if sym.shndx not in sec_base:
            raise ValueError(f"Symbol {sym.name!r} refers to unemitted section {sym.shndx}")
        target_off = sec_base[sym.shndx] + sym.value + r.addend
        if target_off < 0 or target_off > total_stream:
            raise ValueError(f"Relocation target {target_off:#x} out of codecave bounds (0..{total_stream:#x})")
        return get_internal_label(target_off)

    # Pre-scan all relocations so every target offset has a label registered before emission
    for bname in ("text", "rodata", "data", "bss"):
        for s in buckets[bname]:
            for r in relocs.get(s.index, []):
                if r.rel_type == R_PPC_NONE:
                    continue
                if r.rel_type in (R_PPC_REL24, R_PPC_PLTREL24):
                    sym = symbols[r.sym_idx]
                    if sym.shndx == SHN_UNDEF:
                        if sym.name not in REGION_CODE_SYMS and _import_target(sym.name) is None:
                            raise ValueError(f"Unresolved branch target {sym.name!r}")
                    else:
                        if sym.shndx not in sec_base:
                            raise ValueError(f"Branch target {sym.name!r} in unemitted section {sym.shndx}")
                elif r.rel_type in (R_PPC_ADDR16_HA, R_PPC_ADDR16_LO, R_PPC_ADDR32):
                    resolve_target_label(r)
                else:
                    raise ValueError(f"Unsupported relocation type {r.rel_type} in section {s.name!r} at {r.offset:#x}")

    lines: list[str] = [
        "; Auto-generated by tools/cemu_patch.py from cemu/cemu_mod.c and src/voice_core.h",
        "; Do not edit by hand; run: python tools/build.py cemu",
        "",
        "[VoiceOverShared]",
        "moduleMatches = 0x475BD29F, 0xB7E748DE",
        "",
        ".origin = codecave",
        "",
        "; ---- compiled C runtime (text, rodata, data, bss) ----",
    ]

    cur = 0

    def emit_pad_to(target: int) -> None:
        nonlocal cur
        while cur < target:
            if (target - cur) >= 4 and (cur % 4 == 0):
                lines.append("    .int 0")
                cur += 4
            else:
                lines.append("    .byte 0")
                cur += 1

    # Emit .text
    for s in buckets["text"]:
        emit_pad_to(sec_base[s.index])
        if s.size % 4 != 0:
            raise ValueError(f"Text section {s.name!r} size {s.size} is not 4-byte aligned")
        # Map instruction word offsets -> relocation
        reloc_by_word: dict[int, Reloc] = {}
        for r in relocs.get(s.index, []):
            if r.rel_type == R_PPC_NONE:
                continue
            word_off = r.offset & ~3
            if word_off in reloc_by_word:
                raise ValueError(f"Multiple relocations on word {word_off:#x} in {s.name!r}")
            reloc_by_word[word_off] = r

        base = sec_base[s.index]
        for off in range(0, s.size, 4):
            stream_off = base + off
            for lbl in labels_at.get(stream_off, []):
                lines.append(f"{lbl}:")
            word = struct.unpack_from(">I", s.data, off)[0]
            r = reloc_by_word.get(off)
            if r is None:
                lines.append(f"    .int 0x{word:08X}")
            elif r.rel_type in (R_PPC_REL24, R_PPC_PLTREL24):
                sym = symbols[r.sym_idx]
                lk = word & 1
                aa = word & 2
                if aa:
                    raise ValueError(f"Unexpected absolute branch with REL24 in {s.name!r} at {off:#x}")
                if sym.shndx == SHN_UNDEF:
                    target = _import_target(sym.name) or sym.name
                    lines.append(f"    {'bl' if lk else 'b'} {target}")
                else:
                    target_off = sec_base[sym.shndx] + sym.value + r.addend
                    delta = target_off - stream_off
                    if delta < -(1 << 25) or delta >= (1 << 25) or (delta & 3):
                        raise ValueError(f"Internal REL24 out of range: delta={delta:#x}")
                    patched = (18 << 26) | (delta & 0x03FFFFFC) | lk
                    lines.append(f"    .int 0x{patched:08X}")
            elif r.rel_type == R_PPC_ADDR16_HA:
                lines.append(_decode_ha_insn(word, resolve_target_label(r)))
            elif r.rel_type == R_PPC_ADDR16_LO:
                lines.append(_decode_lo_insn(word, resolve_target_label(r)))
            else:
                raise ValueError(f"Unsupported .text reloc {r.rel_type} in {s.name!r} at {off:#x}")
            cur += 4

    # Emit .rodata, .data, .bss
    for bname in ("rodata", "data", "bss"):
        if buckets[bname]:
            lines.append("")
            lines.append(f"; ---- {bname} ----")
        for s in buckets[bname]:
            emit_pad_to(sec_base[s.index])
            reloc_by_off: dict[int, Reloc] = {}
            for r in relocs.get(s.index, []):
                if r.rel_type == R_PPC_NONE:
                    continue
                reloc_by_off[r.offset] = r
            payload = bytes(s.size) if bname == "bss" else s.data
            _emit_data_bytes(lines, payload, sec_base[s.index], labels_at, reloc_by_off,
                             resolve_target_label, is_bss=(bname == "bss"))
            cur += s.size

    emit_pad_to(total_stream)

    # Emit config block populated from rules.txt presets
    lines.extend([
        "",
        "; ---- configuration block (populated by rules.txt presets) ----",
        "_vo_cfg:",
        "_vo_cfg_0:",
        "    .int $volume",
        "_vo_cfg_4:",
        "    .int $sync_text",
        "_vo_cfg_8:",
        "    .int $fade_ms",
        "_vo_cfg_12:",
        "    .int $log_pages",
        "",
        "; ---- hook trampolines ----",
        "_vo_game_advance_typing_orig:",
        "    mr r8, r3",
        "    b _vo_game_advance_typing_cont",
        "",
        "_vo_hook_msg_only_open:",
        "    mflr r0",
        "    stwu r1, -16(r1)",
        "    stw r0, 12(r1)",
        "    stw r3, 8(r1)",
        "    bl cemu_message_only_typing",
        "    lwz r3, 8(r1)",
        "    lwz r0, 12(r1)",
        "    addi r1, r1, 16",
        "    mtlr r0",
        "    b _vo_game_msg_only_open_cont",
        "",
        "_vo_hook_picture_set_number:",
        "    mflr r0",
        "    stwu r1, -32(r1)",
        "    stw r0, 36(r1)",
        "    stw r3, 8(r1)",
        "    stw r4, 12(r1)",
        "    stw r5, 16(r1)",
        "    mr r3, r4",
        "    bl cemu_on_picture_message",
        "    lwz r3, 8(r1)",
        "    lwz r4, 12(r1)",
        "    lwz r5, 16(r1)",
        "    bl _vo_game_set_number",
        "    lwz r0, 36(r1)",
        "    addi r1, r1, 32",
        "    mtlr r0",
        "    blr",
        "",
        "_vo_hook_heartbeat:",
        "    mflr r0",
        "    stwu r1, -16(r1)",
        "    stw r0, 12(r1)",
        "    stw r3, 8(r1)",
        "    bl cemu_heartbeat",
        "    lwz r3, 8(r1)",
        "    lwz r0, 12(r1)",
        "    addi r1, r1, 16",
        "    mtlr r0",
        "    b _vo_game_mesg_update_cont",
        "",
    ])

    for region_name in ("USA", "EU"):
        r = REGIONS[region_name]
        lines.extend([
            f"[{r['group']}]",
            f"moduleMatches = {r['crc']}",
            f"0x{r['advance_typing']:08X} = b _vo_hook_advance_typing",
            f"0x{r['advance_typing_cont']:08X} = _vo_game_advance_typing_cont:",
            f"0x{r['msg_only_open']:08X} = b _vo_hook_msg_only_open",
            f"0x{r['msg_only_open_cont']:08X} = _vo_game_msg_only_open_cont:",
            f"0x{r['pic_set_number_call']:08X} = bl _vo_hook_picture_set_number",
            f"0x{r['set_number']:08X} = _vo_game_set_number:",
            f"0x{r['mesg_update']:08X} = b _vo_hook_heartbeat",
            f"0x{r['mesg_update_cont']:08X} = _vo_game_mesg_update_cont:",
            f"0x{r['message_status']:08X} = _vo_game_message_status:",
            f"0x{r['message_core']:08X} = _vo_game_message_core:",
            f"0x{r['only_fast_factor']:08X} = _vo_game_only_fast_factor:",
            f"0x{r['sys_setting']:08X} = _vo_game_sys_setting:",
            "",
        ])

    return "\n".join(lines)


def compile_and_generate(out_asm: Path, clang: str, lld: str, work_dir: Path | None = None) -> Path:
    work = work_dir or (BUILD / "cemu_work")
    work.mkdir(parents=True, exist_ok=True)
    obj = work / "cemu_mod.o"
    elf = work / "cemu_mod.elf"
    cmd_cc = [clang, *CEMU_CFLAGS, f"-I{SRC}", "-c", str(CEMU_SRC / "cemu_mod.c"), "-o", str(obj)]
    print(" ".join(cmd_cc))
    subprocess.run(cmd_cc, check=True)
    cmd_ld = [lld, "-m", "elf32ppc", "-r", str(obj), "-o", str(elf)]
    print(" ".join(cmd_ld))
    subprocess.run(cmd_ld, check=True)
    asm_text = generate_patch_asm(elf)
    out_asm.parent.mkdir(parents=True, exist_ok=True)
    out_asm.write_text(asm_text, encoding="utf-8", newline="\n")
    print(f"generated {out_asm} ({len(asm_text)} bytes)")
    return out_asm


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=BUILD / "cemu" / "WindWakerHD_VoiceOver" / "patch_voiceover.asm")
    parser.add_argument("--clang", default="clang")
    parser.add_argument("--lld", default="ld.lld")
    args = parser.parse_args(argv)
    compile_and_generate(args.out, args.clang, args.lld)
    return 0


if __name__ == "__main__":
    sys.exit(main())
