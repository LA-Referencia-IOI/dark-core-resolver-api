"""Tests for dARK Core Resolver API."""

import pytest
from lxml import etree as ET

from dark_core_lib.exceptions import ARKNotFoundError
from dark_core_lib.metadata import MetadataNotFoundError


def test_get_ark_redirects_to_target(client):
    response = client.get("/api/v1/arks/ark:/12345/test001", follow_redirects=False)

    assert response.status_code == 302
    assert response.headers["location"] == "https://example.org/object/1"


def test_get_ark_info_returns_l1_without_cids(client):
    response = client.get("/api/v1/arks/ark:/12345/test001?info")

    assert response.status_code == 200
    data = response.json()
    assert data["ark"] == "ark:12345/test001"
    assert data["title"] == "Test Resource"
    assert data["authors"] == ["Doe, Jane"]
    assert data["year"] == 2025
    assert data["metadata_schema"] == "oai_dc"
    payload = response.text
    assert "internal-level1-cid" not in payload
    assert "internal-level2-cid" not in payload


def test_get_ark_metadata_defaults_to_dublin_core(client):
    response = client.get("/api/v1/arks/ark:/12345/test001?metadata")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/xml")
    assert ET.fromstring(response.content)[0].text == "Test Resource"


def test_get_original_json(client, publish):
    raw = b'{ "identifier": "10.1234/demo" }\n'
    publish("datacite", "application/json", raw)
    response = client.get("/api/v1/arks/ark:/12345/test001?metadata=original")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.content == raw


@pytest.mark.parametrize("level1_payload", [{
    "title": "Sólo un título",
    "original_metadata": {"cid": "internal-level2-cid"},
}])
def test_title_only_l1_serves_info_and_original(client, publish):
    raw = "<record><title>Sólo un título</title></record>\n".encode()
    publish("repository-profile", "application/xml", raw)
    path = "/api/v1/arks/ark:/12345/test001"

    info = client.get(path + "?info")
    assert info.status_code == 200
    assert info.headers["content-type"] == "application/json; charset=utf-8"
    assert "Sólo un título".encode("utf-8") in info.content
    data = info.json()
    assert data["title"] == "Sólo un título"
    assert data["authors"] is None
    assert data["year"] is None
    assert data["metadata_schema"] == "repository-profile"

    original = client.get(path + "?metadata=original")
    assert original.status_code == 200
    assert original.content == raw


def test_get_ark_rejects_info_and_metadata_together(client):
    response = client.get("/api/v1/arks/ark:/12345/test001?info&metadata")

    assert response.status_code == 400


def test_get_ark_returns_404_when_missing(client, mock_corelib):
    mock_corelib.get_ark.side_effect = ARKNotFoundError("missing")

    response = client.get("/api/v1/arks/ark:/12345/missing", follow_redirects=False)

    assert response.status_code == 404


def test_get_ark_info_returns_502_when_published_l1_missing(client, mock_storage):
    mock_storage.get_document.side_effect = MetadataNotFoundError("missing")

    response = client.get("/api/v1/arks/ark:/12345/test001?info")

    assert response.status_code == 502


def test_compact_input_returns_compact_info(client):
    response = client.get("/api/v1/arks/ark:12345/test001?info")
    assert response.status_code == 200
    assert response.json()["ark"] == "ark:12345/test001"


def test_repeated_prefix_slashes_are_rejected(client):
    response = client.get("/api/v1/arks/ark://12345/test001?info")
    assert response.status_code == 400
