"""Command line entry for reviewing Autoruns output on Linux.

Save a snapshot from autoruns64.exe with File, Save (Autoruns Data *.arn),
or export text from autorunsc.exe with -c (CSV) or -x (XML). Then:

    autorunspy snapshot.arn
    autorunspy snapshot.arn -o review.html
    autorunspy snapshot.arn -f text
    autorunspy snapshot.arn --category Logon
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from autorunspy.parse import ParseError, load
from autorunspy.render import RenderOptions, render


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="autorunspy",
        description=(
            "Read Sysinternals Autoruns output and print it for review on Linux. "
            "Accepts an Autoruns 14+ .arn save from autoruns64.exe, or CSV/XML from autorunsc.exe."
        ),
        epilog=(
            "examples:\n"
            "  autorunspy HOST.arn\n"
            "  autorunspy HOST.arn -o review.html\n"
            "  autorunspy HOST.arn --category Logon --entries-only\n"
            "  autorunspy HOST.arn -f text\n"
            "  autorunspy HOST.arn -f csv -o review.csv\n"
            "\n"
            "Install with pipx:\n"
            "  pipx install /path/to/AutoRunsPy\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("file", help="Autoruns .arn, .csv, or .xml output")
    parser.add_argument(
        "-f",
        "--format",
        choices=("html", "text", "json", "csv"),
        default="html",
        help="html is the Autoruns-style page (default). text, json, and csv are plain exports",
    )
    parser.add_argument(
        "-o",
        "--output",
        help="write the report to this path. HTML with no -o is saved as <name>.html in the current directory. Use - for stdout",
    )
    parser.add_argument(
        "--entries-only",
        action="store_true",
        help="hide locations that have no entries in this view",
    )
    parser.add_argument(
        "--highlights-only",
        action="store_true",
        help="print only the unsigned, no-signer, and file-not-found summary",
    )
    parser.add_argument(
        "--no-highlights",
        action="store_true",
        help="print the grouped listing without the review summary",
    )
    parser.add_argument(
        "--category",
        action="append",
        default=[],
        help="limit to categories whose name contains this text (repeatable)",
    )
    parser.add_argument(
        "--grep",
        default="",
        help="case-insensitive match against name, path, publisher, description, and location",
    )
    parser.add_argument(
        "--unsigned",
        action="store_true",
        help="limit to entries that are not verified, have no signer, or whose file was not found",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        snapshot = load(args.file)
    except ParseError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    options = RenderOptions(
        entries_only=args.entries_only,
        highlights_only=args.highlights_only,
        no_highlights=args.no_highlights,
        categories=tuple(args.category),
        grep=args.grep,
        unsigned_only=args.unsigned,
    )
    try:
        report = render(snapshot, args.format, options)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    destination = _destination(args)
    if destination is None:
        sys.stdout.write(report)
        return 0
    try:
        destination.write_text(report, encoding="utf-8")
    except OSError as exc:
        print(f"error: cannot write {destination}: {exc}", file=sys.stderr)
        return 1
    print(f"wrote {destination}", file=sys.stderr)
    for warning in snapshot.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    return 0


def _destination(args: argparse.Namespace) -> Path | None:
    if args.output == "-":
        return None
    if args.output:
        return Path(args.output)
    if args.format == "html":
        stem = Path(args.file).stem or "autoruns"
        return Path.cwd() / f"{stem}.html"
    return None


if __name__ == "__main__":
    raise SystemExit(main())
