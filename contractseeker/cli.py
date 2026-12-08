"""Command-line interface for ContractSeeker.

Exit codes:
  0 — no findings at or above the --fail-on threshold
  1 — findings at or above the --fail-on threshold (CI gate tripped)
  2 — usage error or a spec could not be read/parsed
"""

from __future__ import annotations

import argparse
import sys

from . import __version__
from .differ import diff_specs
from .report import render_json, render_markdown, render_text
from .spec import SpecError, load_spec


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="contractseeker",
        description=(
            "Diff two OpenAPI 3.x contracts and report the changes that "
            "break existing API clients, with a semver bump recommendation."
        ),
    )
    parser.add_argument("old", help="baseline (old) OpenAPI spec, JSON or YAML")
    parser.add_argument("new", help="candidate (new) OpenAPI spec, JSON or YAML")
    parser.add_argument("--json", action="store_true",
                        help="print the report as JSON")
    parser.add_argument("--markdown", action="store_true",
                        help="print the report as Markdown (PR-comment ready)")
    parser.add_argument("--fail-on", choices=("breaking", "warning"),
                        default="breaking",
                        help="lowest severity that makes the exit code 1 "
                             "(default: breaking)")
    parser.add_argument("-o", "--output", metavar="FILE",
                        help="write the report to FILE instead of stdout")
    parser.add_argument("--version", action="version",
                        version=f"ContractSeeker {__version__}")
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        old_doc = load_spec(args.old)
        new_doc = load_spec(args.new)
    except SpecError as exc:
        print(f"contractseeker: error: {exc}", file=sys.stderr)
        return 2

    result = diff_specs(old_doc, new_doc)

    if args.json:
        report = render_json(result)
    elif args.markdown:
        report = render_markdown(result)
    else:
        report = render_text(result)

    if args.output:
        try:
            with open(args.output, "w", encoding="utf-8") as fh:
                fh.write(report + "\n")
        except OSError as exc:
            print(f"contractseeker: error: cannot write {args.output}: {exc}",
                  file=sys.stderr)
            return 2
    else:
        print(report)

    counts = result.counts()
    if args.fail_on == "breaking":
        return 1 if counts["breaking"] else 0
    return 1 if (counts["breaking"] or counts["warning"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
