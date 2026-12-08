"""A small YAML subset parser, sufficient for typical OpenAPI YAML.

Supports: nested mappings, sequences (including sequences of mappings),
flow mappings/sequences (``{a: 1}``, ``[1, 2]``), plain / single-quoted /
double-quoted scalars, literal (``|``) and folded (``>``) block scalars,
comments, anchors/aliases (``&name`` / ``*name``) and the merge key
(``<<``). Scalar typing follows YAML 1.2 core rules (``true``/``false``,
``null``/``~``, integers, floats); everything else stays a string.

Not supported: multi-document files, complex keys (``? key``), tags
(``!!str``), multi-line plain scalars, tab indentation. Those raise
:class:`YamlError` with the offending line number instead of guessing.
"""

from __future__ import annotations

import copy
import re


class YamlError(ValueError):
    pass


_INT_RE = re.compile(r"^[+-]?[0-9]+$")
_FLOAT_RE = re.compile(r"^[+-]?([0-9]+\.[0-9]*|\.[0-9]+|[0-9]+)([eE][+-]?[0-9]+)?$")


def parse_yaml(text: str):
    """Parse YAML text and return the resulting Python object."""
    parser = _Parser(text)
    return parser.parse()


def _strip_comment(line: str) -> str:
    """Remove a trailing ``# comment`` that is outside quotes."""
    in_single = False
    in_double = False
    i = 0
    while i < len(line):
        ch = line[i]
        if in_single:
            if ch == "'":
                in_single = False
        elif in_double:
            if ch == "\\":
                i += 1
            elif ch == '"':
                in_double = False
        else:
            if ch == "'":
                in_single = True
            elif ch == '"':
                in_double = True
            elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
                return line[:i].rstrip()
        i += 1
    return line.rstrip()


class _Line:
    __slots__ = ("indent", "content", "number", "raw")

    def __init__(self, indent, content, number, raw):
        self.indent = indent
        self.content = content
        self.number = number
        self.raw = raw


class _Parser:
    def __init__(self, text: str):
        self.anchors: dict = {}
        self.lines: list[_Line] = []
        for number, raw in enumerate(text.splitlines(), start=1):
            if "\t" in raw[: len(raw) - len(raw.lstrip())]:
                raise YamlError(f"line {number}: tab indentation is not supported")
            stripped = raw.lstrip(" ")
            indent = len(raw) - len(stripped)
            content = _strip_comment(stripped)
            if content in ("---", "..."):
                continue
            self.lines.append(_Line(indent, content, number, raw))
        # Drop blank/comment-only lines but keep their raw form for block scalars.
        self.pos = 0

    # -- entry point ------------------------------------------------------
    def parse(self):
        self._skip_blank()
        if self.pos >= len(self.lines):
            return None
        value = self._parse_block(self.lines[self.pos].indent)
        self._skip_blank()
        if self.pos < len(self.lines):
            line = self.lines[self.pos]
            raise YamlError(f"line {line.number}: unexpected content {line.content!r}")
        return value

    def _skip_blank(self):
        while self.pos < len(self.lines) and self.lines[self.pos].content == "":
            self.pos += 1

    def _peek(self):
        self._skip_blank()
        if self.pos < len(self.lines):
            return self.lines[self.pos]
        return None

    # -- block parsing ----------------------------------------------------
    def _parse_block(self, indent: int):
        line = self._peek()
        if line is None or line.indent < indent:
            return None
        if line.content == "-" or line.content.startswith("- "):
            return self._parse_sequence(line.indent)
        if self._split_key(line.content) is not None:
            return self._parse_mapping(line.indent)
        # Bare scalar document / value.
        self.pos += 1
        return self._parse_inline(line.content, line.number)

    def _parse_mapping(self, indent: int) -> dict:
        result: dict = {}
        merges: list = []
        while True:
            line = self._peek()
            if line is None or line.indent != indent:
                break
            split = self._split_key(line.content)
            if split is None:
                break
            key_text, rest = split
            key = self._parse_key(key_text, line.number)
            self.pos += 1
            value = self._parse_value_after_key(rest, indent, line)
            if key == "<<":
                if isinstance(value, dict):
                    merges.append(value)
                elif isinstance(value, list):
                    merges.extend(v for v in value if isinstance(v, dict))
                else:
                    raise YamlError(f"line {line.number}: merge key needs a mapping")
                continue
            result[key] = value
        for merged in reversed(merges):
            for k, v in merged.items():
                result.setdefault(k, v)
        return result

    def _parse_sequence(self, indent: int) -> list:
        result: list = []
        while True:
            line = self._peek()
            if line is None or line.indent != indent:
                break
            if not (line.content == "-" or line.content.startswith("- ")):
                break
            item_text = line.content[1:].lstrip(" ") if len(line.content) > 1 else ""
            item_indent = indent + (len(line.content) - len(item_text))
            self.pos += 1
            if item_text == "":
                nxt = self._peek()
                if nxt is None or nxt.indent <= indent:
                    result.append(None)
                else:
                    result.append(self._parse_block(nxt.indent))
            elif self._split_key(item_text) is not None:
                # Mapping whose first key sits on the dash line: rewrite the
                # line at the item indent and parse a mapping from there.
                self.pos -= 1
                self.lines[self.pos] = _Line(item_indent, item_text, line.number, line.raw)
                result.append(self._parse_mapping(item_indent))
            elif item_text == "-" or item_text.startswith("- "):
                self.pos -= 1
                self.lines[self.pos] = _Line(item_indent, item_text, line.number, line.raw)
                result.append(self._parse_sequence(item_indent))
            else:
                result.append(self._parse_inline(item_text, line.number))
        return result

    def _parse_value_after_key(self, rest: str, key_indent: int, line: _Line):
        rest = rest.strip()
        anchor = None
        if rest.startswith("&"):
            parts = rest.split(None, 1)
            anchor = parts[0][1:]
            rest = parts[1].strip() if len(parts) > 1 else ""
        if rest in ("|", ">", "|-", ">-", "|+", ">+"):
            value = self._parse_block_scalar(rest[0], key_indent)
        elif rest == "":
            nxt = self._peek()
            if nxt is None:
                value = None
            elif nxt.indent > key_indent:
                value = self._parse_block(nxt.indent)
            elif nxt.indent == key_indent and (nxt.content == "-" or nxt.content.startswith("- ")):
                # YAML allows a sequence under a key at the key's own indent.
                value = self._parse_sequence(nxt.indent)
            else:
                value = None
        else:
            value = self._parse_inline(rest, line.number)
        if anchor:
            self.anchors[anchor] = value
        return value

    def _parse_block_scalar(self, style: str, key_indent: int) -> str:
        collected: list[str] = []
        block_indent = None
        while self.pos < len(self.lines):
            line = self.lines[self.pos]
            raw = line.raw
            if raw.strip() == "":
                collected.append("")
                self.pos += 1
                continue
            indent = len(raw) - len(raw.lstrip(" "))
            if block_indent is None:
                if indent <= key_indent:
                    break
                block_indent = indent
            if indent < block_indent:
                break
            collected.append(raw[block_indent:])
            self.pos += 1
        while collected and collected[-1] == "":
            collected.pop()
        if style == "|":
            return "\n".join(collected) + ("\n" if collected else "")
        # Folded: single newlines become spaces, blank lines stay newlines.
        out: list[str] = []
        for chunk in collected:
            if chunk == "":
                out.append("\n")
            else:
                if out and not out[-1].endswith("\n"):
                    out.append(" ")
                out.append(chunk)
        return "".join(out) + ("\n" if collected else "")

    # -- keys and inline values -------------------------------------------
    def _split_key(self, content: str):
        """Split ``key: rest``; return (key_text, rest) or None."""
        if content.startswith(("{", "[", "- ", "? ")):
            return None
        in_single = in_double = False
        depth = 0
        i = 0
        while i < len(content):
            ch = content[i]
            if in_single:
                if ch == "'":
                    in_single = False
            elif in_double:
                if ch == "\\":
                    i += 1
                elif ch == '"':
                    in_double = False
            elif ch == "'":
                in_single = True
            elif ch == '"':
                in_double = True
            elif ch in "[{":
                depth += 1
            elif ch in "]}":
                depth -= 1
            elif ch == ":" and depth == 0:
                if i + 1 == len(content):
                    return content[:i], ""
                if content[i + 1] == " ":
                    return content[:i], content[i + 2:]
            i += 1
        return None

    def _parse_key(self, key_text: str, number: int):
        key_text = key_text.strip()
        if key_text.startswith(("'", '"')):
            return self._parse_quoted(key_text, number)
        return _type_scalar(key_text)

    def _parse_inline(self, text: str, number: int):
        text = text.strip()
        if text.startswith("&"):
            parts = text.split(None, 1)
            if len(parts) == 2:
                value = self._parse_inline(parts[1], number)
                self.anchors[parts[0][1:]] = value
                return value
            raise YamlError(f"line {number}: anchor without a value")
        if text.startswith("*"):
            name = text[1:].strip()
            if name not in self.anchors:
                raise YamlError(f"line {number}: unknown alias *{name}")
            return copy.deepcopy(self.anchors[name])
        if text.startswith(("!", "!!")):
            raise YamlError(f"line {number}: YAML tags are not supported")
        if text.startswith(("[", "{")):
            value, end = _FlowParser(text, number, self).parse_value(0)
            if text[end:].strip():
                raise YamlError(f"line {number}: trailing characters after flow value")
            return value
        if text.startswith(("'", '"')):
            return self._parse_quoted(text, number)
        return _type_scalar(text)

    def _parse_quoted(self, text: str, number: int) -> str:
        if text.startswith("'"):
            end = text.find("'", 1)
            while end != -1 and end + 1 < len(text) and text[end + 1] == "'":
                end = text.find("'", end + 2)
            if end == -1:
                raise YamlError(f"line {number}: unterminated single-quoted string")
            return text[1:end].replace("''", "'")
        # Double-quoted with escapes.
        out = []
        i = 1
        escapes = {"n": "\n", "t": "\t", "r": "\r", "0": "\0", "\\": "\\", '"': '"', "/": "/"}
        while i < len(text):
            ch = text[i]
            if ch == '"':
                return "".join(out)
            if ch == "\\":
                i += 1
                if i >= len(text):
                    break
                esc = text[i]
                if esc == "u":
                    out.append(chr(int(text[i + 1:i + 5], 16)))
                    i += 4
                elif esc in escapes:
                    out.append(escapes[esc])
                else:
                    out.append(esc)
            else:
                out.append(ch)
            i += 1
        raise YamlError(f"line {number}: unterminated double-quoted string")


def _type_scalar(text: str):
    low = text.lower()
    if low in ("null", "~", ""):
        return None
    if low == "true":
        return True
    if low == "false":
        return False
    if _INT_RE.match(text):
        try:
            return int(text)
        except ValueError:
            pass
    if _FLOAT_RE.match(text) and any(c in text for c in ".eE"):
        try:
            return float(text)
        except ValueError:
            pass
    return text


class _FlowParser:
    """Recursive-descent parser for flow values: [..], {..}, scalars."""

    def __init__(self, text: str, number: int, owner: _Parser):
        self.text = text
        self.number = number
        self.owner = owner

    def parse_value(self, i: int):
        i = self._skip_ws(i)
        if i >= len(self.text):
            raise YamlError(f"line {self.number}: unexpected end of flow value")
        ch = self.text[i]
        if ch == "[":
            return self._parse_list(i)
        if ch == "{":
            return self._parse_map(i)
        if ch in "'\"":
            end = self._quoted_end(i)
            return self.owner._parse_quoted(self.text[i:end], self.number), end
        if ch == "*":
            j = i + 1
            while j < len(self.text) and self.text[j] not in ",]} ":
                j += 1
            name = self.text[i + 1:j]
            if name not in self.owner.anchors:
                raise YamlError(f"line {self.number}: unknown alias *{name}")
            return copy.deepcopy(self.owner.anchors[name]), j
        j = i
        while j < len(self.text) and self.text[j] not in ",]}":
            j += 1
        return _type_scalar(self.text[i:j].strip()), j

    def _parse_list(self, i: int):
        items = []
        i += 1
        i = self._skip_ws(i)
        if i < len(self.text) and self.text[i] == "]":
            return items, i + 1
        while True:
            value, i = self.parse_value(i)
            items.append(value)
            i = self._skip_ws(i)
            if i < len(self.text) and self.text[i] == ",":
                i += 1
                continue
            if i < len(self.text) and self.text[i] == "]":
                return items, i + 1
            raise YamlError(f"line {self.number}: expected ',' or ']' in flow sequence")

    def _parse_map(self, i: int):
        result = {}
        i += 1
        i = self._skip_ws(i)
        if i < len(self.text) and self.text[i] == "}":
            return result, i + 1
        while True:
            i = self._skip_ws(i)
            if i < len(self.text) and self.text[i] in "'\"":
                end = self._quoted_end(i)
                key = self.owner._parse_quoted(self.text[i:end], self.number)
                i = end
            else:
                j = i
                while j < len(self.text) and self.text[j] not in ":,}":
                    j += 1
                key = _type_scalar(self.text[i:j].strip())
                i = j
            i = self._skip_ws(i)
            if i >= len(self.text) or self.text[i] != ":":
                raise YamlError(f"line {self.number}: expected ':' in flow mapping")
            value, i = self.parse_value(i + 1)
            result[key] = value
            i = self._skip_ws(i)
            if i < len(self.text) and self.text[i] == ",":
                i += 1
                continue
            if i < len(self.text) and self.text[i] == "}":
                return result, i + 1
            raise YamlError(f"line {self.number}: expected ',' or '}}' in flow mapping")

    def _quoted_end(self, i: int) -> int:
        quote = self.text[i]
        j = i + 1
        while j < len(self.text):
            if quote == '"' and self.text[j] == "\\":
                j += 2
                continue
            if self.text[j] == quote:
                if quote == "'" and j + 1 < len(self.text) and self.text[j + 1] == "'":
                    j += 2
                    continue
                return j + 1
            j += 1
        raise YamlError(f"line {self.number}: unterminated quoted string in flow value")

    def _skip_ws(self, i: int) -> int:
        while i < len(self.text) and self.text[i] == " ":
            i += 1
        return i
