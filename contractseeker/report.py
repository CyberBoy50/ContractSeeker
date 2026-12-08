"""Human, JSON and Markdown reports for ContractSeeker diffs."""

from __future__ import annotations

import json

from .differ import RULES

DISCLAIMER = (
    "AUTHORIZED USE ONLY — only test systems you own or have written "
    "permission to test. The operator alone is responsible."
)


def _grouped(result):
    groups = {"breaking": [], "warning": [], "info": []}
    for finding in result.findings:
        groups.setdefault(finding.severity, []).append(finding)
    return groups


def _header_lines(result):
    old_label = f"{result.old_title or 'API'} {result.old_version or ''}".strip()
    new_label = f"{result.new_title or 'API'} {result.new_version or ''}".strip()
    return old_label, new_label


def render_text(result) -> str:
    old_label, new_label = _header_lines(result)
    counts = result.counts()
    lines = [
        "ContractSeeker — OpenAPI breaking-change report",
        f"Old contract: {old_label}",
        f"New contract: {new_label}",
        "",
        f"Verdict: {result.verdict()}",
        f"Recommended version bump: {result.semver_recommendation()}",
        f"Findings: {counts['breaking']} breaking, {counts['warning']} warning, "
        f"{counts['info']} info",
        "",
    ]
    groups = _grouped(result)
    for severity, title in (("breaking", "BREAKING"), ("warning", "WARNING"), ("info", "INFO")):
        findings = groups.get(severity) or []
        if not findings:
            continue
        lines.append(f"== {title} ({len(findings)}) ==")
        for f in findings:
            rule_name = RULES.get(f.rule, ("", ""))[0]
            lines.append(f"[{f.rule} {rule_name}] {f.location}")
            lines.append(f"    {f.message}")
            if f.old is not None or f.new is not None:
                lines.append(f"    old: {f.old!r}  ->  new: {f.new!r}")
        lines.append("")
    if not result.findings:
        lines.append("No contract changes detected.")
        lines.append("")
    lines.append(DISCLAIMER)
    return "\n".join(lines)


def render_json(result) -> str:
    return json.dumps(result.to_dict(), indent=2, ensure_ascii=False)


def render_markdown(result) -> str:
    old_label, new_label = _header_lines(result)
    counts = result.counts()
    verdict = "🚨 Breaking changes found" if result.has_breaking else "✅ No breaking changes"
    lines = [
        "## ContractSeeker — API contract check",
        "",
        f"**{old_label} → {new_label}**",
        "",
        f"**Verdict:** {verdict} · **Recommended bump:** `{result.semver_recommendation()}`",
        "",
        "| Severity | Count |",
        "|---|---|",
        f"| Breaking | {counts['breaking']} |",
        f"| Warning | {counts['warning']} |",
        f"| Info | {counts['info']} |",
        "",
    ]
    groups = _grouped(result)
    for severity, title in (("breaking", "Breaking"), ("warning", "Warnings"), ("info", "Info")):
        findings = groups.get(severity) or []
        if not findings:
            continue
        lines.append(f"### {title}")
        lines.append("")
        lines.append("| Rule | Location | Change |")
        lines.append("|---|---|---|")
        for f in findings:
            rule_name = RULES.get(f.rule, ("", ""))[0]
            change = f.message.replace("|", "\\|")
            lines.append(f"| `{f.rule}` {rule_name} | `{f.location}` | {change} |")
        lines.append("")
    if not result.findings:
        lines.append("No contract changes detected.")
        lines.append("")
    lines.append(f"_{DISCLAIMER}_")
    return "\n".join(lines)
