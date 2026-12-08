# ContractSeeker

**Catch the API change that breaks your clients — before you merge it.**

Your backend ships v2 of the API. A field disappears from a response, a request property quietly becomes required, an enum value your mobile app sends is no longer accepted — and production clients start failing. ContractSeeker diffs two OpenAPI 3.x contracts (old vs new) and reports every change that would break an existing client, judged directionally:

- **Requests**: the new contract must accept everything the old one did. Narrowing what the server accepts (new required fields, removed enum values, tighter limits) is breaking; widening it is safe.
- **Responses**: the new contract must stay inside the old guarantees. Widening what the server may return (new enum values, new nulls, removed fields) is breaking; narrowing it is safe.

That direction logic is why `integer -> number` is safe in a request but breaking in a response, and why removing an enum value breaks requests while adding one breaks responses. Every finding carries a numbered rule, a severity, the exact location (`POST /orders -> request body -> property 'quantity'`), and the old vs new values.

- **48 numbered rules (CS-001 … CS-048)** covering paths, operations, parameters, request/response schemas, media types, status codes, headers, security schemes and requirements, servers, deprecations and version bumps
- **Local `$ref` resolution** with cycle protection — shared component schemas are compared at every operation that uses them, so impact is never hidden behind a component
- **`allOf` merging**, `readOnly`/`writeOnly` awareness, path-parameter rename detection (`/users/{id}` -> `/users/{userId}` is not breaking)
- **JSON and YAML specs** — YAML is parsed by a built-in subset parser (nested maps/lists, flow style, block scalars, anchors), so there is still nothing to install
- **Semver bump recommendation** (major / minor / patch) plus a warning when the declared `info.version` bump is smaller than the changes need
- **CI gate**: exit code `0` clean, `1` breaking (or `--fail-on warning`), `2` unreadable spec; `--json` for machines, `--markdown` for PR comments
- **Zero dependencies**: Python 3.10+ standard library only — nothing to `pip install`, fully offline

## Upstream

ContractSeeker is an independent upgrade inspired by **himanshu5trpth/api-prenup** (MIT License) — an OpenAPI breaking-change catcher. ContractSeeker keeps the "diff the contract before you ship it" idea, rewrites it from scratch in dependency-free Python, and adds directional request/response semantics across 48 numbered rules, per-operation `$ref` impact tracing, a built-in YAML parser, semver bump advice with a declared-version check, and Markdown PR reports. **No upstream code is copied** — every rule, parser and report line here is original.

## Quick start (step by step)

You need: Python 3.10 or newer. Nothing else — no `pip install`, no API key, fully offline. ContractSeeker only **reads** your spec files; it never calls your API.

**Step 1 — Download the tool**

```bash
git clone https://github.com/CyberBoy50/ContractSeeker.git
cd ContractSeeker
```

**Step 2 — Check it runs**

```bash
python3 -m contractseeker --version
```

You should see:

```
ContractSeeker 1.0.0
```

**Step 3 — Run the included example**

The `examples/` folder ships a small Shop API in two versions. `shop-v2.json` deliberately contains breaking changes (a removed operation, a removed response field, a new required request field, a dropped auth scheme, and more) plus a few safe ones:

```bash
python3 -m contractseeker examples/shop-v1.json examples/shop-v2.json
```

You should see (first lines; the full report lists all 30 findings):

```
ContractSeeker — OpenAPI breaking-change report
Old contract: Shop API 1.4.0
New contract: Shop API 1.5.0

Verdict: BREAKING CHANGES FOUND
Recommended version bump: major
Findings: 23 breaking, 2 warning, 5 info

== BREAKING (23) ==
[CS-037 security-scheme-removed] components.securitySchemes.apiKey
    security scheme 'apiKey' was removed; clients authenticating with it can no longer call secured operations
    old: 'apiKey'  ->  new: None
[CS-040 security-requirement-added] POST /orders
    the operation now requires credentials that existing clients may not hold (security requirement tightened)
    old: [['apiKey']]  ->  new: [['oauth2']]
[CS-029 enum-changed] POST /orders -> request body -> property 'channel'
    enum values removed: ['partner']; clients sending them are now rejected
    old: ['partner']  ->  new: None
```

The command exits with code `1` because breaking changes were found — that is the CI gate working. Note the two warnings in the full report: the staging server URL was removed, and the declared version went `1.4.0 -> 1.5.0` (a minor bump) while the changes need a **major** bump.

**Step 4 — Run it on your own API**

Point it at your old and new specs (JSON or YAML, mix freely — `examples/shop-v1.yaml` is the same contract as `shop-v1.json` and produces the identical report):

```bash
python3 -m contractseeker path/to/openapi-v1.yaml path/to/openapi-v2.yaml
```

Exit code `0` means no breaking changes; `1` means breaking changes (add `--fail-on warning` to also fail on warnings); `2` means a spec could not be read or parsed. For a pull-request comment:

```bash
python3 -m contractseeker old.yaml new.yaml --markdown -o contract-report.md
```

For machine consumption:

```bash
python3 -m contractseeker old.yaml new.yaml --json
```

## Rules

Severity marked with `/` depends on direction or context (for example, removing a *required* parameter is breaking, removing an *optional* one is a warning).

| Rule | Name | Severity |
|---|---|---|
| CS-001 | path-removed | breaking |
| CS-002 | operation-removed | breaking |
| CS-003 | path-added | info |
| CS-004 | operation-added | info |
| CS-005 | path-parameter-renamed | info |
| CS-006 | parameter-removed | breaking/warning |
| CS-007 | parameter-added-required | breaking |
| CS-008 | parameter-added-optional | info |
| CS-009 | parameter-became-required | breaking |
| CS-010 | parameter-became-optional | info |
| CS-011 | parameter-location-changed | breaking |
| CS-012 | request-body-added | breaking/info |
| CS-013 | request-body-removed | breaking/warning |
| CS-014 | request-body-became-required | breaking |
| CS-015 | request-body-became-optional | info |
| CS-016 | media-type-removed | breaking |
| CS-017 | media-type-added | info |
| CS-018 | request-property-removed | breaking |
| CS-019 | request-property-added-required | breaking |
| CS-020 | request-property-added-optional | info |
| CS-021 | request-property-became-required | breaking |
| CS-022 | request-property-became-optional | info |
| CS-023 | response-property-removed | breaking |
| CS-024 | response-property-added | info |
| CS-025 | response-property-became-optional | breaking |
| CS-026 | response-property-became-required | info |
| CS-027 | type-changed | breaking/info |
| CS-028 | format-changed | breaking/warning/info |
| CS-029 | enum-changed | breaking/info |
| CS-030 | nullable-changed | breaking/info |
| CS-031 | constraint-changed | breaking/warning/info |
| CS-032 | additional-properties-changed | breaking/warning/info |
| CS-033 | response-status-removed | breaking |
| CS-034 | response-status-added | info |
| CS-035 | response-header-removed | breaking |
| CS-036 | response-header-added | info |
| CS-037 | security-scheme-removed | breaking |
| CS-038 | security-scheme-added | info |
| CS-039 | security-scheme-changed | warning |
| CS-040 | security-requirement-added | breaking |
| CS-041 | security-requirement-removed | warning |
| CS-042 | server-removed | warning |
| CS-043 | server-added | info |
| CS-044 | operation-deprecated | warning |
| CS-045 | composition-changed | warning |
| CS-046 | unresolved-reference | warning |
| CS-047 | version-bump-too-small | warning |
| CS-048 | operation-id-changed | warning |

## Use in CI

```yaml
- name: API contract check
  run: |
    git clone https://github.com/CyberBoy50/ContractSeeker.git
    PYTHONPATH=ContractSeeker python3 -m contractseeker openapi-main.yaml openapi-pr.yaml --markdown -o contract-report.md
```

The step fails (exit `1`) when a breaking change is introduced. Attach `contract-report.md` as a PR comment or build artifact so reviewers see exactly which clients break and why.

## Honest limits

- **Static spec diff only.** ContractSeeker compares contracts, not running servers. A server that drifts from its own spec, or changes behaviour without changing the spec, is invisible here.
- **`oneOf` / `anyOf` / `not` / `patternProperties` changes are flagged for manual review** (CS-045) instead of being matched variant-by-variant; a full JSON Schema solver is out of scope.
- **External `$ref`s** (URLs or other files) are not fetched — they are reported as CS-046 warnings and the referenced schema is skipped. Inline or bundle external refs first.
- **Property renames** appear as one removal plus one addition; the tool does not guess that `full_name` became `display_name`.
- **YAML support is a subset** (see `contractseeker/yamlmini.py`): multi-document files, complex keys and YAML tags raise a clear error rather than being guessed. Swagger 2.0 specs must be converted to OpenAPI 3.x first.
- A report with no breaking findings means "no breaking change detected in the compared surface" — it is not a proof that every client keeps working.

## Tests

124 tests, all passing:

```bash
python3 -m unittest discover -s tests
```

## License

MIT — see [LICENSE](LICENSE).

AUTHORIZED USE ONLY — only test systems you own or have written permission to test. The operator alone is responsible.
