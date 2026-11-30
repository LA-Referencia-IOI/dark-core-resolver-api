"""Select and run the closed set of metadata crosswalks."""

import logging
from importlib.resources import files
from threading import BoundedSemaphore
from time import monotonic

from app.crosswalks.formats import (
    SCHEMA_IDS, MetadataEncodingError, MetadataFormatError, parse_xml, validate_document,
    validate_xml_profile,
)
from lxml import etree as ET

from .media import MediaType
from .projections import InsufficientFields, NS, dublin_core, from_xoai_datacite, xoai_values

logger = logging.getLogger(__name__)
XML_UTF8 = "application/xml; charset=utf-8"


class RepresentationError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code


class Crosswalks:
    def __init__(self, max_bytes: int, concurrency: int):
        self.max_bytes = max_bytes
        self.slots = BoundedSemaphore(concurrency)
        self.stylesheets = {}
        for name in ("oai_dc", "dim", "mods", "openaire4", "oai_openaire"):
            source = files("app.crosswalks").joinpath("dspace", name + ".xsl").read_bytes()
            self.stylesheets[name] = ET.XSLT(
                parse_xml(source), access_control=ET.XSLTAccessControl.DENY_ALL, regexp=False,
            )

    def render(self, source: str, media: MediaType, content: bytes, target: str) -> tuple[bytes, str]:
        started = monotonic()
        outcome = "ok"
        try:
            if len(content) > self.max_bytes:
                raise RepresentationError(502, "source_too_large", "Published document exceeds the transformation limit")
            if not self.slots.acquire(blocking=False):
                raise RepresentationError(503, "crosswalk_busy", "Metadata transformation capacity is busy")
            try:
                return self._convert(source, media, content, target), XML_UTF8
            finally:
                self.slots.release()
        except RepresentationError as exc:
            outcome = exc.code
            raise
        finally:
            logger.info("metadata_representation source=%s target=%s result=%s elapsed_ms=%.1f",
                        source if source in SCHEMA_IDS else "unknown",
                        target if target in (*SCHEMA_IDS, "original") else "unknown",
                        outcome, (monotonic() - started) * 1000)

    def _convert(self, source: str, media: MediaType, content: bytes, target: str) -> bytes:
        try:
            if media.charset not in (None, "utf-8"):
                raise MetadataEncodingError("Published media type declares a charset other than UTF-8")
            root = validate_document(source, media.family, content)
        except MetadataEncodingError as exc:
            raise RepresentationError(502, "invalid_source", str(exc)) from exc
        except MetadataFormatError as exc:
            raise RepresentationError(502, "invalid_source", "Published metadata failed profile validation") from exc
        try:
            if source != target:
                if source != "xoai":
                    root = dublin_core(source, root)
                elif target == "openaire4":
                    root = self._openaire(root)
                elif target == "datacite":
                    root = from_xoai_datacite(root)
                else:
                    root = self.stylesheets[target](root).getroot()

            # A valid XML wrapper without any mapped values is a failed conversion.
            if not any(value.strip() for value in root.itertext()):
                raise InsufficientFields("No bibliographic values mapped to the requested representation")
            if source != target:
                validate_xml_profile(target, root)
            # Add layout only to generated XML, respecting explicit whitespace preservation.
            generated = source != target or media.family == "application/json"
            preserve_space = any(
                element.get("{http://www.w3.org/XML/1998/namespace}space") == "preserve"
                for element in root.iter()
            )
            return ET.tostring(root, encoding="UTF-8", xml_declaration=True,
                               pretty_print=generated and not preserve_space)
        except InsufficientFields as exc:
            raise RepresentationError(406, "insufficient_fields", str(exc)) from exc
        except MetadataFormatError as exc:
            raise RepresentationError(406, "insufficient_fields", "Source fields cannot satisfy the target profile") from exc
        except ET.XSLTError as exc:
            raise RepresentationError(502, "crosswalk_failed", "Metadata transformation failed") from exc

    def _openaire(self, root: ET._Element) -> ET._Element:
        """Apply DSpace's literature context before rendering its public profile."""
        kinds = {field.text.strip() for field in xoai_values(root, "dspace.entity.type")}
        if kinds and kinds != {"Publication"}:
            raise InsufficientFields("The OpenAIRE literature context requires a Publication")
        prepared = self.stylesheets["openaire4"](root)
        result = self.stylesheets["oai_openaire"](prepared).getroot()
        for path in ("d:titles/d:title", "d:creators/d:creator/d:creatorName", "d:identifier",
                     "o:resourceType", "d:rights", "dc:language"):
            if not (result.findtext(path, namespaces=NS) or "").strip():
                raise InsufficientFields(f"The OpenAIRE literature profile requires {path}")
        return result
