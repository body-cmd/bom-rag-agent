"""极简 YAML 子集解析器（标准库 only）。

支持：映射、列表（"- " 项，项内可为映射）、行内列表/映射 [a, b] {a: 1}、
标量（字符串/整数/浮点/布尔/null）、单双引号、# 注释、块标量 | 和 >。
不支持：锚点、标签、多文档、复杂键。规则库和需求文件只使用这个子集。
"""
import re


class YamlError(ValueError):
    pass


def _strip_comment(s):
    out, q = [], None
    for i, ch in enumerate(s):
        if q:
            out.append(ch)
            if ch == q:
                q = None
        elif ch in ("'", '"'):
            q = ch
            out.append(ch)
        elif ch == "#" and (i == 0 or s[i - 1].isspace()):
            break
        else:
            out.append(ch)
    return "".join(out).rstrip()


def _indent(s):
    return len(s) - len(s.lstrip(" "))


def _split_top(s, sep=","):
    parts, depth, q, cur = [], 0, None, []
    for ch in s:
        if q:
            cur.append(ch)
            if ch == q:
                q = None
            continue
        if ch in ("'", '"'):
            q = ch
        elif ch in "[{":
            depth += 1
        elif ch in "]}":
            depth -= 1
        if ch == sep and depth == 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
    if cur or parts:
        parts.append("".join(cur))
    return parts


def _scalar(s):
    s = s.strip()
    if s == "":
        return None
    if s[0] in "'\"" and s[-1] == s[0] and len(s) >= 2:
        body = s[1:-1]
        if s[0] == '"':
            body = body.replace('\\"', '"').replace("\\n", "\n").replace("\\\\", "\\")
        else:
            body = body.replace("''", "'")
        return body
    if s[0] == "[" and s[-1] == "]":
        inner = s[1:-1].strip()
        return [_scalar(p) for p in _split_top(inner)] if inner else []
    if s[0] == "{" and s[-1] == "}":
        inner = s[1:-1].strip()
        d = {}
        for p in _split_top(inner) if inner else []:
            k, _, v = p.partition(":")
            d[k.strip().strip("'\"")] = _scalar(v)
        return d
    low = s.lower()
    if low in ("true", "yes"):
        return True
    if low in ("false", "no"):
        return False
    if low in ("null", "~"):
        return None
    if re.fullmatch(r"[-+]?\d+", s):
        return int(s)
    if re.fullmatch(r"[-+]?\d+\.\d+", s):
        return float(s)
    return s


_KEY_RE = re.compile(r"^((?:\"[^\"]*\"|'[^']*'|[^\s:'\"][^:]*?))\s*:(?:\s+(.*))?$")


class _Parser:
    def __init__(self, text):
        self.L = text.expandtabs(2).splitlines()
        self.i = 0

    def _next(self, i):
        while i < len(self.L):
            t = _strip_comment(self.L[i]).strip()
            if t:
                return i
            i += 1
        return i

    def parse(self):
        i = self._next(self.i)
        if i >= len(self.L):
            return None
        self.i = i
        return self._value(_indent(self.L[i]))

    def _value(self, ind):
        i = self._next(self.i)
        if i >= len(self.L):
            return None
        line = _strip_comment(self.L[i])
        if _indent(line) < ind:
            return None
        t = line.strip()
        if t.startswith("- ") or t == "-":
            return self._list(_indent(line))
        if _KEY_RE.match(t) and not (t[0] in "[{"):
            return self._map(_indent(line))
        self.i = i + 1
        return _scalar(t)

    def _map(self, ind):
        out = {}
        while True:
            i = self._next(self.i)
            if i >= len(self.L):
                break
            line = _strip_comment(self.L[i])
            li = _indent(line)
            if li < ind:
                break
            if li > ind:
                raise YamlError("缩进错误，第 %d 行: %r" % (i + 1, line))
            t = line.strip()
            if t.startswith("- "):
                break
            m = _KEY_RE.match(t)
            if not m:
                raise YamlError("无法解析第 %d 行: %r" % (i + 1, line))
            key = m.group(1).strip().strip("'\"")
            rest = (m.group(2) or "").strip()
            self.i = i + 1
            if rest in ("|", ">", "|-", ">-"):
                out[key] = self._block(ind, rest)
            elif rest == "":
                j = self._next(self.i)
                if j < len(self.L):
                    nl = _strip_comment(self.L[j])
                    ni = _indent(nl)
                    nt = nl.strip()
                    if ni > ind or (ni == ind and (nt.startswith("- "))):
                        self.i = j
                        out[key] = self._value(ni)
                        continue
                out[key] = None
            else:
                out[key] = _scalar(rest)
        return out

    def _list(self, ind):
        out = []
        while True:
            i = self._next(self.i)
            if i >= len(self.L):
                break
            line = _strip_comment(self.L[i])
            li = _indent(line)
            t = line.strip()
            if li != ind or not (t.startswith("- ") or t == "-"):
                if li > ind:
                    raise YamlError("列表缩进错误，第 %d 行" % (i + 1))
                break
            rest = t[1:].strip()
            if rest == "":
                self.i = i + 1
                out.append(self._value(ind + 1))
            elif _KEY_RE.match(rest) and rest[0] not in "[{'\"":
                self.L[i] = " " * (ind + 2) + rest
                self.i = i
                out.append(self._map(ind + 2))
            else:
                self.i = i + 1
                out.append(_scalar(rest))
        return out

    def _block(self, parent_ind, style):
        lines = []
        j = self.i
        base = None
        while j < len(self.L):
            raw = self.L[j]
            if raw.strip() == "":
                lines.append("")
                j += 1
                continue
            li = _indent(raw)
            if li <= parent_ind:
                break
            if base is None:
                base = li
            lines.append(raw[base:])
            j += 1
        self.i = j
        while lines and lines[-1] == "":
            lines.pop()
        if style.startswith("|"):
            return "\n".join(lines)
        return " ".join(x for x in lines if x != "")


def loads(text):
    return _Parser(text).parse()
