import json
from pathlib import Path

from lxml import etree
import pytest

from app.crosswalks.formats import (
    MetadataFormatError, SCHEMA_IDS, datacite_xml, parse_xml,
    validate_document, xoai_for_transform,
)
from app.crosswalks.media import MediaType


FIXTURES = Path(__file__).parent / "fixtures" / "metadata"
DCITE = {"d": "http://datacite.org/schema/kernel-4"}


@pytest.mark.parametrize("path", sorted(FIXTURES.iterdir()), ids=lambda p: p.name)
def test_native_representations_validate_offline(path):
    raw = path.read_bytes()
    root = validate_document(path.stem, f"application/{path.suffix[1:]}", raw)
    assert "Ação, e\u0301, العربية y 日本語 🗃️" in "".join(root.itertext())
    assert raw == path.read_bytes()


def test_advertised_formats_match_fixtures():
    assert set(SCHEMA_IDS) == {path.stem for path in FIXTURES.iterdir()}


@pytest.mark.parametrize(("schema", "media", "content"), [
    ("jats", "application/xml", b"<article/>"),
    ("oai_dc", "application/json", b"{}"),
    ("dim", "application/xml", (FIXTURES / "mods.xml").read_bytes()),
    ("oai_dc", "application/xml", b'<dc xmlns="http://www.openarchives.org/OAI/2.0/oai_dc/"><bogus/></dc>'),
    ("dim", "application/xml", b'<dim xmlns="http://www.dspace.org/xmlns/dspace/dim"><field>bad</field></dim>'),
    ("datacite", "application/xml", b'<resource xmlns="http://datacite.org/schema/kernel-4"/>'),
    ("xoai", "application/xml", b'<metadata><element name="dc" xmlns="http://www.lyncode.com/xoai"/></metadata>'),
    ("xoai", "application/xml", b'<metadata xmlns="urn:foreign"><element name="dc"/></metadata>'),
    ("xoai", "application/xml", b'<metadata><element><field>no name</field></element></metadata>'),
])
def test_mismatched_formats_and_invalid_structures_are_rejected(schema, media, content):
    with pytest.raises(MetadataFormatError):
        validate_document(schema, media, content)


@pytest.mark.parametrize("raw", [
    b'<bad>',
    b'<x>\xff</x>',
    b'<?xml version="1.0" encoding="ISO-8859-1"?><x>title</x>',
    '<x>title</x>'.encode("utf-16"),
    b'<!DOCTYPE x SYSTEM "https://example.invalid/metadata.dtd"><x/>',
    b'<!DOCTYPE x [<!ENTITY extra "text">]><x>&extra;</x>',
    b'<x>' + b'a' * (10 * 1024 * 1024) + b'</x>',
])
def test_unsafe_or_ambiguous_xml_is_rejected(raw):
    with pytest.raises(MetadataFormatError):
        parse_xml(raw)


def test_namespace_repair_is_narrow_and_leaves_deposited_tree_alone():
    raw = b'<metadata><element name="dc"><field name="value">X</field></element></metadata>'
    root = parse_xml(raw)
    rendered = xoai_for_transform(root)
    assert root.tag == "metadata"
    assert etree.tostring(root) == raw
    assert tuple(rendered.iter())[-1].tag == "{http://www.lyncode.com/xoai}field"


def test_already_damaged_text_is_not_guessed_or_normalized():
    raw = '<metadata><element name="x"><field>AÃ§Ã£o e\u0301</field></element></metadata>'.encode()
    assert validate_document("xoai", "application/xml", raw)[0][0].text == 'AÃ§Ã£o e\u0301'


def test_datacite_json_api_and_attributes_are_equivalent():
    raw = (FIXTURES / "datacite.json").read_bytes()
    record = json.loads(raw)["data"]["attributes"]
    assert etree.tostring(datacite_xml(raw)) == etree.tostring(datacite_xml(json.dumps(record).encode()))
    xml = datacite_xml(raw)
    assert xml.findtext("d:identifier", namespaces=DCITE) == record["doi"]
    assert xml.findtext("d:relatedIdentifiers/d:relatedIdentifier", namespaces=DCITE) == "10.1234/related"
    assert xml.findtext("d:creators/d:creator/d:affiliation", namespaces=DCITE) == "Biblioteca"


@pytest.mark.parametrize("payload", [
    b'{}', b'[]', b'{"data":[]}', b'{"data":{"type":"works","attributes":{}}}',
    b'{"doi":"one","doi":"two"}', b'{"ignored":NaN}', b'{"ignored":"\\ud800"}',
    b'{"data":{"type":"dois","id":"10.1234/a","attributes":{"doi":"10.1234/b"}}}',
])
def test_json_must_be_one_unambiguous_unicode_record(payload):
    with pytest.raises(MetadataFormatError):
        datacite_xml(payload)


@pytest.mark.parametrize("missing", ("doi", "creators", "titles", "publisher", "publicationYear", "types"))
def test_required_json_fields_are_not_supplied_from_related_works(missing):
    record = json.loads((FIXTURES / "datacite.json").read_bytes())["data"]["attributes"]
    del record[missing]
    with pytest.raises(MetadataFormatError):
        datacite_xml(json.dumps(record).encode())


@pytest.mark.parametrize("declared", [
    "application/xml\r\n", "application/xml; charset=utf-8; charset=latin1",
    "*/*", 'application/xml; charset="utf-8', "application/xml; empty",
])
def test_malformed_or_ambiguous_media_type_has_no_reader(declared):
    media = MediaType.from_l1(declared)
    assert media.family is None
    assert media.original_header == "application/octet-stream"


def test_datacite_optional_fields_keep_roles_and_coordinates():
    record = json.loads((FIXTURES / "datacite.json").read_bytes())["data"]["attributes"]
    record.update({
        "publisher": {"name": "Editor", "publisherIdentifier": "https://ror.org/example"},
        "identifiers": [{"identifier": "urn:local:9", "identifierType": "URN"}],
        "contributors": [{"name": "編集部", "contributorType": "Editor"}],
        "fundingReferences": [{"funderName": "A", "awardNumber": "2", "awardURI": "https://example.org/2"}],
        "geoLocations": [{"geoLocationPlace": "Quito",
                          "geoLocationPoint": {"pointLongitude": -78.5, "pointLatitude": -0.18}}],
        "relatedItems": [{"relatedItemType": "Book", "relationType": "IsPartOf",
                          "titles": [{"title": "書籍"}], "publicationYear": 2024}],
        "subjects": None,
    })
    root = datacite_xml(json.dumps(record).encode())
    assert root.findtext("d:alternateIdentifiers/d:alternateIdentifier", namespaces=DCITE) == "urn:local:9"
    assert root.find("d:contributors/d:contributor", DCITE).get("contributorType") == "Editor"
    assert root.find("d:fundingReferences/d:fundingReference/d:awardNumber", DCITE).get("awardURI")
    assert root.findtext(".//d:pointLongitude", namespaces=DCITE) == "-78.5"
    assert root.findtext("d:relatedItems/d:relatedItem/d:titles/d:title", namespaces=DCITE) == "書籍"


@pytest.mark.parametrize("case", json.loads((FIXTURES.parent / "datacite-invalid-cases.json").read_bytes()).items(),
                         ids=lambda item: item[0])
def test_invalid_datacite_fields_cannot_be_rendered(case):
    _, overrides = case
    record = json.loads((FIXTURES / "datacite.json").read_bytes())["data"]["attributes"]
    record.update(overrides)
    with pytest.raises(MetadataFormatError):
        validate_document("datacite", "application/json", json.dumps(record).encode())
