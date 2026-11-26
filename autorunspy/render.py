"""Render a Snapshot as HTML, text, JSON, or CSV."""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass

from autorunspy.model import Entry, Snapshot

CSV_COLUMNS = [
    "category",
    "location",
    "entry",
    "disabled",
    "file_not_found",
    "signer_status",
    "publisher",
    "description",
    "image_path",
    "launch_string",
    "timestamp",
    "vt_detections",
    "vt_permalink",
    "flags",
    "key_name",
    "profile",
    "incomplete",
]


@dataclass
class RenderOptions:
    entries_only: bool = False
    highlights_only: bool = False
    no_highlights: bool = False
    categories: tuple[str, ...] = ()
    grep: str = ""
    unsigned_only: bool = False


def render(snapshot: Snapshot, fmt: str, options: RenderOptions | None = None) -> str:
    options = options or RenderOptions()
    if fmt == "json":
        return _render_json(snapshot, options)
    if fmt == "csv":
        return _render_csv(snapshot, options)
    if fmt == "text":
        return _render_text(snapshot, options)
    if fmt == "html":
        from autorunspy.htmlreport import render_html

        return render_html(snapshot, options)
    raise ValueError(f"unknown format {fmt}")


def _selected(snapshot: Snapshot, options: RenderOptions):
    needles = tuple(part.lower() for part in options.categories if part)
    grep = options.grep.lower()
    for category, location, entry in snapshot.iter_entries():
        if needles and not any(needle in category.name.lower() for needle in needles):
            continue
        if options.unsigned_only and entry.signer_status == "verified" and not entry.file_not_found:
            continue
        if grep:
            haystack = " ".join(
                [
                    category.name,
                    location.name,
                    entry.name,
                    entry.image_path,
                    entry.launch_string,
                    entry.description,
                    entry.publisher,
                    entry.company,
                    entry.key_name,
                ]
            ).lower()
            if grep not in haystack:
                continue
        yield category, location, entry


def _counts(snapshot: Snapshot) -> dict[str, int]:
    entries = list(snapshot.iter_entries())
    return {
        "entries": len(entries),
        "locations": sum(len(category.locations) for category in snapshot.categories),
        "categories": len(snapshot.categories),
        "not_verified": sum(1 for _, _, entry in entries if entry.signer_status == "not verified"),
        "file_not_found": sum(1 for _, _, entry in entries if entry.file_not_found),
        "no_signer": sum(
            1
            for _, _, entry in entries
            if entry.review_reason() == "no signer"
        ),
        "disabled": sum(1 for _, _, entry in entries if entry.disabled),
        "incomplete": sum(1 for _, _, entry in entries if entry.incomplete),
    }


def _render_text(snapshot: Snapshot, options: RenderOptions) -> str:
    selected = list(_selected(snapshot, options))
    counts = _counts(snapshot)
    lines: list[str] = []
    source_name = snapshot.source.rsplit("/", 1)[-1]
    lines.append(f"{snapshot.product}  {source_name}")
    lines.append(
        "entries {entries} | locations {locations} | categories {categories} | "
        "not verified {not_verified} | no signer {no_signer} | "
        "file not found {file_not_found} | disabled {disabled} | incomplete {incomplete}".format(**counts)
    )
    for warning in snapshot.warnings:
        lines.append(f"warning: {warning}")
    if _filtered(options):
        lines.append(f"showing {len(selected)} matching entries")
    lines.append("")

    if not options.no_highlights:
        lines.extend(_highlights(selected))
        if not options.highlights_only:
            lines.append("")

    if options.highlights_only:
        return "\n".join(lines).rstrip() + "\n"

    for category in snapshot.categories:
        if not _category_visible(category.name, selected, options):
            continue
        category_lines: list[str] = []
        for location in category.locations:
            entries = _location_entries(category, location, selected, options)
            if not entries and _hide_empty(options):
                continue
            header = location.name
            if location.timestamp:
                header += f"    key time {location.timestamp}"
            category_lines.append(header)
            if entries:
                for entry in entries:
                    category_lines.extend(_entry_lines(entry))
            else:
                category_lines.append("  (no entries)")
            category_lines.append("")
        if not category_lines:
            continue
        lines.append(category.name)
        lines.append("=" * max(len(category.name), 3))
        lines.extend(category_lines)
    return "\n".join(lines).rstrip() + "\n"


def _filtered(options: RenderOptions) -> bool:
    return bool(options.categories or options.grep or options.unsigned_only)


def _hide_empty(options: RenderOptions) -> bool:
    return options.entries_only or bool(options.grep or options.unsigned_only)


def _category_visible(name: str, selected, options: RenderOptions) -> bool:
    if options.categories and any(
        needle.lower() in name.lower() for needle in options.categories if needle
    ):
        return True
    if options.categories and not (options.grep or options.unsigned_only):
        return False
    if options.grep or options.unsigned_only:
        return any(category.name == name for category, _location, _entry in selected)
    return True


def _location_entries(category, location, selected, options: RenderOptions) -> list[Entry]:
    if options.grep or options.unsigned_only:
        return [entry for cat, loc, entry in selected if cat is category and loc is location]
    return list(location.entries)


def _entry_lines(entry: Entry) -> list[str]:
    marks: list[str] = []
    if entry.disabled:
        marks.append("disabled")
    if entry.file_not_found:
        marks.append("file not found")
    if entry.incomplete:
        marks.append("incomplete")
    title = entry.name
    if marks:
        title += "  [" + ", ".join(marks) + "]"
    lines = [f"  {title}"]
    if entry.image_path:
        lines.append(f"    image:       {entry.image_path}")
    launch = entry.launch_string
    if launch and launch != entry.image_path and launch != entry.name:
        lines.append(f"    launch:      {launch}")
    if entry.key_name and entry.key_name not in {entry.name, ",", ""}:
        lines.append(f"    value:       {entry.key_name}")
    if entry.description:
        lines.append(f"    description: {entry.description}")
    if entry.publisher:
        lines.append(f"    publisher:   {entry.publisher}")
    elif entry.company:
        lines.append(f"    publisher:   {entry.company}")
    if entry.timestamp:
        lines.append(f"    time:        {entry.timestamp}")
    if entry.vt_detections or entry.vt_permalink:
        vt = entry.vt_detections or "0"
        if entry.vt_permalink:
            vt += f"  {entry.vt_permalink}"
        lines.append(f"    virustotal:  {vt}")
    return lines


def _highlights(selected) -> list[str]:
    grouped: dict[str, list[tuple[str, str, Entry]]] = {
        "file not found": [],
        "not verified": [],
        "no signer": [],
        "incomplete": [],
    }
    for category, location, entry in selected:
        reason = entry.review_reason()
        if reason:
            grouped[reason].append((category.name, location.name, entry))
    total = sum(len(items) for items in grouped.values())
    lines = [f"Needs review ({total})", "------------"]
    if total == 0:
        lines.append("Nothing in this view is unsigned, missing a signer, or pointing at a missing file.")
        return lines
    for reason, items in grouped.items():
        if not items:
            continue
        lines.append(f"{reason}  {len(items)}")
        for category_name, location_name, entry in items:
            lines.append(f"  {category_name} | {location_name} | {entry.name}")
            if entry.image_path:
                lines.append(f"    {entry.image_path}")
            if entry.publisher:
                lines.append(f"    {entry.publisher}")
        lines.append("")
    return lines


def _render_json(snapshot: Snapshot, options: RenderOptions) -> str:
    if not _filtered(options):
        payload = snapshot.to_dict()
    else:
        categories: list[dict] = []
        current_cat = None
        current_loc = None
        for category, location, entry in _selected(snapshot, options):
            if current_cat is None or current_cat["name"] != category.name:
                current_cat = {"name": category.name, "locations": []}
                categories.append(current_cat)
                current_loc = None
            if current_loc is None or current_loc["name"] != location.name:
                current_loc = {
                    "name": location.name,
                    "timestamp": location.timestamp,
                    "entries": [],
                }
                current_cat["locations"].append(current_loc)
            current_loc["entries"].append(_entry_dict(entry))
        payload = snapshot.to_dict()
        payload["categories"] = categories
        payload["filtered"] = True
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def _entry_dict(entry: Entry) -> dict:
    return {
        "name": entry.name,
        "image_path": entry.image_path,
        "launch_string": entry.launch_string,
        "description": entry.description,
        "publisher": entry.publisher,
        "signer_status": entry.signer_status,
        "company": entry.company,
        "timestamp": entry.timestamp,
        "disabled": entry.disabled,
        "file_not_found": entry.file_not_found,
        "vt_detections": entry.vt_detections,
        "vt_permalink": entry.vt_permalink,
        "flags": entry.flags,
        "key_name": entry.key_name,
        "profile": entry.profile,
        "incomplete": entry.incomplete,
    }


def _render_csv(snapshot: Snapshot, options: RenderOptions) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for category, location, entry in _selected(snapshot, options):
        writer.writerow(
            {
                "category": category.name,
                "location": location.name,
                "entry": entry.name,
                "disabled": "yes" if entry.disabled else "no",
                "file_not_found": "yes" if entry.file_not_found else "no",
                "signer_status": entry.signer_status,
                "publisher": entry.publisher,
                "description": entry.description,
                "image_path": entry.image_path,
                "launch_string": entry.launch_string,
                "timestamp": entry.timestamp or "",
                "vt_detections": entry.vt_detections,
                "vt_permalink": entry.vt_permalink,
                "flags": "" if entry.flags is None else entry.flags,
                "key_name": entry.key_name,
                "profile": entry.profile,
                "incomplete": "yes" if entry.incomplete else "no",
            }
        )
    return buffer.getvalue()
