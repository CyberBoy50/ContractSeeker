"""Directional OpenAPI diff engine.

Compatibility is judged from the viewpoint of an existing client calling
the new server:

- **Requests**: the new contract must accept everything the old one did
  (new accepted set must be a superset of the old).
- **Responses**: the new contract must stay inside the old guarantees
  (new produced set must be a subset of the old).

Every finding carries a numbered rule (CS-001 ... CS-048), a severity
(``breaking`` / ``warning`` / ``info``), a location path, and the old vs
new values where that makes sense.
"""

from __future__ import annotations

from .models import DiffResult
from .spec import (
    deref,
    effective_properties,
    is_local_ref,
    merge_allof,
    normalize_path_template,
    normalized_type,
    path_template_vars,
    ref_of,
    spec_info,
)

HTTP_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")

RULES = {
    "CS-001": ("path-removed", "breaking"),
    "CS-002": ("operation-removed", "breaking"),
    "CS-003": ("path-added", "info"),
    "CS-004": ("operation-added", "info"),
    "CS-005": ("path-parameter-renamed", "info"),
    "CS-006": ("parameter-removed", "breaking/warning"),
    "CS-007": ("parameter-added-required", "breaking"),
    "CS-008": ("parameter-added-optional", "info"),
    "CS-009": ("parameter-became-required", "breaking"),
    "CS-010": ("parameter-became-optional", "info"),
    "CS-011": ("parameter-location-changed", "breaking"),
    "CS-012": ("request-body-added", "breaking/info"),
    "CS-013": ("request-body-removed", "breaking/warning"),
    "CS-014": ("request-body-became-required", "breaking"),
    "CS-015": ("request-body-became-optional", "info"),
    "CS-016": ("media-type-removed", "breaking"),
    "CS-017": ("media-type-added", "info"),
    "CS-018": ("request-property-removed", "breaking"),
    "CS-019": ("request-property-added-required", "breaking"),
    "CS-020": ("request-property-added-optional", "info"),
    "CS-021": ("request-property-became-required", "breaking"),
    "CS-022": ("request-property-became-optional", "info"),
    "CS-023": ("response-property-removed", "breaking"),
    "CS-024": ("response-property-added", "info"),
    "CS-025": ("response-property-became-optional", "breaking"),
    "CS-026": ("response-property-became-required", "info"),
    "CS-027": ("type-changed", "breaking/info"),
    "CS-028": ("format-changed", "breaking/warning/info"),
    "CS-029": ("enum-changed", "breaking/info"),
    "CS-030": ("nullable-changed", "breaking/info"),
    "CS-031": ("constraint-changed", "breaking/warning/info"),
    "CS-032": ("additional-properties-changed", "breaking/warning/info"),
    "CS-033": ("response-status-removed", "breaking"),
    "CS-034": ("response-status-added", "info"),
    "CS-035": ("response-header-removed", "breaking"),
    "CS-036": ("response-header-added", "info"),
    "CS-037": ("security-scheme-removed", "breaking"),
    "CS-038": ("security-scheme-added", "info"),
    "CS-039": ("security-scheme-changed", "warning"),
    "CS-040": ("security-requirement-added", "breaking"),
    "CS-041": ("security-requirement-removed", "warning"),
    "CS-042": ("server-removed", "warning"),
    "CS-043": ("server-added", "info"),
    "CS-044": ("operation-deprecated", "warning"),
    "CS-045": ("composition-changed", "warning"),
    "CS-046": ("unresolved-reference", "warning"),
    "CS-047": ("version-bump-too-small", "warning"),
    "CS-048": ("operation-id-changed", "warning"),
}


class _Ctx:
    def __init__(self, old_root, new_root, result: DiffResult):
        self.old_root = old_root
        self.new_root = new_root
        self.result = result
        self.warned_refs = set()

    def add(self, rule, severity, location, message, old=None, new=None):
        self.result.add(rule, severity, location, message, old=old, new=new)

    def deref_old(self, node, location):
        resolved, chain = deref(self.old_root, node)
        self._note_chain(chain, location, "old")
        return resolved, chain

    def deref_new(self, node, location):
        resolved, chain = deref(self.new_root, node)
        self._note_chain(chain, location, "new")
        return resolved, chain

    def _note_chain(self, chain, location, side):
        for ref in chain:
            if not is_local_ref(ref):
                key = (location, ref, side)
                if key not in self.warned_refs:
                    self.warned_refs.add(key)
                    self.add(
                        "CS-046", "warning", location,
                        f"external $ref {ref!r} in the {side} spec is not followed; "
                        "the referenced schema was not compared",
                        old=ref if side == "old" else None,
                        new=ref if side == "new" else None,
                    )


def diff_specs(old_doc: dict, new_doc: dict) -> DiffResult:
    result = DiffResult()
    result.old_title, result.old_version = spec_info(old_doc)
    result.new_title, result.new_version = spec_info(new_doc)
    ctx = _Ctx(old_doc, new_doc, result)

    _diff_servers(ctx, old_doc, new_doc)
    _diff_security_schemes(ctx, old_doc, new_doc)
    _diff_paths(ctx, old_doc, new_doc)
    _check_version_bump(ctx, result)
    return result


# ---------------------------------------------------------------------------
# Servers and security schemes
# ---------------------------------------------------------------------------

def _server_urls(doc):
    urls = []
    for server in doc.get("servers") or []:
        if isinstance(server, dict) and server.get("url"):
            urls.append(str(server["url"]).rstrip("/"))
    return urls


def _diff_servers(ctx, old_doc, new_doc):
    old_urls = _server_urls(old_doc)
    new_urls = _server_urls(new_doc)
    for url in old_urls:
        if url not in new_urls:
            ctx.add("CS-042", "warning", "servers",
                    f"server URL {url!r} was removed; clients pinned to it will fail",
                    old=url)
    for url in new_urls:
        if url not in old_urls:
            ctx.add("CS-043", "info", "servers",
                    f"server URL {url!r} was added", new=url)


def _security_schemes(doc):
    schemes = (doc.get("components") or {}).get("securitySchemes") or {}
    return schemes if isinstance(schemes, dict) else {}


def _diff_security_schemes(ctx, old_doc, new_doc):
    old_schemes = _security_schemes(old_doc)
    new_schemes = _security_schemes(new_doc)
    for name in old_schemes:
        if name not in new_schemes:
            ctx.add("CS-037", "breaking", f"components.securitySchemes.{name}",
                    f"security scheme {name!r} was removed; clients authenticating "
                    "with it can no longer call secured operations", old=name)
    for name in new_schemes:
        if name not in old_schemes:
            ctx.add("CS-038", "info", f"components.securitySchemes.{name}",
                    f"security scheme {name!r} was added", new=name)
    for name in old_schemes:
        if name in new_schemes and old_schemes[name] != new_schemes[name]:
            ctx.add("CS-039", "warning", f"components.securitySchemes.{name}",
                    f"security scheme {name!r} changed definition; verify existing "
                    "credentials still work",
                    old=old_schemes[name], new=new_schemes[name])


def _security_alternatives(security):
    """Normalize a security requirement list to a set of frozensets.

    ``None`` (absent) means "inherit"; an empty list means optional auth
    (one empty alternative). Returns None for inherit.
    """
    if security is None:
        return None
    alternatives = set()
    for requirement in security or []:
        if isinstance(requirement, dict):
            alternatives.add(frozenset(requirement.keys()))
    if not alternatives:
        alternatives.add(frozenset())
    return alternatives


def _diff_security(ctx, old_doc, new_doc, old_op, new_op, location):
    old_eff = _security_alternatives(old_op.get("security"))
    if old_eff is None:
        old_eff = _security_alternatives(old_doc.get("security")) or {frozenset()}
    new_eff = _security_alternatives(new_op.get("security"))
    if new_eff is None:
        new_eff = _security_alternatives(new_doc.get("security")) or {frozenset()}
    if old_eff == new_eff:
        return
    # Compatible iff every old alternative still has a satisfiable new one.
    compatible = all(any(b <= a for b in new_eff) for a in old_eff)
    if not compatible:
        ctx.add("CS-040", "breaking", location,
                "the operation now requires credentials that existing clients "
                "may not hold (security requirement tightened)",
                old=sorted(sorted(a) for a in old_eff),
                new=sorted(sorted(b) for b in new_eff))
    else:
        ctx.add("CS-041", "warning", location,
                "the operation's security requirement was relaxed; confirm this "
                "is intentional and not an accidental auth removal",
                old=sorted(sorted(a) for a in old_eff),
                new=sorted(sorted(b) for b in new_eff))


# ---------------------------------------------------------------------------
# Paths and operations
# ---------------------------------------------------------------------------

def _diff_paths(ctx, old_doc, new_doc):
    old_paths = old_doc.get("paths") or {}
    new_paths = new_doc.get("paths") or {}
    new_by_norm = {}
    for path in new_paths:
        new_by_norm.setdefault(normalize_path_template(str(path)), str(path))

    matched_new = set()
    for old_path in old_paths:
        old_path = str(old_path)
        if old_path in new_paths:
            new_path = old_path
        else:
            new_path = new_by_norm.get(normalize_path_template(old_path))
        if new_path is None:
            ctx.add("CS-001", "breaking", old_path,
                    f"path {old_path!r} was removed", old=old_path)
            continue
        matched_new.add(new_path)
        if new_path != old_path:
            ctx.add("CS-005", "info", old_path,
                    f"path parameter renamed: {old_path!r} -> {new_path!r} "
                    "(position unchanged, so wire calls still work; generated "
                    "clients may rename the argument)",
                    old=path_template_vars(old_path), new=path_template_vars(new_path))
        _diff_path_item(ctx, old_doc, new_doc,
                        old_paths[old_path], new_paths[new_path], old_path)

    for new_path in new_paths:
        if str(new_path) not in matched_new:
            ctx.add("CS-003", "info", str(new_path),
                    f"path {new_path!r} was added", new=str(new_path))


def _operations(path_item):
    ops = {}
    if isinstance(path_item, dict):
        for method in HTTP_METHODS:
            if isinstance(path_item.get(method), dict):
                ops[method] = path_item[method]
    return ops


def _diff_path_item(ctx, old_doc, new_doc, old_item, new_item, path):
    old_item, _ = ctx.deref_old(old_item, path)
    new_item, _ = ctx.deref_new(new_item, path)
    old_ops = _operations(old_item)
    new_ops = _operations(new_item)
    for method, old_op in old_ops.items():
        location = f"{method.upper()} {path}"
        if method not in new_ops:
            ctx.add("CS-002", "breaking", location,
                    f"operation {location} was removed", old=location)
            continue
        _diff_operation(ctx, old_doc, new_doc, old_item, new_item,
                        old_op, new_ops[method], location)
    for method in new_ops:
        if method not in old_ops:
            location = f"{method.upper()} {path}"
            ctx.add("CS-004", "info", location,
                    f"operation {location} was added", new=location)


def _diff_operation(ctx, old_doc, new_doc, old_item, new_item, old_op, new_op, location):
    old_op, _ = ctx.deref_old(old_op, location)
    new_op, _ = ctx.deref_new(new_op, location)
    if not isinstance(old_op, dict) or not isinstance(new_op, dict):
        return

    old_id = old_op.get("operationId")
    new_id = new_op.get("operationId")
    if old_id and new_id and old_id != new_id:
        ctx.add("CS-048", "warning", location,
                f"operationId changed {old_id!r} -> {new_id!r}; generated SDKs "
                "will rename the method", old=old_id, new=new_id)

    if new_op.get("deprecated") and not old_op.get("deprecated"):
        ctx.add("CS-044", "warning", location,
                "operation is now marked deprecated", new=True)

    _diff_security(ctx, old_doc, new_doc, old_op, new_op, location)
    _diff_parameters(ctx, old_item, new_item, old_op, new_op, location)
    _diff_request_body(ctx, old_op, new_op, location)
    _diff_responses(ctx, old_op, new_op, location)


# ---------------------------------------------------------------------------
# Parameters
# ---------------------------------------------------------------------------

def _effective_parameters(ctx, path_item, op, location, side):
    params = {}
    for source in (path_item.get("parameters") or [], op.get("parameters") or []):
        for raw in source:
            if side == "old":
                param, _ = ctx.deref_old(raw, location)
            else:
                param, _ = ctx.deref_new(raw, location)
            if isinstance(param, dict) and param.get("name") and param.get("in"):
                params[(str(param["name"]), str(param["in"]))] = param
    return params


def _diff_parameters(ctx, old_item, new_item, old_op, new_op, location):
    old_params = _effective_parameters(ctx, old_item, old_op, location, "old")
    new_params = _effective_parameters(ctx, new_item, new_op, location, "new")

    old_by_name = {}
    for (name, where), param in old_params.items():
        old_by_name.setdefault(name, []).append(where)
    new_by_name = {}
    for (name, where), param in new_params.items():
        new_by_name.setdefault(name, []).append(where)

    moved = set()
    for name in old_by_name:
        if name in new_by_name and set(old_by_name[name]) != set(new_by_name[name]):
            moved.add(name)
            ctx.add("CS-011", "breaking", f"{location} -> parameter {name!r}",
                    f"parameter {name!r} moved from {old_by_name[name]} to "
                    f"{new_by_name[name]}; clients sending it in the old location break",
                    old=old_by_name[name], new=new_by_name[name])

    for (name, where), old_param in old_params.items():
        ploc = f"{location} -> parameter {name!r} ({where})"
        if (name, where) not in new_params:
            if name in moved:
                continue
            required = bool(old_param.get("required")) or where == "path"
            ctx.add("CS-006", "breaking" if required else "warning", ploc,
                    f"{'required' if required else 'optional'} parameter {name!r} "
                    f"({where}) was removed",
                    old=name)
            continue
        new_param = new_params[(name, where)]
        old_required = bool(old_param.get("required")) or where == "path"
        new_required = bool(new_param.get("required")) or where == "path"
        if new_required and not old_required:
            ctx.add("CS-009", "breaking", ploc,
                    f"parameter {name!r} ({where}) became required; clients not "
                    "sending it will be rejected", old=False, new=True)
        elif old_required and not new_required:
            ctx.add("CS-010", "info", ploc,
                    f"parameter {name!r} ({where}) became optional",
                    old=True, new=False)
        old_schema = old_param.get("schema") or {}
        new_schema = new_param.get("schema") or {}
        if old_schema or new_schema:
            _diff_schema(ctx, old_schema, new_schema, "request", ploc, set())

    for (name, where), new_param in new_params.items():
        if (name, where) in old_params or name in moved:
            continue
        ploc = f"{location} -> parameter {name!r} ({where})"
        required = bool(new_param.get("required")) or where == "path"
        if required:
            ctx.add("CS-007", "breaking", ploc,
                    f"new required parameter {name!r} ({where}); existing clients "
                    "do not send it", new=name)
        else:
            ctx.add("CS-008", "info", ploc,
                    f"new optional parameter {name!r} ({where})", new=name)


# ---------------------------------------------------------------------------
# Request body and responses
# ---------------------------------------------------------------------------

def _media_schemas(ctx, container, location, side):
    """Map media type -> schema (or None) for a requestBody/response."""
    out = {}
    content = (container or {}).get("content") or {}
    if isinstance(content, dict):
        for media_type, media in content.items():
            schema = None
            if isinstance(media, dict):
                schema = media.get("schema")
            out[str(media_type)] = schema
    return out


def _diff_media(ctx, old_container, new_container, direction, location):
    old_media = _media_schemas(ctx, old_container, location, "old")
    new_media = _media_schemas(ctx, new_container, location, "new")
    for media_type in old_media:
        if media_type not in new_media:
            ctx.add("CS-016", "breaking", location,
                    f"{direction} media type {media_type!r} was removed",
                    old=media_type)
    for media_type in new_media:
        if media_type not in old_media:
            ctx.add("CS-017", "info", location,
                    f"{direction} media type {media_type!r} was added",
                    new=media_type)
    for media_type in old_media:
        if media_type in new_media:
            old_schema = old_media[media_type] or {}
            new_schema = new_media[media_type] or {}
            _diff_schema(ctx, old_schema, new_schema, direction, location, set())


def _diff_request_body(ctx, old_op, new_op, location):
    bloc = f"{location} -> request body"
    old_body, _ = ctx.deref_old(old_op.get("requestBody"), bloc)
    new_body, _ = ctx.deref_new(new_op.get("requestBody"), bloc)
    old_body = old_body if isinstance(old_body, dict) else None
    new_body = new_body if isinstance(new_body, dict) else None

    if old_body is None and new_body is None:
        return
    if old_body is None:
        if new_body.get("required"):
            ctx.add("CS-012", "breaking", bloc,
                    "a required request body was added; existing clients send none",
                    new=True)
        else:
            ctx.add("CS-012", "info", bloc,
                    "an optional request body was added", new=True)
        return
    if new_body is None:
        if old_body.get("required"):
            ctx.add("CS-013", "breaking", bloc,
                    "the required request body was removed; clients sending it "
                    "may be rejected", old=True)
        else:
            ctx.add("CS-013", "warning", bloc,
                    "the optional request body was removed; clients sending it "
                    "lose that behaviour", old=True)
        return

    if new_body.get("required") and not old_body.get("required"):
        ctx.add("CS-014", "breaking", bloc,
                "the request body became required", old=False, new=True)
    elif old_body.get("required") and not new_body.get("required"):
        ctx.add("CS-015", "info", bloc,
                "the request body became optional", old=True, new=False)

    _diff_media(ctx, old_body, new_body, "request", bloc)


def _diff_responses(ctx, old_op, new_op, location):
    old_responses = old_op.get("responses") or {}
    new_responses = new_op.get("responses") or {}
    old_responses = {str(k): v for k, v in old_responses.items()} if isinstance(old_responses, dict) else {}
    new_responses = {str(k): v for k, v in new_responses.items()} if isinstance(new_responses, dict) else {}

    for status in old_responses:
        if status not in new_responses:
            ctx.add("CS-033", "breaking", f"{location} -> response {status}",
                    f"response status {status} was removed; clients handling it "
                    "lose that contract", old=status)
    for status in new_responses:
        if status not in old_responses:
            ctx.add("CS-034", "info", f"{location} -> response {status}",
                    f"response status {status} was added", new=status)

    for status in old_responses:
        if status not in new_responses:
            continue
        rloc = f"{location} -> response {status}"
        old_resp, _ = ctx.deref_old(old_responses[status], rloc)
        new_resp, _ = ctx.deref_new(new_responses[status], rloc)
        old_resp = old_resp if isinstance(old_resp, dict) else {}
        new_resp = new_resp if isinstance(new_resp, dict) else {}

        old_headers = old_resp.get("headers") or {}
        new_headers = new_resp.get("headers") or {}
        for header in old_headers:
            if header not in new_headers:
                ctx.add("CS-035", "breaking", f"{rloc} -> header {header!r}",
                        f"response header {header!r} was removed", old=header)
        for header in new_headers:
            if header not in old_headers:
                ctx.add("CS-036", "info", f"{rloc} -> header {header!r}",
                        f"response header {header!r} was added", new=header)
        for header in old_headers:
            if header in new_headers:
                old_h, _ = ctx.deref_old(old_headers[header], rloc)
                new_h, _ = ctx.deref_new(new_headers[header], rloc)
                old_schema = (old_h or {}).get("schema") or {}
                new_schema = (new_h or {}).get("schema") or {}
                if old_schema or new_schema:
                    _diff_schema(ctx, old_schema, new_schema, "response",
                                 f"{rloc} -> header {header!r}", set())

        _diff_media(ctx, old_resp, new_resp, "response", rloc)


# ---------------------------------------------------------------------------
# Schema diff (directional)
# ---------------------------------------------------------------------------

def _type_set(base_type):
    """Normalize a base type to a set; None means 'any' (universal)."""
    if base_type is None:
        return None
    if isinstance(base_type, tuple):
        return set(base_type)
    return {base_type}


def _covers(superset, subset) -> bool:
    """True when every type in subset is accepted by superset.

    ``integer`` is covered by ``number``; None means 'any'.
    """
    if superset is None:
        return True
    if subset is None:
        return False
    for t in subset:
        if t in superset:
            continue
        if t == "integer" and "number" in superset:
            continue
        return False
    return True


def _diff_schema(ctx, old_schema, new_schema, direction, location, visited):
    old_resolved, old_chain = ctx.deref_old(old_schema, location)
    new_resolved, new_chain = ctx.deref_new(new_schema, location)
    if old_chain and new_chain:
        key = (old_chain[-1], new_chain[-1], direction)
        if key in visited:
            return
        visited = visited | {key}

    if not isinstance(old_resolved, dict):
        old_resolved = {}
    if not isinstance(new_resolved, dict):
        new_resolved = {}

    old_merged, old_ok = merge_allof(ctx.old_root, old_resolved)
    new_merged, new_ok = merge_allof(ctx.new_root, new_resolved)
    if not old_ok or not new_ok:
        ctx.add("CS-045", "warning", location,
                "an allOf composition could not be merged cleanly; review "
                "this schema manually")
    old_s = old_merged if isinstance(old_merged, dict) else {}
    new_s = new_merged if isinstance(new_merged, dict) else {}

    for keyword in ("oneOf", "anyOf", "not"):
        if (keyword in old_s) != (keyword in new_s) or (
            keyword in old_s and _canonical(old_s.get(keyword)) != _canonical(new_s.get(keyword))
        ):
            ctx.add("CS-045", "warning", location,
                    f"{keyword} composition changed; variant-level compatibility "
                    "needs manual review",
                    old=keyword in old_s, new=keyword in new_s)
    if _canonical(old_s.get("patternProperties")) != _canonical(new_s.get("patternProperties")):
        ctx.add("CS-045", "warning", location,
                "patternProperties changed; pattern-level compatibility needs "
                "manual review")

    _diff_type(ctx, old_s, new_s, direction, location)
    _diff_enum(ctx, old_s, new_s, direction, location)
    _diff_nullable(ctx, old_s, new_s, direction, location)
    _diff_format(ctx, old_s, new_s, direction, location)
    _diff_constraints(ctx, old_s, new_s, direction, location)
    _diff_additional_properties(ctx, old_s, new_s, direction, location, visited)
    _diff_properties(ctx, old_s, new_s, direction, location, visited)

    old_items = old_s.get("items")
    new_items = new_s.get("items")
    if isinstance(old_items, dict) and isinstance(new_items, dict):
        _diff_schema(ctx, old_items, new_items, direction,
                     f"{location}[]", visited)
    elif isinstance(old_items, dict) and new_items is None and _is_arrayish(old_s):
        severity = "breaking" if direction == "response" else "info"
        ctx.add("CS-027", severity, f"{location}[]",
                "array item schema was removed; "
                + ("the server may now return items of any shape"
                   if direction == "response"
                   else "the server now accepts items of any shape"),
                old="schema", new=None)
    elif old_items is None and isinstance(new_items, dict) and _is_arrayish(new_s):
        severity = "breaking" if direction == "request" else "info"
        ctx.add("CS-027", severity, f"{location}[]",
                "array item schema was added; "
                + ("requests with other item shapes are now rejected"
                   if direction == "request"
                   else "the server now guarantees the item shape"),
                old=None, new="schema")


def _canonical(value):
    import json as _json
    try:
        return _json.dumps(value, sort_keys=True, default=str)
    except (TypeError, ValueError):
        return str(value)


def _is_arrayish(schema) -> bool:
    base, _ = normalized_type(schema)
    return base == "array" or (isinstance(base, tuple) and "array" in base)


def _diff_type(ctx, old_s, new_s, direction, location):
    old_base, _ = normalized_type(old_s)
    new_base, _ = normalized_type(new_s)
    old_set = _type_set(old_base)
    new_set = _type_set(new_base)
    if old_set == new_set:
        return
    if direction == "request":
        compatible = _covers(new_set, old_set)
        detail = ("the server now accepts a wider set of types"
                  if compatible else
                  "requests with the old type are now rejected")
    else:
        compatible = _covers(old_set, new_set)
        detail = ("the server now returns a narrower set of types"
                  if compatible else
                  "the server may now return types clients do not expect")
    ctx.add("CS-027", "info" if compatible else "breaking", location,
            f"type changed {_fmt_type(old_base)} -> {_fmt_type(new_base)}: {detail}",
            old=_fmt_type(old_base), new=_fmt_type(new_base))


def _fmt_type(base) -> str:
    if base is None:
        return "any"
    if isinstance(base, tuple):
        return "|".join(base)
    return str(base)


def _diff_enum(ctx, old_s, new_s, direction, location):
    old_enum = old_s.get("enum")
    new_enum = new_s.get("enum")
    if old_enum is None and new_enum is None:
        return
    if old_enum is None:
        severity = "breaking" if direction == "request" else "info"
        ctx.add("CS-029", severity, location,
                "an enum constraint was added; "
                + ("requests with other values are now rejected"
                   if direction == "request"
                   else "the server now guarantees one of the listed values"),
                old=None, new=new_enum)
        return
    if new_enum is None:
        severity = "breaking" if direction == "response" else "info"
        ctx.add("CS-029", severity, location,
                "the enum constraint was removed; "
                + ("the server may now return values clients do not know"
                   if direction == "response"
                   else "the server now accepts other values"),
                old=old_enum, new=None)
        return
    old_set = {_canonical(v) for v in old_enum}
    new_set = {_canonical(v) for v in new_enum}
    removed = [v for v in old_enum if _canonical(v) not in new_set]
    added = [v for v in new_enum if _canonical(v) not in old_set]
    if removed:
        severity = "breaking" if direction == "request" else "info"
        ctx.add("CS-029", severity, location,
                f"enum values removed: {removed}"
                + ("; clients sending them are now rejected"
                   if direction == "request"
                   else "; the server returns a narrower set"),
                old=removed)
    if added:
        severity = "breaking" if direction == "response" else "info"
        ctx.add("CS-029", severity, location,
                f"enum values added: {added}"
                + ("; clients may receive values they do not handle"
                   if direction == "response"
                   else "; the server now accepts more values"),
                new=added)


def _diff_nullable(ctx, old_s, new_s, direction, location):
    _, old_nullable = normalized_type(old_s)
    _, new_nullable = normalized_type(new_s)
    if old_nullable == new_nullable:
        return
    if direction == "request":
        if old_nullable and not new_nullable:
            ctx.add("CS-030", "breaking", location,
                    "the field is no longer nullable; clients sending null "
                    "are now rejected", old=True, new=False)
        else:
            ctx.add("CS-030", "info", location,
                    "the field became nullable; the server now accepts null",
                    old=False, new=True)
    else:
        if new_nullable and not old_nullable:
            ctx.add("CS-030", "breaking", location,
                    "the field became nullable; clients may now receive null "
                    "where they expect a value", old=False, new=True)
        else:
            ctx.add("CS-030", "info", location,
                    "the field is no longer nullable; the server guarantees "
                    "a value", old=True, new=False)


def _diff_format(ctx, old_s, new_s, direction, location):
    old_fmt = old_s.get("format")
    new_fmt = new_s.get("format")
    if old_fmt == new_fmt:
        return
    if direction == "request":
        if old_fmt is None:
            ctx.add("CS-028", "breaking", location,
                    f"format {new_fmt!r} was added; requests not matching it "
                    "are now rejected", old=None, new=new_fmt)
        elif new_fmt is None:
            ctx.add("CS-028", "info", location,
                    f"format {old_fmt!r} was removed; the server accepts more",
                    old=old_fmt, new=None)
        else:
            ctx.add("CS-028", "breaking", location,
                    f"format changed {old_fmt!r} -> {new_fmt!r}; requests in "
                    "the old format are now rejected", old=old_fmt, new=new_fmt)
    else:
        if old_fmt is None:
            ctx.add("CS-028", "info", location,
                    f"format {new_fmt!r} was added; the server guarantees it",
                    old=None, new=new_fmt)
        elif new_fmt is None:
            ctx.add("CS-028", "warning", location,
                    f"format {old_fmt!r} was removed; strict client parsers "
                    "may break", old=old_fmt, new=None)
        else:
            ctx.add("CS-028", "warning", location,
                    f"format changed {old_fmt!r} -> {new_fmt!r}; strict client "
                    "parsers may break", old=old_fmt, new=new_fmt)


# (keyword, tightened_when) — "up" means a higher value tightens.
_CONSTRAINTS = (
    ("minimum", "up"),
    ("maximum", "down"),
    ("exclusiveMinimum", "up"),
    ("exclusiveMaximum", "down"),
    ("minLength", "up"),
    ("maxLength", "down"),
    ("minItems", "up"),
    ("maxItems", "down"),
    ("minProperties", "up"),
    ("maxProperties", "down"),
)


def _diff_constraints(ctx, old_s, new_s, direction, location):
    for keyword, tightened_when in _CONSTRAINTS:
        old_v = old_s.get(keyword)
        new_v = new_s.get(keyword)
        if old_v == new_v:
            continue
        if old_v is None:
            tightened = True
        elif new_v is None:
            tightened = False
        elif isinstance(old_v, (int, float)) and isinstance(new_v, (int, float)):
            tightened = new_v > old_v if tightened_when == "up" else new_v < old_v
        else:
            tightened = True
        _constraint_finding(ctx, keyword, tightened, direction, location, old_v, new_v)

    old_pattern = old_s.get("pattern")
    new_pattern = new_s.get("pattern")
    if old_pattern != new_pattern:
        if old_pattern is None:
            _constraint_finding(ctx, "pattern", True, direction, location, None, new_pattern)
        elif new_pattern is None:
            _constraint_finding(ctx, "pattern", False, direction, location, old_pattern, None)
        else:
            _constraint_finding(ctx, "pattern", True, direction, location,
                                old_pattern, new_pattern)

    if old_s.get("multipleOf") != new_s.get("multipleOf"):
        tightened = new_s.get("multipleOf") is not None
        _constraint_finding(ctx, "multipleOf", tightened, direction, location,
                            old_s.get("multipleOf"), new_s.get("multipleOf"))


def _constraint_finding(ctx, keyword, tightened, direction, location, old_v, new_v):
    if direction == "request":
        severity = "breaking" if tightened else "info"
        detail = ("requests violating the tighter bound are now rejected"
                  if tightened else "the server now accepts a wider range")
    else:
        severity = "info" if tightened else "warning"
        detail = ("the server now guarantees a tighter bound"
                  if tightened else
                  "the server may now exceed bounds clients assumed")
    ctx.add("CS-031", severity, location,
            f"constraint {keyword} {'tightened' if tightened else 'loosened'} "
            f"({old_v!r} -> {new_v!r}): {detail}",
            old=old_v, new=new_v)


def _diff_additional_properties(ctx, old_s, new_s, direction, location, visited):
    old_ap = old_s.get("additionalProperties", True)
    new_ap = new_s.get("additionalProperties", True)
    if isinstance(old_ap, dict) and isinstance(new_ap, dict):
        _diff_schema(ctx, old_ap, new_ap, direction,
                     f"{location} (additional properties)", visited)
        return
    if old_ap == new_ap:
        return
    old_open = old_ap is not False
    new_open = new_ap is not False
    if old_open == new_open:
        # Schema -> open or open -> schema: compare against free-form.
        if isinstance(old_ap, dict):
            _diff_schema(ctx, old_ap, {}, direction,
                         f"{location} (additional properties)", visited)
        elif isinstance(new_ap, dict):
            _diff_schema(ctx, {}, new_ap, direction,
                         f"{location} (additional properties)", visited)
        return
    if direction == "request":
        if not new_open:
            ctx.add("CS-032", "breaking", location,
                    "additionalProperties became false; requests with extra "
                    "fields are now rejected", old=True, new=False)
        else:
            ctx.add("CS-032", "info", location,
                    "additionalProperties is no longer false; extra fields "
                    "are accepted again", old=False, new=True)
    else:
        if new_open:
            ctx.add("CS-032", "warning", location,
                    "additionalProperties is no longer false; responses may "
                    "carry fields clients do not expect", old=False, new=True)
        else:
            ctx.add("CS-032", "info", location,
                    "additionalProperties became false; responses carry no "
                    "extra fields", old=True, new=False)


def _object_like(schema) -> bool:
    base, _ = normalized_type(schema)
    if base is None:
        return True
    if isinstance(base, tuple):
        return "object" in base
    return base == "object"


def _diff_properties(ctx, old_s, new_s, direction, location, visited):
    if not (_object_like(old_s) and _object_like(new_s)):
        if not ("properties" in old_s and "properties" in new_s):
            return
    old_props = effective_properties(ctx.old_root, old_s, direction)
    new_props = effective_properties(ctx.new_root, new_s, direction)
    old_required = set(old_s.get("required") or [])
    new_required = set(new_s.get("required") or [])

    for name in old_props:
        ploc = f"{location} -> property {name!r}"
        if name not in new_props:
            if direction == "request":
                ctx.add("CS-018", "breaking", ploc,
                        f"request property {name!r} was removed; clients "
                        "sending it may be rejected or lose the behaviour",
                        old=name)
            else:
                ctx.add("CS-023", "breaking", ploc,
                        f"response property {name!r} was removed; clients "
                        "reading it break", old=name)
            continue
        was_required = name in old_required
        is_required = name in new_required
        if direction == "request":
            if is_required and not was_required:
                ctx.add("CS-021", "breaking", ploc,
                        f"request property {name!r} became required; clients "
                        "not sending it are now rejected", old=False, new=True)
            elif was_required and not is_required:
                ctx.add("CS-022", "info", ploc,
                        f"request property {name!r} became optional",
                        old=True, new=False)
        else:
            if was_required and not is_required:
                ctx.add("CS-025", "breaking", ploc,
                        f"response property {name!r} is no longer guaranteed "
                        "present; clients reading it may break",
                        old=True, new=False)
            elif is_required and not was_required:
                ctx.add("CS-026", "info", ploc,
                        f"response property {name!r} is now guaranteed present",
                        old=False, new=True)
        _diff_schema(ctx, old_props[name], new_props[name], direction, ploc, visited)

    for name in new_props:
        if name in old_props:
            continue
        ploc = f"{location} -> property {name!r}"
        if direction == "request":
            if name in new_required:
                ctx.add("CS-019", "breaking", ploc,
                        f"new required request property {name!r}; existing "
                        "clients do not send it", new=name)
            else:
                ctx.add("CS-020", "info", ploc,
                        f"new optional request property {name!r}", new=name)
        else:
            ctx.add("CS-024", "info", ploc,
                    f"new response property {name!r}", new=name)


# ---------------------------------------------------------------------------
# Declared version bump check
# ---------------------------------------------------------------------------

def _parse_semver(text):
    parts = str(text).strip().lstrip("v").split(".")
    if len(parts) != 3:
        return None
    try:
        return tuple(int(p.split("-")[0].split("+")[0]) for p in parts)
    except ValueError:
        return None


def _check_version_bump(ctx, result: DiffResult):
    if not result.findings:
        return  # identical contracts need no bump
    old_v = _parse_semver(result.old_version)
    new_v = _parse_semver(result.new_version)
    if old_v is None or new_v is None:
        return
    if new_v[0] > old_v[0]:
        actual = "major"
    elif new_v[1] > old_v[1]:
        actual = "minor"
    elif new_v[2] > old_v[2]:
        actual = "patch"
    elif new_v == old_v:
        actual = "none"
    else:
        actual = "downgrade"
    rank = {"downgrade": -1, "none": 0, "patch": 1, "minor": 2, "major": 3}
    recommended = result.semver_recommendation()
    if rank[actual] < rank[recommended]:
        ctx.add("CS-047", "warning", "info.version",
                f"declared version bump is {actual} ({result.old_version} -> "
                f"{result.new_version}) but the changes need at least a "
                f"{recommended} bump",
                old=result.old_version, new=result.new_version)
