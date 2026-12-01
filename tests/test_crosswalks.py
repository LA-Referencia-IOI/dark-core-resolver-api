"""Exercise the public representation matrix, including its failure semantics."""

import codecs
import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import pytest
from lxml import etree as ET

from app.crosswalks.formats import validate_document
from dark_core_lib.metadata import StorageError, StoredDocument
from dark_core_lib.exceptions import ARKError

from app.crosswalks.projections import NS
from app.crosswalks.render import XML_UTF8

ARK = "/api/v1/arks/ark:12345/test001"
TITLE = "São Tomé · العربية 中文 😀 e\u0301 · Científicas · CientíÂ\u00adficas"


def xoai(*, namespace=True, doi=True, entity=None):
    uri = NS["x"]
    q = lambda tag: "{%s}%s" % (uri, tag) if namespace else tag
    root = ET.Element(q("metadata"), nsmap={None: uri} if namespace else {})
    fields = [
        ("dc.title", "pt", TITLE), ("dc.title", "en", "A second title"),
        ("dc.contributor.author", "none", "Pessoa, Joana"),
        ("dc.contributor.author", "none", "Research Collective"),
        ("dc.identifier.uri", "none", "https://example.org/resource/1"),
        ("dc.date.issued", "none", "2025-01-01"), ("dc.publisher", "none", "Biblioteca"),
        ("dc.type", "none", "journal article"), ("dc.language.iso", "none", "pt"),
        ("dc.rights", "none", "open access"), ("dc.subject", "pt", "Ciência"),
        ("dc.relation", "none", "10.9999/cited-only"),
    ]
    if doi:
        fields.append(("dc.identifier.doi", "none", "https://doi.org/10.1234/demo"))
    if entity:
        fields.append(("dspace.entity.type", "none", entity))
    for path, language, value in fields:
        node = root
        for name in (*path.split("."), language):
            child = node.find(q("element") + f"[@name='{name}']")
            node = child if child is not None else ET.SubElement(node, q("element"), name=name)
        ET.SubElement(node, q("field"), name="value").text = value
    return ET.tostring(root, encoding="utf-8")


@pytest.mark.parametrize("target", ["xoai", "oai_dc", "dim", "mods", "datacite", "openaire4"])
@pytest.mark.parametrize("namespace", [True, False])
def test_xoai_matrix(client, publish, target, namespace):
    publish("xoai", "application/xml", xoai(namespace=namespace))
    response = client.get(ARK + "?metadata=" + target)
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == XML_UTF8
    validate_document(target, "application/xml", response.content)
    xml = ET.fromstring(response.content)
    assert TITLE in xml.itertext()
    assert "Research Collective" in xml.itertext()
    if target == "datacite":
        assert xml.findtext("d:identifier", namespaces=NS) == "10.1234/demo"
        assert xml.findtext("d:publicationYear", namespaces=NS) == "2025"
        assert xml.find("d:resourceType", NS).get("resourceTypeGeneral") == "JournalArticle"
    if target == "openaire4":
        assert xml.findtext("dc:language", namespaces=NS) == "por"
        assert xml.findtext("d:identifier", namespaces=NS) == "https://example.org/resource/1"
        assert xml.findtext("d:alternateIdentifiers/d:alternateIdentifier", namespaces=NS) == "https://doi.org/10.1234/demo"
        assert "https://doi.org/10.1234/demo" not in [i.text for i in xml.findall("d:relatedIdentifiers/d:relatedIdentifier", NS)]
        assert xml.find("d:rights", NS).get("rightsURI") == "http://purl.org/coar/access_right/c_abf2"


@pytest.mark.parametrize("schema", ["dim", "mods", "datacite", "openaire4", "oai_dc"])
def test_each_native_xml_converts_directly_to_dc(client, publish, schema):
    publish("xoai", "application/xml", xoai())
    native = client.get(ARK + "?metadata=" + schema)
    assert native.status_code == 200, native.text
    publish(schema, "application/xml", native.content)
    assert client.get(ARK + "?metadata=" + schema).status_code == 200
    response = client.get(ARK + "?metadata")
    assert response.status_code == 200, response.text
    xml = ET.fromstring(response.content)
    assert [t.text for t in xml.findall("dc:title", NS)] == [TITLE, "A second title"]
    assert [t.text for t in xml.findall("dc:creator", NS)] == ["Pessoa, Joana", "Research Collective"]


@pytest.mark.parametrize("mime", ["application/json", "application/vnd.api+json"])
@pytest.mark.parametrize("wrapped", [True, False])
def test_datacite_json_original_and_projections(client, publish, wrapped, mime):
    record = {"doi": "10.1234/demo", "titles": [{"title": TITLE, "lang": "pt"}],
              "creators": [{"name": "Collective", "nameType": "Organizational"}],
              "publisher": "Press", "publicationYear": 2025, "types": {"resourceTypeGeneral": "Text"}}
    if wrapped:
        record = {"data": {"type": "dois", "id": record["doi"], "attributes": record}}
    raw = (json.dumps(record, ensure_ascii=wrapped, indent=2) + "\n").encode()
    if not wrapped:
        raw = codecs.BOM_UTF8 + raw
    publish("datacite", mime, raw)
    for target in ["datacite", "oai_dc"]:
        res = client.get(ARK + "?metadata=" + target)
        assert res.status_code == 200, res.text
        xml = ET.fromstring(res.content)
        assert TITLE in xml.itertext()
        if target == "oai_dc":
            assert xml.findtext("dc:type", namespaces=NS) == "Text"
    res = client.get(ARK + "?metadata=original")
    assert res.headers["content-type"] == mime
    assert hashlib.sha256(res.content).digest() == hashlib.sha256(raw).digest()


@pytest.mark.parametrize(("declared", "original_header"), [
    ("application/xml", "application/xml"),
    ("text/xml", "text/xml"),
    ("application/mods+xml", "application/mods+xml"),
    ('Application/Vnd.Example+XML; profile="urn:a;b"; Charset="UTF-8";',
     "application/vnd.example+xml; charset=utf-8"),
])
def test_mods_xml_family_preserves_title_and_original(client, publish, declared, original_header):
    raw = codecs.BOM_UTF8 + (
        '<mods xmlns="http://www.loc.gov/mods/v3"><titleInfo>'
        f'<title>{TITLE}</title></titleInfo></mods>\r\n'
    ).encode("utf-8")
    publish("mods", declared, raw)
    response = client.get(ARK + "?metadata", follow_redirects=False)
    assert response.status_code == 200
    assert response.headers["content-type"] == XML_UTF8
    assert ET.fromstring(response.content).findtext("dc:title", namespaces=NS) == TITLE
    original = client.get(ARK + "?metadata=original")
    assert original.headers["content-type"] == original_header
    assert original.content == raw


def test_citation_doi_does_not_identify_the_resource(client, publish):
    publish("xoai", "application/xml", xoai(doi=False))
    response = client.get(ARK + "?metadata=datacite")
    assert response.status_code == 406
    assert response.json()["detail"]["code"] == "insufficient_fields"
    assert "DOI" in response.json()["detail"]["message"]
    assert client.get(ARK + "?metadata").status_code == 200


def test_mods_subtitles_follow_their_title_and_language(client, publish):
    raw = """<mods xmlns="http://www.loc.gov/mods/v3">
      <titleInfo lang="pt"><title>São Paulo</title><subTitle>Memória</subTitle>
        <subTitle>Ensaios</subTitle></titleInfo>
      <titleInfo type="translated" xml:lang="en"><title>São Paulo:</title>
        <subTitle>Memory</subTitle><title>Essays</title></titleInfo>
      <titleInfo><title xml:lang="es">Crónica</title><subTitle>Local</subTitle></titleInfo>
      <titleInfo lang="fr"><title>Voyages</title><subTitle lang="it">Saggi</subTitle></titleInfo>
      <relatedItem><titleInfo><title>Revista</title><subTitle>Arte</subTitle></titleInfo></relatedItem>
    </mods>""".encode()
    publish("mods", "application/mods+xml", raw)
    response = client.get(ARK + "?metadata")
    assert response.status_code == 200, response.text
    root = ET.fromstring(response.content)
    assert [(title.text, title.get("{http://www.w3.org/XML/1998/namespace}lang"))
            for title in root.findall("dc:title", NS)] == [
        ("São Paulo: Memória: Ensaios", "pt"), ("São Paulo: Memory", "en"),
        ("Essays", "en"), ("Crónica: Local", "es"), ("Voyages", "fr"), ("Saggi", "it"),
    ]
    assert root.findtext("dc:relation", namespaces=NS) == "Revista: Arte"
    assert client.get(ARK + "?metadata=original").content == raw


def test_xoai_and_equivalent_datacite_json_render_identically(client, publish):
    record = {
        "doi": "10.1234/demo", "creators": [{"name": "Pessoa, Joana"}, {"name": "Research Collective"}],
        "titles": [{"title": TITLE, "lang": "pt"}, {"title": "A second title", "lang": "en"}],
        "publisher": "Biblioteca", "publicationYear": 2025,
        "types": {"resourceTypeGeneral": "JournalArticle", "resourceType": "journal article"},
        "subjects": [{"subject": "Ciência"}], "rightsList": [{"rights": "open access"}],
        "language": "pt",
    }
    publish("datacite", "application/json", json.dumps(record).encode())
    native = client.get(ARK + "?metadata=datacite")
    assert native.status_code == 200, native.text
    publish("xoai", "application/xml", xoai())
    converted = client.get(ARK + "?metadata=datacite")
    assert converted.status_code == 200, converted.text
    assert converted.content == native.content


def test_invalid_xoai_title_language_fails_datacite_output_validation(client, publish):
    raw = xoai().replace(b'name="pt"', b'name="not a language"')
    publish("xoai", "application/xml", raw)
    response = client.get(ARK + "?metadata=datacite")
    assert response.status_code == 406
    assert response.json()["detail"]["code"] == "insufficient_fields"
    assert client.get(ARK + "?metadata=original").content == raw


def test_openaire_literature_applicability(client, publish):
    publish("xoai", "application/xml", xoai(entity="Person"))
    res = client.get(ARK + "?metadata=openaire4")
    assert res.status_code == 406
    assert res.json()["detail"]["code"] == "insufficient_fields"


@pytest.mark.parametrize("query", ["?info&metadata", "?metadata=mods&metadata=xoai", "?info&info"])
def test_ambiguous_selections_do_not_read_chain(client, mock_corelib, query):
    assert client.get(ARK + query).status_code == 400
    mock_corelib.get_ark.assert_not_called()


def test_head_and_get_have_identical_representation_headers(client, publish):
    raw = codecs.BOM_UTF8 + xoai(namespace=False)
    publish("xoai", "application/xml", raw)
    for selector in ["", "=original", "=datacite", "=unknown"]:
        get = client.get(ARK + "?metadata" + selector)
        head = client.head(ARK + "?metadata" + selector)
        assert get.status_code == head.status_code
        assert get.headers["content-type"] == head.headers["content-type"]
        assert get.headers["content-length"] == head.headers["content-length"]
        assert head.content == b""
    assert client.get(ARK + "?metadata=original").content == raw


def test_unavailable_pair_and_corrupt_source_distinguished(client, publish):
    publish("mods", "application/xml", b"<broken")
    unsupported = client.get(ARK + "?metadata=dim")
    assert unsupported.status_code == 406
    assert unsupported.json()["detail"]["code"] == "unsupported_conversion"
    invalid = client.get(ARK + "?metadata")
    assert invalid.status_code == 502
    assert invalid.json()["detail"]["code"] == "invalid_source"


def test_known_xoai_with_no_dc_fields_does_not_succeed_empty(client, publish):
    publish("xoai", "application/xml", b'<metadata xmlns="http://www.lyncode.com/xoai"><element name="custom"><element name="other"><element name="none"><field name="value">Local</field></element></element></element></metadata>')
    default = client.get(ARK + "?metadata", follow_redirects=False)
    assert default.status_code == 303
    assert default.headers["location"] == "?metadata=original"
    response = client.get(ARK + "?metadata=oai_dc")
    assert response.status_code == 406
    assert response.json()["detail"]["code"] == "insufficient_fields"


def test_oversized_or_busy_transforms_do_not_block_original(client, publish):
    raw = xoai()
    publish("xoai", "application/xml", raw)
    renderer = client.app.state.resolver.crosswalks
    with patch.object(renderer, "max_bytes", 3):
        assert client.get(ARK + "?metadata").json()["detail"]["code"] == "source_too_large"
        assert client.get(ARK + "?metadata=original").content == raw
    with patch.object(renderer.slots, "acquire", return_value=False):
        assert client.get(ARK + "?metadata").status_code == 503


@pytest.mark.parametrize("crosswalk_max_bytes", [10 * 1024 * 1024 + 128])
@pytest.mark.parametrize(("schema", "extension"), [("mods", "xml"), ("datacite", "json")])
def test_configured_byte_limit_applies_to_both_readers(client, publish, crosswalk_max_bytes, schema, extension):
    fixture = Path(__file__).parent / "fixtures" / "metadata" / f"{schema}.{extension}"
    raw = fixture.read_bytes()
    if schema == "mods":
        # Exceed the old document cap with ordinary-sized XML nodes.
        note = b"<note>" + b"a" * 16384 + b"</note>"
        count = (crosswalk_max_bytes - len(raw)) // len(note)
        raw = raw.replace(b"</mods>", note * count + b"</mods>")
    raw = raw.ljust(crosswalk_max_bytes)
    mime = f"application/{extension}"
    publish(schema, mime, raw)
    accepted = client.get(ARK + "?metadata", follow_redirects=False)
    assert accepted.status_code == 200, accepted.text
    assert ET.fromstring(accepted.content).find("dc:title", NS) is not None

    oversized = raw + b" "
    publish(schema, mime, oversized)
    rejected = client.get(ARK + "?metadata")
    assert rejected.status_code == 502
    assert rejected.json()["detail"]["code"] == "source_too_large"
    assert client.get(ARK + "?metadata=original").content == oversized


def test_readiness_is_one_rpc_read_and_diagnostics_do_not_leak(client, mock_corelib, mock_storage):
    assert client.get("/health/live").json() == {"status": "alive"}
    mock_corelib.get_block_number.assert_not_called()
    assert client.get("/health").json()["current_block"] == 4242
    mock_corelib.get_block_number.assert_called_once()
    mock_corelib.is_connected.assert_not_called()
    mock_corelib.get_block_number.side_effect = RuntimeError("private-url")
    mock_storage.health_check.side_effect = RuntimeError("private-url")
    res = client.get("/health")
    assert res.json()["status"] == "degraded"
    assert "private-url" not in res.text
    mock_corelib.get_ark.side_effect = ARKError("private-url")
    assert "private-url" not in client.get(ARK).text
    mock_corelib.get_ark.side_effect = None
    mock_storage.get_document.side_effect = StorageError("private-url")
    assert "private-url" not in client.get(ARK + "?info").text


@pytest.mark.parametrize("raw", [
    b'<?xml version="1.0" encoding="iso-8859-1"?><metadata/>',
    b'<!DOCTYPE metadata [<!ENTITY name "placeholder">]><metadata>&name;</metadata>',
    b'<metadata>\xff</metadata>',
])
def test_invalid_stored_encodings_and_doctype_are_reported(client, publish, raw):
    publish("xoai", "application/xml", raw)
    response = client.get(ARK + "?metadata")
    assert response.status_code == 502
    assert response.json()["detail"]["code"] == "invalid_source"
    assert client.get(ARK + "?metadata=original").content == raw


@pytest.mark.parametrize(("schema", "declared", "raw", "reason"), [
    ("mods", "application/mods+xml",
     ('<?xml version="1.0" encoding="ISO-8859-1"?><mods>São Paulo</mods>').encode("utf-8"),
     "encoding"),
    ("xoai", 'text/xml; charset="iso-8859-1"', xoai(), "charset"),
    ("datacite", "application/vnd.api+json", b'{"title":"\xff"}', "UTF-8"),
    ("mods", "application/mods+xml", "<mods>São Paulo</mods>".encode("utf-16"), "UTF-8"),
])
def test_encoding_error_links_to_exact_original(client, publish, schema, declared, raw, reason):
    publish(schema, declared, raw)
    for query in ("?metadata", "?metadata=oai_dc"):
        failed = client.get(ARK + query, follow_redirects=False)
        assert failed.status_code == 502
        detail = failed.json()["detail"]
        assert detail["code"] == "invalid_source"
        assert reason in detail["message"]
        assert failed.headers["link"] == '<?metadata=original>; rel="alternate"'
        original = client.get(ARK + detail["original"])
        assert original.status_code == 200
        assert original.content == raw


def test_original_accepts_declared_utf8_and_emits_safe_headers(client, publish):
    raw = xoai()
    publish("xoai", 'application/xml; charset="UTF-8"', raw)
    response = client.get(ARK + "?metadata=original")
    assert response.content == raw
    assert response.headers["content-type"] == XML_UTF8
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-security-policy"] == "sandbox; default-src 'none'"
    for target in ("xoai", "oai_dc"):
        generated = client.get(ARK + "?metadata=" + target)
        assert generated.headers["content-security-policy"] == (
            "sandbox; default-src 'none'; style-src 'unsafe-inline'"
        )


def test_unsupported_and_missing_reference(client, mock_storage):
    data = {"title": "T", "authors": ["A"], "year": 2026,
            "original_metadata": {"schema": "xoai", "media_type": "application/xml"}}
    mock_storage.get_document.return_value = StoredDocument(json.dumps(data).encode(), "application/json")
    mock_storage.get_document.side_effect = None
    assert client.get(ARK + "?metadata=original").status_code == 404
    assert mock_storage.get_document.call_count == 1


def test_public_openapi_documents_representation_parameter(client):
    schema = client.get("/openapi.json").json()
    params = schema["paths"]["/api/v1/arks/{ark}"]["get"]["parameters"]
    metadata = next(p["schema"] for p in params if p["name"] == "metadata")
    assert metadata["default"] == "oai_dc"
    assert set(metadata["enum"]) == {"original", "oai_dc", "xoai", "dim", "mods", "datacite", "openaire4"}


@pytest.mark.parametrize("backend", ["rpc", "storage"])
def test_unexpected_transport_failure_is_sanitized(client, mock_corelib, mock_storage, backend):
    method = mock_corelib.get_ark if backend == "rpc" else mock_storage.get_document
    method.side_effect = RuntimeError("internal credential")
    response = client.get(ARK + "?metadata")
    assert response.status_code == 502
    assert "internal credential" not in response.text

@pytest.mark.parametrize("method", ["get", "head"])
@pytest.mark.parametrize(("schema", "mime"), [
    ("local:archivo-v2", "application/vnd.example.archive+xml"),
    ("mods", "application/octet-stream"),
    ("mods", "application/vnd.example+json"),
    ("datacite", "text/plain"),
])
def test_unavailable_reader_or_crosswalk_links_original(client, publish, mock_storage, method, schema, mime):
    raw = ('\ufeff<archivo>São · العربية · 日本語</archivo>\r\n').encode()
    publish(schema, mime, raw)
    request = getattr(client, method)
    fallback = request(ARK + "?metadata", follow_redirects=False)
    assert fallback.status_code == 303
    assert fallback.headers["location"] == "?metadata=original"
    assert mock_storage.get_document.call_count == 1  # L1 is enough to decide availability.

    for target in ("mods", "oai_dc"):
        unavailable = request(ARK + "?metadata=" + target)
        assert unavailable.status_code == 406
        assert unavailable.headers["link"] == '<?metadata=original>; rel="alternate"'
        if method == "get":
            detail = unavailable.json()["detail"]
            assert (detail["source_schema"], detail["requested_format"]) == (schema, target)
            assert detail["original"] == fallback.headers["location"]

    followed = request(ARK + "?metadata", follow_redirects=True)
    direct = request(ARK + "?metadata=original")
    assert followed.status_code == direct.status_code == 200
    assert followed.headers["content-type"] == direct.headers["content-type"] == mime
    assert followed.content == direct.content == (raw if method == "get" else b"")
    assert int(direct.headers["content-length"]) == len(raw)
    assert client.get(ARK + "?info").json()["metadata_schema"] == schema


def test_original_remains_readable_with_invalid_stored_media_type(client, publish):
    publish("local", "text/plain\r\nX-Other: injected", b"original")
    response = client.get(ARK + "?metadata=original")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/octet-stream"
    assert "x-other" not in response.headers
    assert response.content == b"original"

@pytest.mark.parametrize("metadata_default", ["mods"])
def test_configured_default_and_explicit_override(client, publish):
    publish("xoai", "application/xml", xoai())
    default = client.get(ARK + "?metadata")
    assert default.status_code == 200
    assert ET.fromstring(default.content).tag == f"{{{NS['m']}}}mods"
    assert client.head(ARK + "?metadata=").headers == default.headers
    explicit = client.get(ARK + "?metadata=oai_dc")
    assert ET.fromstring(explicit.content).tag == f"{{{NS['oai_dc']}}}dc"
    docs = client.get("/openapi.json").json()["paths"]["/api/v1/arks/{ark}"]
    for method in ("get", "head"):
        parameter = next(p for p in docs[method]["parameters"] if p["name"] == "metadata")
        assert parameter["schema"]["default"] == "mods"


@pytest.mark.parametrize("metadata_default", ["mods"])
def test_configured_default_falls_back_for_dc_source(client):
    for request in (client.get, client.head):
        implicit = request(ARK + "?metadata", follow_redirects=False)
        assert implicit.status_code == 303
        assert implicit.headers["location"] == "?metadata=original"
        assert request(ARK + "?metadata=mods").status_code == 406
    assert client.get(ARK + "?metadata").content == client.get(ARK + "?metadata=original").content


@pytest.mark.parametrize("metadata_default", ["original"])
def test_original_default_preserves_unknown_deposit(client, publish):
    raw = b"untouched\r\n"
    publish("unknown-profile", "text/plain", raw)
    response = client.get(ARK + "?metadata", follow_redirects=False)
    assert response.status_code == 200
    assert response.content == raw
    assert client.get(ARK + "?metadata=oai_dc").status_code == 406


def test_unsupported_metadata_default_is_reported_at_startup(monkeypatch):
    from pydantic import ValidationError
    from app.config import Settings

    monkeypatch.setenv("RESOLVER_DEFAULT_METADATA_SCHEMA", "moods")
    with pytest.raises(ValidationError, match="RESOLVER_DEFAULT_METADATA_SCHEMA"):
        Settings(_env_file=None)


@pytest.mark.parametrize("target", ["xoai", "oai_dc", ""])
def test_xml_source_view_preserves_generated_bytes(client, publish, target):
    raw = xoai()
    publish("xoai", "application/xml", raw)
    url = ARK + "?metadata=" + target
    source = client.get(url + "&view=source")
    assert source.status_code == 200
    assert source.content == client.get(url).content
    assert source.headers["content-type"] == "text/plain; charset=utf-8"
    assert source.headers["x-content-type-options"] == "nosniff"
    assert source.headers["content-security-policy"] == "sandbox; default-src 'none'"
    original = client.get(ARK + "?metadata=original&view=source")
    assert original.content == raw
    assert original.headers["content-type"] == "application/xml"
