"""Parse Autoruns .arn, CSV, and XML output into a Snapshot."""

from __future__ import annotations

import csv
import io
import struct
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

from autorunspy.cfb import OLE_MAGIC, CompoundFile, CompoundFileError, DirEntry
from autorunspy.model import Category, Entry, Location, Snapshot

# Autoruns 14 stores each string as a uint32 character count plus UTF-16LE text.
# Flag bit 1 is the disabled checkbox. Flag bit 8 marks a category header
# (Logon, Services, ...); every other node without an image path is the
# registry key, folder, or scheduler location that following entries belong to.
DISABLED_FLAG = 0x2
CATEGORY_FLAG = 0x100
FILE_NOT_FOUND_PREFIX = "file not found:"

_SIGNER_LABELS = (
    ("(Verified)", "verified"),
    ("(Not Verified)", "not verified"),
    ("(Not verified)", "not verified"),
    ("(Unsigned)", "not verified"),
)


class ParseError(Exception):
    pass


def load(path: str | Path) -> Snapshot:
    file_path = Path(path)
    try:
        data = file_path.read_bytes()
    except OSError as exc:
        raise ParseError(f"cannot read {file_path}: {exc}") from exc
    if not data:
        raise ParseError(f"{file_path} is empty")
    if data[:4] == b"ARN_":
        raise ParseError(
            "this is a pre-14 Autoruns .arn file. Re-save it with Autoruns 14 or later, "
            "or export CSV from autorunsc.exe."
        )
    if data[:8] == OLE_MAGIC:
        return _load_arn(file_path, data)
    text = _decode_text(data)
    stripped = text.lstrip("\ufeff \t\r\n")
    if stripped.startswith("<"):
        return _load_xml(file_path, stripped)
    return _load_csv(file_path, text)


def _decode_text(data: bytes) -> str:
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        return data.decode("utf-16")
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def _clean(value: str) -> str:
    return "".join(ch if ch == "\t" or ord(ch) >= 32 else " " for ch in value).strip()


def _decode_string(blob: bytes) -> str:
    if len(blob) < 4:
        return ""
    count = struct.unpack_from("<I", blob, 0)[0]
    available = (len(blob) - 4) // 2
    count = min(count, available)
    return _clean(blob[4 : 4 + count * 2].decode("utf-16le", "replace"))


def _decode_u32(blob: bytes) -> int | None:
    if len(blob) < 4:
        return None
    return struct.unpack_from("<I", blob, 0)[0]


def _decode_filetime(blob: bytes) -> str | None:
    if len(blob) < 8:
        return None
    filetime = struct.unpack_from("<Q", blob, 0)[0]
    if filetime == 0:
        return None
    try:
        seconds = (filetime - 116444736000000000) / 10_000_000
    except OverflowError:
        return None
    # Reject values that are not a plausible Windows timestamp.
    if seconds < 0 or seconds > 4_102_444_800:
        return None
    try:
        moment = datetime.fromtimestamp(seconds, timezone.utc)
    except (OverflowError, OSError, ValueError):
        return None
    return moment.strftime("%Y-%m-%d %H:%M:%S UTC")


def _split_signer(publisher: str) -> tuple[str, str]:
    for label, status in _SIGNER_LABELS:
        if publisher.startswith(label):
            return status, publisher[len(label) :].strip()
    if publisher:
        return "unknown", publisher
    return "unknown", ""


def _make_entry(
    *,
    name: str,
    image_path: str = "",
    launch_string: str = "",
    description: str = "",
    publisher: str = "",
    timestamp: str | None = None,
    disabled: bool = False,
    vt_detections: str = "",
    vt_permalink: str = "",
    flags: int | None = None,
    key_name: str = "",
    profile: str = "",
    company: str = "",
    incomplete: bool = False,
) -> Entry:
    publisher = _clean(publisher)
    status, signer_company = _split_signer(publisher)
    image_path = _clean(image_path)
    return Entry(
        name=_clean(name) or "(unnamed)",
        image_path=image_path,
        launch_string=_clean(launch_string),
        description=_clean(description),
        publisher=publisher,
        signer_status=status,
        company=_clean(company) or signer_company,
        timestamp=timestamp,
        disabled=disabled,
        file_not_found=image_path.lower().startswith(FILE_NOT_FOUND_PREFIX),
        vt_detections=_clean(vt_detections),
        vt_permalink=_clean(vt_permalink),
        flags=flags,
        key_name=_clean(key_name),
        profile=_clean(profile),
        incomplete=incomplete,
    )


def _load_arn(path: Path, data: bytes) -> Snapshot:
    try:
        compound = CompoundFile(data)
    except CompoundFileError as exc:
        raise ParseError(f"{path.name} is not a readable Autoruns file: {exc}") from exc

    by_index = {index: entry for index, entry in enumerate(compound.entries)}
    root_children, _missing = compound.walk(compound.entries[0].child)
    named = {compound.entries[index].name: compound.entries[index] for index in root_children}

    product = "Autoruns"
    header = named.get("Header")
    if header is not None and header.obj_type == 2:
        product = _decode_string(compound.read_stream(header)) or product

    items = named.get("Items")
    if items is None or items.obj_type != 1:
        raise ParseError(f"{path.name} does not contain an Autoruns Items stream")

    item_indexes, missing_links = compound.walk(items.child)
    if missing_links or not item_indexes:
        seen = set(item_indexes)
        for index, entry in enumerate(compound.entries):
            if entry.obj_type == 1 and entry.name.isdigit() and index not in seen:
                item_indexes.append(index)
                seen.add(index)
    item_indexes = [index for index in item_indexes if compound.entries[index].name.isdigit()]
    item_indexes.sort(key=lambda index: int(compound.entries[index].name))

    snapshot = Snapshot(
        source=str(path),
        product=product,
        truncated=compound.truncated,
        warnings=list(compound.warnings),
    )
    category: Category | None = None
    location: Location | None = None

    for index in item_indexes:
        fields = _read_item_fields(compound, by_index[index])
        flags = _decode_u32(fields.get("Flags", b"")) or 0
        name = _decode_string(fields.get("Name", b""))
        timestamp = _decode_filetime(fields.get("TimeStamp", b""))
        has_image = "ImagePath" in fields
        if not has_image and flags & CATEGORY_FLAG:
            category = Category(name=name or "(unnamed category)")
            snapshot.categories.append(category)
            location = None
            continue
        if not has_image:
            if category is None:
                category = Category(name="(ungrouped)")
                snapshot.categories.append(category)
            location = Location(name=name or "(unknown location)", timestamp=timestamp)
            category.locations.append(location)
            continue
        if category is None:
            category = Category(name="(ungrouped)")
            snapshot.categories.append(category)
        if location is None:
            location = Location(name="(unknown location)")
            category.locations.append(location)
        vt_count = _decode_u32(fields.get("VTDetectionRatio", b""))
        publisher = _decode_string(fields.get("Publisher", b""))
        location.entries.append(
            _make_entry(
                name=name,
                image_path=_decode_string(fields.get("ImagePath", b"")),
                launch_string=_decode_string(fields.get("AdditionalPath", b"")),
                description=_decode_string(fields.get("Description", b"")),
                publisher=publisher,
                timestamp=timestamp,
                disabled=bool(flags & DISABLED_FLAG),
                vt_detections="" if not vt_count else str(vt_count),
                vt_permalink=_decode_string(fields.get("VTPermaLink", b"")),
                flags=flags,
                key_name=_decode_string(fields.get("KeyOrValueName", b"")),
                incomplete=compound.truncated and "Publisher" not in fields,
            )
        )

    if compound.truncated and not snapshot.warnings:
        snapshot.warnings.append(
            "Autoruns file is incomplete; the listing stops where the file ends."
        )
    snapshot.truncated = compound.truncated
    return snapshot


def _read_item_fields(compound: CompoundFile, item: DirEntry) -> dict[str, bytes]:
    indexes, _missing = compound.walk(item.child)
    fields: dict[str, bytes] = {}
    for index in indexes:
        entry = compound.entries[index]
        if entry.obj_type != 2:
            continue
        fields[entry.name] = compound.read_stream(entry)
    return fields


def _load_csv(path: Path, text: str) -> Snapshot:
    sample = text[:4096]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",\t;")
    except csv.Error:
        dialect = csv.excel
    reader = csv.DictReader(io.StringIO(text), dialect=dialect)
    if not reader.fieldnames:
        raise ParseError(f"{path.name} has no CSV header")
    columns = {_normalise_header(name): name for name in reader.fieldnames if name}
    if "category" not in columns and "name" not in columns and "image_path" not in columns:
        raise ParseError(
            f"{path.name} is not Autoruns CSV output "
            "(expected columns such as Category, Entry, Image Path)"
        )

    def cell(row: dict[str, str | None], key: str) -> str:
        source = columns.get(key)
        if not source:
            return ""
        return _clean(row.get(source) or "")

    snapshot = Snapshot(source=str(path), product="Autoruns")
    category: Category | None = None
    location: Location | None = None
    category_name = ""
    location_name = ""
    for row in reader:
        if not any((value or "").strip() for value in row.values()):
            continue
        this_category = cell(row, "category") or "(ungrouped)"
        this_location = cell(row, "location") or "(unknown location)"
        if category is None or this_category != category_name:
            category = Category(name=this_category)
            snapshot.categories.append(category)
            category_name = this_category
            location = None
            location_name = ""
        if location is None or this_location != location_name:
            location = Location(name=this_location)
            category.locations.append(location)
            location_name = this_location
        enabled = cell(row, "enabled").lower()
        publisher = cell(row, "signer") or cell(row, "publisher")
        company = cell(row, "company")
        if not publisher and company:
            publisher = company
        location.entries.append(
            _make_entry(
                name=cell(row, "name"),
                image_path=cell(row, "image_path"),
                launch_string=cell(row, "launch_string"),
                description=cell(row, "description"),
                publisher=publisher,
                company=company,
                timestamp=cell(row, "timestamp") or None,
                disabled=enabled == "disabled",
                vt_detections=cell(row, "vt_detections"),
                vt_permalink=cell(row, "vt_permalink"),
                profile=cell(row, "profile"),
            )
        )
    if not snapshot.categories:
        raise ParseError(f"{path.name} has a header but no Autoruns rows")
    return snapshot


_HEADER_ALIASES = {
    "time": "timestamp",
    "timestamp": "timestamp",
    "entry location": "location",
    "entrylocation": "location",
    "location": "location",
    "entry": "name",
    "item name": "name",
    "itemname": "name",
    "name": "name",
    "enabled": "enabled",
    "category": "category",
    "profile": "profile",
    "description": "description",
    "company": "company",
    "signer": "signer",
    "publisher": "publisher",
    "image path": "image_path",
    "imagepath": "image_path",
    "launch string": "launch_string",
    "launchstring": "launch_string",
    "launch": "launch_string",
    "vt detection": "vt_detections",
    "vtdetection": "vt_detections",
    "vt permalink": "vt_permalink",
    "vtpermalink": "vt_permalink",
}


def _normalise_header(name: str) -> str:
    key = " ".join(name.replace("_", " ").strip().lower().split())
    return _HEADER_ALIASES.get(key, key.replace(" ", ""))


def _load_xml(path: Path, text: str) -> Snapshot:
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ParseError(f"{path.name} is not valid XML: {exc}") from exc
    items = [element for element in root.iter() if _local_name(element.tag) == "item"]
    if not items:
        raise ParseError(f"{path.name} XML does not contain Autoruns <item> entries")

    snapshot = Snapshot(source=str(path), product="Autoruns")
    category: Category | None = None
    location: Location | None = None
    category_name = ""
    location_name = ""
    for item in items:
        values = {_local_name(child.tag): _clean(child.text or "") for child in item}
        this_category = values.get("category") or "(ungrouped)"
        this_location = values.get("location") or values.get("entrylocation") or "(unknown location)"
        if category is None or this_category != category_name:
            category = Category(name=this_category)
            snapshot.categories.append(category)
            category_name = this_category
            location = None
            location_name = ""
        if location is None or this_location != location_name:
            location = Location(name=this_location)
            category.locations.append(location)
            location_name = this_location
        publisher = values.get("signer") or values.get("publisher") or values.get("company") or ""
        enabled = (values.get("enabled") or "").lower()
        location.entries.append(
            _make_entry(
                name=values.get("itemname") or values.get("entry") or values.get("name") or "",
                image_path=values.get("imagepath") or "",
                launch_string=values.get("launchstring") or values.get("launch") or "",
                description=values.get("description") or "",
                publisher=publisher,
                company=values.get("company") or "",
                timestamp=values.get("time") or values.get("timestamp") or None,
                disabled=enabled == "disabled",
                vt_detections=values.get("vtdetection") or "",
                vt_permalink=values.get("vtpermalink") or "",
                profile=values.get("profile") or "",
            )
        )
    return snapshot


def _local_name(tag: str) -> str:
    if "}" in tag:
        tag = tag.split("}", 1)[1]
    return tag.replace("_", "").lower()
