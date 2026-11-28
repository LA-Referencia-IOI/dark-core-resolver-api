"""Local parsers and XML profile validation for supported Resolver representations."""

from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path

from lxml import etree

from .datacite import record_from_json, resource_from_record

_RESOURCES = Path(__file__).with_name("resources")
_FORMATS = {item["id"]: item for item in json.loads((_RESOURCES / "catalog.json").read_bytes())["formats"]}
SCHEMA_IDS = tuple(_FORMATS)
REPRESENTATIONS = ("original", *SCHEMA_IDS)
DEFAULT_METADATA_SCHEMA = "oai_dc"


class MetadataFormatError(ValueError):
    """The bytes do not describe a single record in the declared format."""


class MetadataEncodingError(MetadataFormatError):
    """The source cannot be transformed as UTF-8."""


def supports_conversion(source: str, family: str | None, target: str) -> bool:
    return (
        source in _FORMATS and family in _FORMATS[source]["media_types"]
        and target in SCHEMA_IDS and (source == "xoai" or target in (source, "oai_dc"))
    )


def _utf8(content: bytes) -> str:
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise MetadataEncodingError("Published metadata contains invalid UTF-8 bytes") from exc


def parse_xml(content: bytes) -> etree._Element:
    text = _utf8(content)
    # libxml detects UTF-16 and legacy encodings automatically. Respect only UTF-8,
    # including when ASCII bytes would otherwise pass strict decoding.
    if "\0" in text:
        raise MetadataFormatError("XML contains a null character")
    parser = etree.XMLParser(load_dtd=False, resolve_entities=False, no_network=True,
                             recover=False, huge_tree=False)
    try:
        root = etree.fromstring(content, parser)
    except (etree.XMLSyntaxError, LookupError) as exc:
        raise MetadataFormatError("Malformed XML metadata") from exc
    info = root.getroottree().docinfo
    if info.doctype:
        raise MetadataFormatError("DTD declarations are forbidden in metadata")
    if (info.encoding or "UTF-8").upper() != "UTF-8":
        raise MetadataEncodingError("Published XML declares an encoding other than UTF-8")
    return root


@lru_cache(maxsize=len(SCHEMA_IDS))
def _schema(schema: str) -> etree.XMLSchema:
    # All transitive imports are pinned local assets. Never resolve instance hints.
    path = _RESOURCES / "schemas" / schema / "schema.xsd"
    return etree.XMLSchema(etree.parse(path, etree.XMLParser(no_network=True, resolve_entities=False)))


def validate_xml_profile(schema: str, root: etree._Element) -> None:
    spec = _FORMATS[schema]
    if root.tag != f"{{{spec['namespace']}}}{spec['root']}":
        raise MetadataFormatError(f"Unexpected root or namespace for {schema}")
    try:
        _schema(schema).assertValid(root)
    except etree.DocumentInvalid as exc:
        problem = exc.error_log.last_error
        raise MetadataFormatError(f"Invalid {schema} record at line {problem.line} ({problem.type_name})") from exc


def xoai_for_transform(root: etree._Element) -> etree._Element:
    """Qualify an entirely unqualified XOAI tree in a private transformation copy."""
    namespace = _FORMATS["xoai"]["namespace"]
    if root.tag == "metadata":
        root = deepcopy(root)
        for element in root.iter():
            if not isinstance(element.tag, str):
                continue
            if element.tag not in {"metadata", "element", "field"}:
                raise MetadataFormatError("Unexpected element in unqualified XOAI")
            element.tag = f"{{{namespace}}}{element.tag}"
    validate_xml_profile("xoai", root)
    return root


def datacite_xml(content: bytes) -> etree._Element:
    text = _utf8(content)
    try:
        root = resource_from_record(record_from_json(text))
    except (ValueError, RecursionError, OverflowError) as exc:
        raise MetadataFormatError(f"Invalid DataCite JSON: {exc}") from exc
    validate_xml_profile("datacite", root)
    return root


def validate_document(schema: str, family: str | None, content: bytes) -> etree._Element:
    if schema not in _FORMATS:
        raise MetadataFormatError(f"Unknown schema; choose one of {', '.join(SCHEMA_IDS)}")
    if family not in _FORMATS[schema]["media_types"]:
        raise MetadataFormatError(f"{schema} does not support {family}")
    if family == "application/json":
        return datacite_xml(content)
    root = parse_xml(content)
    if schema == "xoai":
        return xoai_for_transform(root)
    validate_xml_profile(schema, root)
    return root
