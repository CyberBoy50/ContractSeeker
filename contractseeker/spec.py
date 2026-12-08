"""OpenAPI spec loading, validation and local ``$ref`` resolution."""

from __future__ import annotations

import json
import os

from .yamlmini import YamlError, parse_yaml


class SpecError(ValueError):
    pass


def load_spec(path: str) -> dict:
    """Load an OpenAPI 3.x spec from a JSON or YAML file."""
    if not os.path.isfile(path):
        raise SpecError(f"file not found: {path}")
    with open(path, "r", encoding="utf-8") as fh:
        text = fh.read()
    return parse_spec_text(text, source=path)


def parse_spec_text(text: str, source: str = "<text>") -> dict:
    stripped = text.lstrip()
    if not stripped:
        raise SpecError(f"{source}: file is empty")
    if stripped.startswith("{"):
        try:
            doc = json.loads(text)
        except json.JSONDecodeError as exc:
            raise SpecError(f"{source}: invalid JSON: {exc}") from exc
    else:
        try:
            doc = parse_yaml(text)
        except YamlError as exc:
            raise SpecError(f"{source}: invalid YAML: {exc}") from exc
    return validate_spec(doc, source)


def validate_spec(doc, source: str) -> dict:
    if not isinstance(doc, dict):
        raise SpecError(f"{source}: top level must be a mapping")
    if "swagger" in doc:
        raise SpecError(
            f"{source}: Swagger 2.0 is not supported; convert the spec to OpenAPI 3.x first"
        )
    version = str(doc.get("openapi", ""))
    if not version.startswith("3."):
        raise SpecError(f"{source}: missing or unsupported 'openapi' version (found {version!r})")
    if not isinstance(doc.get("paths", {}), dict):
        raise SpecError(f"{source}: 'paths' must be a mapping")
    return doc


def spec_info(doc: dict) -> tuple:
    info = doc.get("info") or {}
    return str(info.get("title", "")), str(info.get("version", ""))


# ---------------------------------------------------------------------------
# $ref handling
# ---------------------------------------------------------------------------

def ref_of(node):
    """Return the $ref string of a node, or None."""
    if isinstance(node, dict) and isinstance(node.get("$ref"), str):
        return node["$ref"]
    return None


def is_local_ref(ref: str) -> bool:
    return ref.startswith("#/")


def resolve_ref(root: dict, ref: str):
    """Resolve a local JSON-Pointer ref like ``#/components/schemas/Pet``.

    Returns the target node, or None when the pointer does not resolve.
    """
    if not is_local_ref(ref):
        return None
    node = root
    for raw_part in ref[2:].split("/"):
        part = raw_part.replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict):
            if part not in node:
                # YAML may type numeric keys as ints; retry with int key.
                try:
                    part = int(part)
                except ValueError:
                    return None
                if part not in node:
                    return None
            node = node[part]
        elif isinstance(node, list):
            try:
                node = node[int(part)]
            except (ValueError, IndexError):
                return None
        else:
            return None
    return node


def deref(root: dict, node, max_depth: int = 25):
    """Follow a chain of local $refs. Returns (resolved_node, ref_chain).

    The chain records every ref followed so callers can detect cycles.
    External refs are returned unresolved with the ref in the chain.
    """
    chain = []
    seen = set()
    current = node
    for _ in range(max_depth):
        ref = ref_of(current)
        if ref is None:
            return current, chain
        chain.append(ref)
        if ref in seen or not is_local_ref(ref):
            return current, chain
        seen.add(ref)
        target = resolve_ref(root, ref)
        if target is None:
            return current, chain
        # Sibling keys next to $ref (OpenAPI 3.1) override the target.
        siblings = {k: v for k, v in current.items() if k != "$ref"}
        if siblings and isinstance(target, dict):
            merged = dict(target)
            merged.update(siblings)
            current = merged
        else:
            current = target
    return current, chain


# ---------------------------------------------------------------------------
# Schema normalization helpers
# ---------------------------------------------------------------------------

def merge_allof(root: dict, schema, _depth: int = 0):
    """Merge an ``allOf`` composition into one effective schema.

    Returns (merged_schema, ok). ``ok`` is False when subschemas conflict
    in a way a shallow merge cannot represent (caller should warn).
    """
    if not isinstance(schema, dict) or "allOf" not in schema:
        return schema, True
    if _depth > 10:
        return schema, False
    merged: dict = {}
    ok = True
    for sub in schema.get("allOf") or []:
        sub_resolved, _ = deref(root, sub)
        sub_merged, sub_ok = merge_allof(root, sub_resolved, _depth + 1)
        ok = ok and sub_ok
        if not isinstance(sub_merged, dict):
            ok = False
            continue
        for key, value in sub_merged.items():
            if key == "properties" and isinstance(value, dict):
                props = dict(merged.get("properties") or {})
                props.update(value)
                merged["properties"] = props
            elif key == "required" and isinstance(value, list):
                req = list(merged.get("required") or [])
                for item in value:
                    if item not in req:
                        req.append(item)
                merged["required"] = req
            elif key in merged and merged[key] != value:
                # Conflicting scalar (e.g. two different types): keep the
                # first and flag the merge as lossy.
                if key in ("type", "format", "enum"):
                    ok = False
                merged.setdefault(key, value)
            else:
                merged[key] = value
    for key, value in schema.items():
        if key != "allOf":
            merged[key] = value
    return merged, ok


def normalized_type(schema: dict):
    """Return (base_type, nullable) handling OpenAPI 3.0 and 3.1 forms."""
    raw = schema.get("type")
    nullable = bool(schema.get("nullable", False))
    if isinstance(raw, list):
        types = [t for t in raw if t != "null"]
        if "null" in raw:
            nullable = True
        if len(types) == 1:
            return types[0], nullable
        if not types:
            return "null", nullable
        return tuple(sorted(types)), nullable
    return raw, nullable


def effective_properties(root: dict, schema: dict, direction: str) -> dict:
    """Properties visible in one direction (readOnly/writeOnly honoured)."""
    props = schema.get("properties") or {}
    if not isinstance(props, dict):
        return {}
    visible = {}
    for name, sub in props.items():
        resolved, _ = deref(root, sub)
        if isinstance(resolved, dict):
            if direction == "request" and resolved.get("readOnly"):
                continue
            if direction == "response" and resolved.get("writeOnly"):
                continue
        visible[name] = sub
    return visible


def normalize_path_template(path: str) -> str:
    """Replace ``{var}`` segments with ``{}`` so renames still match."""
    out = []
    i = 0
    while i < len(path):
        if path[i] == "{":
            j = path.find("}", i)
            if j == -1:
                out.append(path[i:])
                break
            out.append("{}")
            i = j + 1
        else:
            out.append(path[i])
            i += 1
    return "".join(out)


def path_template_vars(path: str) -> list:
    names = []
    i = 0
    while i < len(path):
        if path[i] == "{":
            j = path.find("}", i)
            if j == -1:
                break
            names.append(path[i + 1:j])
            i = j + 1
        else:
            i += 1
    return names
