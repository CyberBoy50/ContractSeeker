"""Data model for ContractSeeker findings."""

from __future__ import annotations

from dataclasses import dataclass, field

SEVERITIES = ("breaking", "warning", "info")


@dataclass
class Finding:
    rule: str          # e.g. "CS-022"
    severity: str      # "breaking" | "warning" | "info"
    location: str      # e.g. "GET /products/{id} -> response 200 -> property 'sku'"
    message: str
    old: object = None
    new: object = None

    def to_dict(self) -> dict:
        return {
            "rule": self.rule,
            "severity": self.severity,
            "location": self.location,
            "message": self.message,
            "old": _jsonable(self.old),
            "new": _jsonable(self.new),
        }


def _jsonable(value):
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    return str(value)


@dataclass
class DiffResult:
    old_title: str = ""
    old_version: str = ""
    new_title: str = ""
    new_version: str = ""
    findings: list = field(default_factory=list)

    def add(self, rule, severity, location, message, old=None, new=None):
        self.findings.append(
            Finding(rule=rule, severity=severity, location=location,
                    message=message, old=old, new=new)
        )

    def counts(self) -> dict:
        c = {"breaking": 0, "warning": 0, "info": 0}
        for f in self.findings:
            c[f.severity] = c.get(f.severity, 0) + 1
        return c

    @property
    def has_breaking(self) -> bool:
        return any(f.severity == "breaking" for f in self.findings)

    def semver_recommendation(self) -> str:
        """major if anything breaks, minor if anything risky/additive, else patch."""
        if self.has_breaking:
            return "major"
        if self.findings:
            return "minor"
        return "patch"

    def verdict(self) -> str:
        return "BREAKING CHANGES FOUND" if self.has_breaking else "NO BREAKING CHANGES"

    def to_dict(self) -> dict:
        return {
            "tool": "ContractSeeker",
            "old": {"title": self.old_title, "version": self.old_version},
            "new": {"title": self.new_title, "version": self.new_version},
            "verdict": self.verdict(),
            "semver_recommendation": self.semver_recommendation(),
            "counts": self.counts(),
            "findings": [f.to_dict() for f in self.findings],
        }
