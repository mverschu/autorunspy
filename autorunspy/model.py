"""Shared snapshot model for Autoruns output."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Entry:
    name: str
    image_path: str = ""
    launch_string: str = ""
    description: str = ""
    publisher: str = ""
    signer_status: str = "unknown"  # verified, not verified, unknown
    company: str = ""
    timestamp: str | None = None
    disabled: bool = False
    file_not_found: bool = False
    vt_detections: str = ""
    vt_permalink: str = ""
    flags: int | None = None
    key_name: str = ""
    profile: str = ""
    incomplete: bool = False

    def review_reason(self) -> str | None:
        """Why a reviewer should look at this entry, or None when it is unremarkable."""
        if self.file_not_found:
            return "file not found"
        if self.incomplete:
            return "incomplete"
        if self.signer_status == "not verified":
            return "not verified"
        if self.signer_status != "verified":
            return "no signer"
        return None


@dataclass
class Location:
    name: str
    timestamp: str | None = None
    entries: list[Entry] = field(default_factory=list)


@dataclass
class Category:
    name: str
    locations: list[Location] = field(default_factory=list)


@dataclass
class Snapshot:
    source: str
    product: str = "Autoruns"
    truncated: bool = False
    warnings: list[str] = field(default_factory=list)
    categories: list[Category] = field(default_factory=list)

    def iter_entries(self):
        for category in self.categories:
            for location in category.locations:
                for entry in location.entries:
                    yield category, location, entry

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "product": self.product,
            "truncated": self.truncated,
            "warnings": list(self.warnings),
            "categories": [
                {
                    "name": category.name,
                    "locations": [
                        {
                            "name": location.name,
                            "timestamp": location.timestamp,
                            "entries": [
                                {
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
                                for entry in location.entries
                            ],
                        }
                        for location in category.locations
                    ],
                }
                for category in self.categories
            ],
        }
