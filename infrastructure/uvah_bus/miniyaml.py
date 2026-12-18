"""YAML loader for the project's configuration files. Uses PyYAML when it is installed; otherwise a small built-in parser for the subset
the configs use: nested block mappings, block lists (`- item`), inline `{a: b}` / `[a, b]`, quoted strings, numbers, booleans, null, comments.
No anchors, tags, multi-line scalars or multi-document files (the config check reports them as errors rather than guessing)."""
from __future__ import annotations

import re

try:                                    # pragma: no cover - depends on the environment
    import yaml as _yaml
except ImportError:                     # pragma: no cover
    _yaml = None


class YamlError(ValueError):
    pass


def load(text: str):
    if _yaml is not None:
        try:
            return _yaml.safe_load(text)
        except Exception as e:
            raise YamlError(str(e)[:200]) from None
    return _parse(text)


def _strip_comment(line: str) -> str:
    out, q = [], None
    for i, ch in enumerate(line):
        if q:
            if ch == q:
                q = None
        elif ch in "\"'":
            q = ch
        elif ch == "#" and (i == 0 or line[i - 1] in " \t"):
            break
        out.append(ch)
    return "".join(out).rstrip()


def _scalar(s: str):
    s = s.strip()
    if s == "" or s in ("~", "null", "Null", "NULL"):
        return None
    if s[0] in "\"'" and s[-1] == s[0] and len(s) >= 2:
        return s[1:-1]
    if s[0] == "[" and s[-1] == "]":
        return [_scalar(x) for x in _split_top(s[1:-1])] if s[1:-1].strip() else []
    if s[0] == "{" and s[-1] == "}":
        d = {}
        for part in (_split_top(s[1:-1]) if s[1:-1].strip() else []):
            k, sep, v = part.partition(":")
            if not sep:
                raise YamlError(f"bad inline mapping item: {part!r}")
            d[k.strip().strip("\"'")] = _scalar(v)
        return d
    if s in ("true", "True", "TRUE"):
        return True
    if s in ("false", "False", "FALSE"):
        return False
    if re.fullmatch(r"[-+]?\d+", s):
        return int(s)
    if re.fullmatch(r"[-+]?(\d+\.\d*|\.\d+|\d+)([eE][-+]?\d+)?", s):
        return float(s)
    if s[0] in "&*!|>%@`":
        raise YamlError(f"unsupported YAML syntax: {s[:20]!r}")
    return s


def _split_top(s: str) -> list:
    parts, depth, q, cur = [], 0, None, []
    for ch in s:
        if q:
            cur.append(ch)
            if ch == q:
                q = None
            continue
        if ch in "\"'":
            q = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    if "".join(cur).strip():
        parts.append("".join(cur))
    return parts


def _key_split(content: str):
    """Split `key: value` at the first colon outside quotes that is followed by a space or the end. Returns (key, rest) or None."""
    q = None
    for i, ch in enumerate(content):
        if q:
            if ch == q:
                q = None
        elif ch in "\"'":
            q = ch
        elif ch == ":" and (i + 1 == len(content) or content[i + 1] in " \t"):
            return content[:i].strip().strip("\"'"), content[i + 1:].strip()
    return None


def _parse(text: str):
    lines = []
    for raw in text.replace("\t", "  ").splitlines():
        if raw.strip() == "---":
            raise YamlError("multi-document files are not supported")
        c = _strip_comment(raw)
        if c.strip():
            lines.append((len(c) - len(c.lstrip(" ")), c.strip()))
    if not lines:
        return None
    val, pos = _block(lines, 0, lines[0][0])
    if pos != len(lines):
        raise YamlError(f"unexpected content near line item {pos + 1}")
    return val


def _block(lines, pos, indent):
    if lines[pos][1].startswith("- ") or lines[pos][1] == "-":
        out = []
        while pos < len(lines) and lines[pos][0] == indent and (lines[pos][1].startswith("- ") or lines[pos][1] == "-"):
            item = lines[pos][1][1:].strip()
            if item == "":
                pos += 1
                if pos < len(lines) and lines[pos][0] > indent:
                    v, pos = _block(lines, pos, lines[pos][0])
                else:
                    v = None
                out.append(v)
            else:
                kv = _key_split(item)
                if kv and not item.startswith(("{", "[", "\"", "'")):
                    # a mapping that starts on the dash line: re-read it with the dash replaced by spaces
                    lines[pos] = (indent + 2, item)
                    v, pos = _block(lines, pos, indent + 2)
                    out.append(v)
                else:
                    out.append(_scalar(item))
                    pos += 1
        return out, pos
    d = {}
    while pos < len(lines) and lines[pos][0] == indent:
        kv = _key_split(lines[pos][1])
        if kv is None:
            raise YamlError(f"expected 'key: value', got {lines[pos][1][:40]!r}")
        k, rest = kv
        pos += 1
        if rest == "":
            if pos < len(lines) and (lines[pos][0] > indent or (lines[pos][0] == indent and lines[pos][1].startswith("- "))):
                d[k], pos = _block(lines, pos, lines[pos][0])
            else:
                d[k] = None
        else:
            d[k] = _scalar(rest)
    if pos < len(lines) and lines[pos][0] > indent:
        raise YamlError(f"bad indentation near {lines[pos][1][:40]!r}")
    return d, pos
