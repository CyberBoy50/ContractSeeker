"""ContractSeeker — OpenAPI 3.x breaking-change detector.

Diffs two OpenAPI contracts (old vs new) and reports every change that
would break existing API clients, with numbered rules, severities, a
semver bump recommendation and CI-friendly exit codes.

Zero dependencies: Python 3.10+ standard library only.
"""

__version__ = "1.0.0"
