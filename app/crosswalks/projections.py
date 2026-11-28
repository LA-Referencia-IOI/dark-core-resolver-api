"""Bibliographic projections which have no applicable DSpace XSLT."""

import re

from lxml import etree as ET

from .datacite import resource_from_record

NS = {
    "d": "http://datacite.org/schema/kernel-4",
    "dc": "http://purl.org/dc/elements/1.1/",
    "dim": "http://www.dspace.org/xmlns/dspace/dim",
    "m": "http://www.loc.gov/mods/v3",
    "o": "http://namespace.openaire.eu/schema/oaire/",
    "oai_dc": "http://www.openarchives.org/OAI/2.0/oai_dc/",
    "x": "http://www.lyncode.com/xoai",
}
LANG = "{http://www.w3.org/XML/1998/namespace}lang"
DC_TERMS = frozenset("""
    title creator subject description publisher contributor date type format identifier
    source language relation coverage rights
""".split())


class InsufficientFields(ValueError):
    """The source is valid, but cannot supply this representation."""


# Paths start at the resource. Identifiers inside citations and funding awards must
# never become identifiers of the described work.
RESOURCE_PATHS = {
    "title": ("d:titles/d:title",),
    "creator": ("d:creators/d:creator/d:creatorName",),
    "publisher": ("d:publisher", "dc:publisher"),
    "contributor": ("d:contributors/d:contributor/d:contributorName",),
    "subject": ("d:subjects/d:subject",),
    "date": ("d:publicationYear", "d:dates/d:date"),
    "type": ("d:resourceType", "o:resourceType"),
    "format": ("d:formats/d:format", "dc:format"),
    "identifier": ("d:identifier", "d:alternateIdentifiers/d:alternateIdentifier"),
    "relation": ("d:relatedIdentifiers/d:relatedIdentifier",),
    "language": ("d:language", "dc:language"),
    "rights": ("d:rightsList/d:rights", "d:rights"),
    "description": ("d:descriptions/d:description", "dc:description"),
    "source": ("dc:source",),
    "coverage": ("dc:coverage",),
}
MODS_PATHS = {
    "title": ("m:titleInfo",),
    "subject": ("m:subject/m:topic", "m:subject/m:geographic", "m:subject/m:temporal"),
    "description": ("m:abstract", "m:note",),
    "publisher": ("m:originInfo/m:publisher",),
    "date": ("m:originInfo/m:dateIssued", "m:originInfo/m:dateCreated"),
    "type": ("m:typeOfResource", "m:genre"),
    "format": ("m:physicalDescription/m:internetMediaType", "m:physicalDescription/m:extent"),
    "identifier": ("m:identifier", "m:location/m:url"),
    "relation": ("m:relatedItem/m:identifier", "m:relatedItem/m:titleInfo"),
    "language": ("m:language/m:languageTerm",),
    "rights": ("m:accessCondition",),
}


def _text(element):
    return "".join(element.itertext()).strip()


def _mods_titles(info):
    """Keep each subtitle with its title, within the same MODS titleInfo."""
    main = f"{{{NS['m']}}}title"
    subtitle = f"{{{NS['m']}}}subTitle"
    group_lang = info.get(LANG) or info.get("lang")
    title = ""
    language = None
    for field in info.iterchildren(main, subtitle):
        value = _text(field)
        if not value:
            continue
        lang = field.get(LANG) or field.get("lang") or group_lang
        if title and (field.tag == main or (language and lang and language.lower() != lang.lower())):
            yield title, language
            title, language = "", None
        if title:
            title += " " if title.endswith((":", "：")) else ": "
        title += value
        language = language or lang
    if title:
        yield title, language


def dublin_core(schema, root):
    result = ET.Element(f"{{{NS['oai_dc']}}}dc", nsmap={k: NS[k] for k in ("oai_dc", "dc")})

    def add(term, value, language=None):
        if value:
            node = ET.SubElement(result, f"{{{NS['dc']}}}{term}")
            node.text = value
            if language:
                node.set(LANG, language)

    if schema == "dim":
        for field in root.findall("dim:field[@mdschema='dc']", NS):
            term = field.get("element")
            qualifier = field.get("qualifier")
            if term in DC_TERMS and (term, qualifier) != ("description", "provenance"):
                if (term, qualifier) == ("contributor", "author"):
                    term = "creator"
                add(term, _text(field), field.get("lang"))
        return result

    if schema == "mods":
        for name in root.findall("m:name", NS):
            parts = [_text(item) for item in name.findall("m:namePart", NS)]
            display = name.findtext("m:displayForm", namespaces=NS)
            roles = {_text(r).lower() for r in name.findall("m:role/m:roleTerm", NS)}
            author = not roles or bool(roles & {"aut", "author", "cre", "creator"})
            add("creator" if author else "contributor", display or " ".join(filter(None, parts)))

    paths = MODS_PATHS if schema == "mods" else RESOURCE_PATHS
    for term, selectors in paths.items():
        for selector in selectors:
            for item in root.findall(selector, NS):
                if item.tag == f"{{{NS['m']}}}titleInfo":
                    for title, language in _mods_titles(item):
                        add(term, title, language)
                    continue
                value = _text(item)
                if not value and item.tag == f"{{{NS['d']}}}resourceType":
                    value = item.get("resourceTypeGeneral")
                language = item.get(LANG) or item.getparent().get(LANG)
                if schema == "mods":
                    language = language or item.get("lang") or item.getparent().get("lang")
                add(term, value, language)
    return result


def xoai_values(root, path):
    """Read metadata values along a specific DSpace metadata field path."""
    selector = "/".join(f"x:element[@name='{name}']" for name in path.split("."))
    return [node for node in root.findall(selector + "/x:element/x:field[@name='value']", NS)
            if _text(node)]


def from_xoai_datacite(root):
    def values(path):
        return [_text(v) for v in xoai_values(root, path)]

    identifiers = values("dc.identifier.doi") + values("dc.identifier") + values("dc.identifier.uri")
    dois = []
    for value in identifiers:
        match = re.fullmatch(r"(?:(?:https?://(?:dx\.)?doi\.org/)|doi:\s*)?(10\.\d{4,9}/\S+)",
                             value, re.IGNORECASE)
        if match and match[1].lower() not in [doi.lower() for doi in dois]:
            dois.append(match[1])
    if len(dois) != 1:
        raise InsufficientFields("One unambiguous DOI of the resource is required")

    def required(path):
        found = values(path)
        if not found:
            raise InsufficientFields(path)
        return found[0]

    titles = []
    for field in xoai_values(root, "dc.title"):
        title = {"title": _text(field)}
        language = field.getparent().get("name")
        if language and language != "none":
            title["lang"] = language
        titles.append(title)
    creators = values("dc.contributor.author") + values("dc.creator")
    if not creators or not titles:
        raise InsufficientFields("creator" if not creators else "title")

    issued = required("dc.date.issued")
    match = re.match(r"^(\d{4})(?:$|-)", issued)
    if not match:
        raise InsufficientFields("publicationYear")

    kind = required("dc.type")
    # DataCite reserves Other for supplied types outside its controlled vocabulary.
    general = {
        "article": "JournalArticle", "journal article": "JournalArticle",
        "http://purl.org/coar/resource_type/c_6501": "JournalArticle",
        "book": "Book", "book chapter": "BookChapter", "dataset": "Dataset",
        "software": "Software", "text": "Text", "image": "Image",
        "thesis": "Dissertation", "doctoral thesis": "Dissertation",
        "report": "Report", "conference paper": "ConferencePaper",
    }.get(kind.lower(), "Other")
    record = {
        "doi": dois[0], "creators": [{"name": name} for name in creators],
        "titles": titles, "publisher": required("dc.publisher"),
        "publicationYear": int(match[1]),
        "types": {"resourceTypeGeneral": general, "resourceType": kind},
    }
    for field, path, key in (
        ("subjects", "dc.subject", "subject"), ("rightsList", "dc.rights", "rights"),
    ):
        if items := values(path):
            record[field] = [{key: item} for item in items]
    if abstracts := values("dc.description.abstract"):
        record["descriptions"] = [{"description": item, "descriptionType": "Abstract"}
                                  for item in abstracts]
    if languages := values("dc.language.iso"):
        record["language"] = languages[0]
    try:
        return resource_from_record(record)
    except ValueError as exc:
        raise InsufficientFields("Source fields cannot satisfy the DataCite profile") from exc
