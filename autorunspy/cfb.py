"""Minimal Compound File Binary reader.

Autoruns 14+ stores a snapshot as an OLE compound document. Some of those
files (including copies that were cut short) advertise FAT sectors past the
end of the file, which makes stricter readers reject them. This reader
returns every stream it can actually reach and records that the file was short.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

OLE_MAGIC = bytes.fromhex("d0cf11e0a1b11ae1")
ENDOFCHAIN = 0xFFFFFFFE
FREESECT = 0xFFFFFFFF
MAXREGSECT = 0xFFFFFFFA

DIR_ENTRY_SIZE = 128


class CompoundFileError(Exception):
    pass


@dataclass
class DirEntry:
    name: str
    obj_type: int  # 0 empty, 1 storage, 2 stream, 5 root
    left: int
    right: int
    child: int
    start: int
    size: int


class CompoundFile:
    def __init__(self, data: bytes):
        if len(data) < 512 or data[:8] != OLE_MAGIC:
            raise CompoundFileError("not an OLE compound document")
        self.data = data
        self.warnings: list[str] = []
        self.truncated = False

        minor, major = struct.unpack_from("<HH", data, 0x18)
        byte_order, sector_shift, mini_shift = struct.unpack_from("<HHH", data, 0x1C)
        if byte_order != 0xFFFE:
            raise CompoundFileError("compound document is not little-endian")
        if major not in (3, 4) or not 7 <= sector_shift <= 12:
            raise CompoundFileError(f"unsupported compound document version {major}")
        self.major = major
        self.sector_size = 1 << sector_shift
        self.mini_size = 1 << mini_shift
        if self.sector_size < 512 or len(data) < self.sector_size:
            raise CompoundFileError("compound document is shorter than one sector")

        (
            _num_dir,
            self.num_fat,
            dir_start,
            _trans,
            self.mini_cutoff,
            mini_fat_start,
            self.num_mini_fat,
            difat_start,
            num_difat,
        ) = struct.unpack_from("<IIIIIIIII", data, 0x28)
        self.max_sector = (len(data) // self.sector_size) - 2
        self.fat = self._load_fat(difat_start, num_difat)
        self.entries = self._load_directory(dir_start)
        self.minifat = self._load_minifat(mini_fat_start)
        self.mini_stream = self._load_mini_stream()

    def sector_offset(self, sector: int) -> int:
        return (sector + 1) * self.sector_size

    def _note_truncated(self, _message: str) -> None:
        self.truncated = True
        if not self.warnings:
            self.warnings.append(
                "This file is shorter than the Autoruns snapshot it describes, "
                "so the listing stops early and later entries are missing."
            )

    def _read_sector(self, sector: int) -> bytes | None:
        if sector > self.max_sector:
            return None
        offset = self.sector_offset(sector)
        end = offset + self.sector_size
        if end > len(self.data):
            return None
        return self.data[offset:end]

    def _load_fat(self, difat_start: int, num_difat: int) -> list[int]:
        fat_sectors: list[int] = []
        for sector in struct.unpack_from("<109I", self.data, 0x4C):
            if sector == FREESECT or sector > MAXREGSECT:
                break
            fat_sectors.append(sector)

        next_difat = difat_start
        seen: set[int] = set()
        for _ in range(max(num_difat, 0)):
            if next_difat > MAXREGSECT or next_difat in seen:
                break
            seen.add(next_difat)
            blob = self._read_sector(next_difat)
            if blob is None:
                self._note_truncated(
                    "Compound file ends before its DIFAT sector; output may be incomplete."
                )
                break
            values = struct.unpack("<" + "I" * (self.sector_size // 4), blob)
            fat_sectors.extend(v for v in values[:-1] if v <= MAXREGSECT)
            next_difat = values[-1]

        if self.num_fat and len(fat_sectors) > self.num_fat:
            fat_sectors = fat_sectors[: self.num_fat]

        fat: list[int] = []
        missing = False
        for sector in fat_sectors:
            blob = self._read_sector(sector)
            if blob is None:
                missing = True
                break
            fat.extend(struct.unpack("<" + "I" * (self.sector_size // 4), blob))
        if missing:
            self._note_truncated(
                "Compound file ends before its allocation table; "
                "output includes only the entries that were saved."
            )
        return fat

    def _chain(self, start: int, table: list[int], limit: int | None = None) -> list[int]:
        sectors: list[int] = []
        seen: set[int] = set()
        sector = start
        while sector <= MAXREGSECT and (limit is None or len(sectors) < limit):
            if sector in seen or sector >= len(table):
                self._note_truncated(
                    "A sector chain inside the compound file is cut off."
                )
                break
            if table is self.fat and sector > self.max_sector:
                self._note_truncated(
                    "Compound file ends in the middle of a sector chain; "
                    "output includes only the entries that were saved."
                )
                break
            seen.add(sector)
            sectors.append(sector)
            sector = table[sector]
        return sectors

    def _load_directory(self, start: int) -> list[DirEntry]:
        entries: list[DirEntry] = []
        for sector in self._chain(start, self.fat):
            blob = self._read_sector(sector)
            if blob is None:
                break
            for offset in range(0, self.sector_size, DIR_ENTRY_SIZE):
                entries.append(self._parse_dir_entry(blob[offset : offset + DIR_ENTRY_SIZE]))
        if not entries or entries[0].obj_type != 5:
            raise CompoundFileError("compound document has no root entry")
        return entries

    def _parse_dir_entry(self, blob: bytes) -> DirEntry:
        name_len = struct.unpack_from("<H", blob, 64)[0]
        if 2 <= name_len <= 64 and name_len % 2 == 0:
            name = blob[: name_len - 2].decode("utf-16le", "replace")
        else:
            name = ""
        left, right, child = struct.unpack_from("<III", blob, 68)
        start = struct.unpack_from("<I", blob, 116)[0]
        if self.major >= 4:
            size = struct.unpack_from("<Q", blob, 120)[0]
        else:
            size = struct.unpack_from("<I", blob, 120)[0]
        return DirEntry(
            name=name,
            obj_type=blob[66],
            left=left,
            right=right,
            child=child,
            start=start,
            size=size,
        )

    def _load_minifat(self, start: int) -> list[int]:
        if start > MAXREGSECT or self.num_mini_fat == 0:
            return []
        minifat: list[int] = []
        for sector in self._chain(start, self.fat, limit=self.num_mini_fat):
            blob = self._read_sector(sector)
            if blob is None:
                break
            minifat.extend(struct.unpack("<" + "I" * (self.sector_size // 4), blob))
        return minifat

    def _load_mini_stream(self) -> bytes:
        root = self.entries[0]
        if root.size == 0 or root.start > MAXREGSECT:
            return b""
        parts: list[bytes] = []
        remaining = root.size
        for sector in self._chain(root.start, self.fat):
            blob = self._read_sector(sector)
            if blob is None:
                break
            parts.append(blob[:remaining])
            remaining -= len(parts[-1])
            if remaining <= 0:
                break
        data = b"".join(parts)
        if len(data) < root.size:
            self._note_truncated(
                "Compound file ends before the mini stream; some entry text is missing."
            )
        return data

    def walk(self, index: int) -> tuple[list[int], bool]:
        """Return red-black siblings under index, and whether a link ran off the directory."""
        found: list[int] = []
        seen: set[int] = set()
        missing = False

        def rec(current: int) -> None:
            nonlocal missing
            if current == FREESECT:
                return
            if current >= len(self.entries):
                missing = True
                return
            if current in seen:
                return
            seen.add(current)
            entry = self.entries[current]
            if entry.obj_type == 0:
                return
            rec(entry.left)
            found.append(current)
            rec(entry.right)

        rec(index)
        if missing:
            self._note_truncated(
                "Directory tree is incomplete; recovered entries are listed in saved order."
            )
        return found, missing

    def read_stream(self, entry: DirEntry) -> bytes:
        if entry.size == 0 or entry.start > MAXREGSECT:
            return b""
        if entry.obj_type != 5 and entry.size < self.mini_cutoff:
            return self._read_mini(entry.start, entry.size)
        return self._read_regular(entry.start, entry.size)

    def _read_regular(self, start: int, size: int) -> bytes:
        parts: list[bytes] = []
        remaining = size
        for sector in self._chain(start, self.fat):
            blob = self._read_sector(sector)
            if blob is None:
                break
            parts.append(blob[:remaining])
            remaining -= len(parts[-1])
            if remaining <= 0:
                break
        data = b"".join(parts)
        if len(data) < size:
            self._note_truncated("A stream was cut off at the end of the file.")
        return data

    def _read_mini(self, start: int, size: int) -> bytes:
        parts: list[bytes] = []
        remaining = size
        seen: set[int] = set()
        sector = start
        while remaining > 0 and sector <= MAXREGSECT:
            if sector in seen or sector >= len(self.minifat):
                self._note_truncated("A short text stream runs past the saved mini stream.")
                break
            offset = sector * self.mini_size
            if offset >= len(self.mini_stream):
                self._note_truncated("A short text stream runs past the saved mini stream.")
                break
            seen.add(sector)
            take = min(self.mini_size, remaining, len(self.mini_stream) - offset)
            parts.append(self.mini_stream[offset : offset + take])
            remaining -= take
            sector = self.minifat[sector]
        return b"".join(parts)
