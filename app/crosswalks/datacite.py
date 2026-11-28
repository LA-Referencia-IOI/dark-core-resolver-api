"""Map a single DataCite JSON metadata record to kernel-4 XML.

The REST envelope also contains administrative state. Only bibliographic fields
are projected; the original JSON serialization is retained separately in L2.
"""

import json
import re

from lxml import etree

_NS = "http://datacite.org/schema/kernel-4"
_LANG = "{http://www.w3.org/XML/1998/namespace}lang"


def _object(value, field):
    if not isinstance(value, dict):
        raise ValueError(f"{field} must be an object")
    return value


def _string(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must contain text")
    return value


def _element(parent, tag, text=None):
    child = etree.SubElement(parent, f"{{{_NS}}}{tag}")
    if text is not None:
        child.text = _string(text, tag)
    return child


def _attrs(node, record, names):
    for key in names.split():
        if record.get(key) is not None:
            node.set(_LANG if key == "lang" else key, _string(record[key], key))


def _entries(record, key, required=False):
    values = record.get(key)
    if values is None and not required:
        return []
    if not isinstance(values, list) or (required and not values):
        raise ValueError(f"{key} must be {'a non-empty list' if required else 'a list'}")
    return values


def _unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("Duplicate JSON field")
        obj[key] = value
    return obj


def _constant(value):
    raise ValueError("Non-finite numbers are not valid JSON")


def record_from_json(content: str) -> dict:
    document = _object(json.loads(content, object_pairs_hook=_unique_keys,
                                  parse_constant=_constant), "document")
    # Escaped surrogate code points are representable in a Python string but not
    # as Unicode text. Include unused API fields in this check.
    json.dumps(document, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if "data" in document:
        data = _object(document["data"], "data")
        if data.get("type") != "dois":
            raise ValueError("Expected one DataCite JSON:API DOI resource")
        attributes = _object(data.get("attributes"), "data.attributes")
        if data.get("id") and str(data["id"]).lower() != str(attributes.get("doi", "")).lower():
            raise ValueError("data.id disagrees with attributes.doi")
        return attributes
    return document


def _people(parent, record, plural, singular, required=False):
    entries = _entries(record, plural, required)
    if not entries:
        return
    group = _element(parent, plural)
    for person in entries:
        person = _object(person, singular)
        entry = _element(group, singular)
        if singular == "contributor":
            _attrs(entry, person, "contributorType")
        name = _element(entry, singular + "Name", _string(person.get("name"), "name"))
        _attrs(name, person, "nameType lang")
        for key in ("givenName", "familyName"):
            if person.get(key):
                _element(entry, key, person[key])
        for ident in _entries(person, "nameIdentifiers"):
            ident = _object(ident, "nameIdentifier")
            child = _element(entry, "nameIdentifier", _string(ident.get("nameIdentifier"), "nameIdentifier"))
            _attrs(child, ident, "nameIdentifierScheme schemeURI")
        for org in _entries(person, "affiliation"):
            if isinstance(org, str):
                _element(entry, "affiliation", org)
            else:
                org = _object(org, "affiliation")
                child = _element(entry, "affiliation", _string(org.get("name"), "affiliation.name"))
                _attrs(child, org, "affiliationIdentifier affiliationIdentifierScheme schemeURI")


def _values(parent, record, key, singular, attrs="", required=False):
    entries = _entries(record, key, required)
    if not entries:
        return
    group = _element(parent, key)
    for value in entries:
        value = _object(value, singular)
        node = _element(group, singular, _string(value.get(singular), singular))
        _attrs(node, value, attrs)


def _locations(parent, record):
    locations = _entries(record, "geoLocations")
    if not locations:
        return
    group = _element(parent, "geoLocations")
    def coordinates(parent, key, values):
        node = _element(parent, key)
        for axis in ("pointLongitude", "pointLatitude", "westBoundLongitude", "eastBoundLongitude",
                     "southBoundLatitude", "northBoundLatitude"):
            if axis in values:
                _element(node, axis, str(values[axis]))
    for location in locations:
        location = _object(location, "geoLocation")
        node = _element(group, "geoLocation")
        if location.get("geoLocationPlace"):
            _element(node, "geoLocationPlace", location["geoLocationPlace"])
        for key in ("geoLocationPoint", "geoLocationBox"):
            if location.get(key):
                coordinates(node, key, _object(location[key], key))
        for polygon in _entries(location, "geoLocationPolygons"):
            polygon = _object(polygon, "geoLocationPolygon")
            ring = _element(node, "geoLocationPolygon")
            for point in _entries(polygon, "polygonPoints", required=True):
                coordinates(ring, "polygonPoint", _object(point, "polygonPoint"))
            if polygon.get("inPolygonPoint"):
                coordinates(ring, "inPolygonPoint", _object(polygon["inPolygonPoint"], "inPolygonPoint"))


def _funding(parent, record):
    funding = _entries(record, "fundingReferences")
    if not funding:
        return
    group = _element(parent, "fundingReferences")
    for item in funding:
        item = _object(item, "fundingReference")
        reference = _element(group, "fundingReference")
        _element(reference, "funderName", _string(item.get("funderName"), "funderName"))
        for key, attrs in (("funderIdentifier", "funderIdentifierType schemeURI"),
                           ("awardNumber", "awardURI"), ("awardTitle", "")):
            if item.get(key):
                _attrs(_element(reference, key, item[key]), item, attrs)


def _related_items(parent, record):
    items = _entries(record, "relatedItems")
    if not items:
        return
    group = _element(parent, "relatedItems")
    for item in items:
        item = _object(item, "relatedItem")
        entry = _element(group, "relatedItem")
        _attrs(entry, item, "relatedItemType relationType relationTypeInformation")
        if item.get("relatedItemIdentifier"):
            ident = _object(item["relatedItemIdentifier"], "relatedItemIdentifier")
            child = _element(entry, "relatedItemIdentifier", ident.get("relatedItemIdentifier"))
            _attrs(child, ident, "relatedItemIdentifierType relatedMetadataScheme schemeURI schemeType")
        _people(entry, item, "creators", "creator")
        _values(entry, item, "titles", "title", "titleType lang")
        for key in ("publicationYear", "volume", "issue", "number", "firstPage", "lastPage",
                    "publisher", "edition"):
            if item.get(key) is not None:
                child = _element(entry, key, str(item[key]) if key == "publicationYear" else item[key])
                if key == "number":
                    _attrs(child, item, "numberType")
        _people(entry, item, "contributors", "contributor")


def resource_from_record(data: dict) -> etree._Element:
    """Build kernel-4 XML from DataCite bibliographic attributes."""
    doi = _string(data.get("doi"), "doi")
    if not re.fullmatch(r"10\.[0-9]{4,9}/\S+", doi, re.I):
        raise ValueError("Expected a DOI for the described resource")
    root = etree.Element(f"{{{_NS}}}resource", nsmap={None: _NS})
    _element(root, "identifier", doi).set("identifierType", "DOI")
    _people(root, data, "creators", "creator", required=True)
    _values(root, data, "titles", "title", "titleType lang", required=True)
    publisher = data.get("publisher")
    if isinstance(publisher, dict):
        node = _element(root, "publisher", _string(publisher.get("name"), "publisher.name"))
        _attrs(node, publisher, "publisherIdentifier publisherIdentifierScheme schemeURI lang")
    else:
        _element(root, "publisher", _string(publisher, "publisher"))
    year = data.get("publicationYear")
    if not re.fullmatch("[0-9]{4}", str(year)):
        raise ValueError("publicationYear must contain four digits")
    _element(root, "publicationYear", str(year))
    types = _object(data.get("types"), "types")
    node = _element(root, "resourceType", types.get("resourceType"))
    node.set("resourceTypeGeneral", _string(types.get("resourceTypeGeneral"), "resourceTypeGeneral"))
    _people(root, data, "contributors", "contributor")
    for key in ("version", "language"):
        if data.get(key):
            _element(root, key, data[key])
    for group, name, attributes in (
        ("subjects", "subject", "subjectScheme schemeURI valueURI classificationCode lang"),
        ("dates", "date", "dateType dateInformation"),
        ("rightsList", "rights", "rightsURI rightsIdentifier rightsIdentifierScheme schemeURI lang"),
        ("descriptions", "description", "descriptionType lang"),
        ("relatedIdentifiers", "relatedIdentifier", "relatedIdentifierType relationType relationTypeInformation relatedMetadataScheme schemeURI schemeType resourceTypeGeneral"),
        ("alternateIdentifiers", "alternateIdentifier", "alternateIdentifierType"),
    ):
        _values(root, data, group, name, attributes)
    for key, singular in (("sizes", "size"), ("formats", "format")):
        values = _entries(data, key)
        if values:
            group = _element(root, key)
            for value in values:
                _element(group, singular, value)
    # DataCite REST names alternate identifiers "identifiers". Kernel XML uses
    # alternateIdentifiers and places the type on the alternateIdentifier node.
    identifiers = _entries(data, "identifiers")
    if identifiers:
        group = root.find(f"{{{_NS}}}alternateIdentifiers")
        if group is None:
            group = _element(root, "alternateIdentifiers")
        for record in identifiers:
            record = _object(record, "identifier")
            node = _element(group, "alternateIdentifier", _string(record.get("identifier"), "identifier"))
            node.set("alternateIdentifierType", _string(record.get("identifierType"), "identifierType"))
    _locations(root, data)
    _funding(root, data)
    _related_items(root, data)
    return root
