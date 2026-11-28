"""Interpret a deposited media type for reading L2 and serving the original."""

import re
from dataclasses import dataclass


_TOKEN = r"[a-zA-Z0-9!#$%&'*+.^_`|~-]+"
_TYPE = re.compile(rf"{_TOKEN}/{_TOKEN}")
_PARAMETER = re.compile(
    rf'[ \t]*;[ \t]*(?:({_TOKEN})[ \t]*=[ \t]*(?:({_TOKEN})|"((?:[^"\\]|\\.)*)"))?'
)


@dataclass(frozen=True)
class MediaType:
    name: str
    charset: str | None = None

    @classmethod
    def from_l1(cls, declared: str) -> "MediaType":
        # Only a concrete ASCII media type and an explicit UTF-8 charset can
        # reach the response header. Other parameters may contain quoted semicolons.
        unknown = cls("application/octet-stream")
        if any(ch != "\t" and not " " <= ch <= "~" for ch in declared):
            return unknown
        value = declared.strip(" \t")
        base = _TYPE.match(value)
        if not base or "*" in base[0]:
            return unknown
        charset = None
        pos = base.end()
        while pos < len(value):
            param = _PARAMETER.match(value, pos)
            if not param:
                return unknown
            if param[1] and param[1].lower() == "charset":
                if charset is not None:
                    return unknown
                charset = (param[2] or re.sub(r"\\(.)", r"\1", param[3])).lower()
            pos = param.end()
        return cls(base[0].lower(), charset)

    @property
    def family(self) -> str | None:
        if self.name == "text/xml":
            return "application/xml"
        if self.name in {"application/xml", "application/json"}:
            return self.name
        subtype = self.name.split("/", 1)[1]
        prefix, _, suffix = subtype.rpartition("+")
        if prefix and suffix in {"xml", "json"}:
            return "application/" + suffix
        return None

    @property
    def original_header(self) -> str:
        return self.name + "; charset=utf-8" if self.charset == "utf-8" else self.name
