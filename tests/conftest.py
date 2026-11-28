"""Pytest fixtures for dARK Core Resolver API."""

import json
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient


from dark_core_lib.metadata import MetadataNotFoundError, StoredDocument
from dark_core_lib.models import ARKInfo

from app.config import get_settings
from app.main import create_app


DC_RECORD = b'<oai_dc:dc xmlns:oai_dc="http://www.openarchives.org/OAI/2.0/oai_dc/" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>Test Resource</dc:title></oai_dc:dc>'


@pytest.fixture
def mock_corelib():
    """Mock blockchain client."""
    mock = MagicMock()
    mock.is_connected.return_value = True
    mock.get_block_number.return_value = 4242
    mock.get_ark.return_value = ARKInfo(
        naan="12345",
        name="test001",
        url="https://example.org/object/1",
        cid="internal-level1-cid",
        owner="0x1234567890123456789012345678901234567890",
        created_at=datetime(2026, 1, 21, 12, 0, 0),
        updated_at=datetime(2026, 1, 21, 13, 0, 0),
    )
    return mock


@pytest.fixture
def level1_payload():
    """Canonical Level-1 payload used in resolver tests."""
    return {
        "$schema": "https://dark.la-referencia.info/schemas/ark-metadata/v1",
        "schema_version": "1.0",
        "ark": "ark:/12345/test001",
        "title": "Test Resource",
        "authors": ["Doe, Jane"],
        "year": 2025,
        "publisher": "Test Publisher",
        "resource_type": "dataset",
        "language": "en",
        "abstract": "Resolver test payload",
        "subjects": ["testing", "resolver"],
        "rights": "CC-BY",
        "alternate_identifiers": [{"schema": "doi", "value": "10.1234/demo"}],
        "alternate_urls": ["https://example.org/alt/1"],
        "original_metadata": {
            "schema": "oai_dc",
            "media_type": "application/xml",
            "cid": "internal-level2-cid",
        },
    }


@pytest.fixture
def mock_storage(level1_payload):
    """Mock metadata storage backend."""
    mock = MagicMock()
    mock.health_check.return_value = True

    documents = {
        "internal-level1-cid": StoredDocument(
            content=json.dumps(level1_payload).encode("utf-8"),
            content_type="application/json",
        ),
        "internal-level2-cid": StoredDocument(
            content=DC_RECORD,
            content_type="application/octet-stream",
        ),
    }

    def _get_document(cid: str):
        if cid not in documents:
            raise MetadataNotFoundError(cid)
        return documents[cid]

    mock.get_document.side_effect = _get_document
    return mock


@pytest.fixture
def metadata_default():
    return None


@pytest.fixture
def crosswalk_max_bytes():
    return None


@pytest.fixture
def client(mock_corelib, mock_storage, metadata_default, crosswalk_max_bytes, monkeypatch, request):
    """Create a test client with mocked dependencies."""
    if metadata_default is None:
        monkeypatch.delenv("RESOLVER_DEFAULT_METADATA_SCHEMA", raising=False)
    else:
        monkeypatch.setenv("RESOLVER_DEFAULT_METADATA_SCHEMA", metadata_default)
    if crosswalk_max_bytes is not None:
        monkeypatch.setenv("CROSSWALK_MAX_BYTES", str(crosswalk_max_bytes))
    get_settings.cache_clear()
    request.addfinalizer(get_settings.cache_clear)
    app = create_app()
    with patch("app.main.build_core_client", return_value=mock_corelib):
        with patch("app.main.build_storage", return_value=mock_storage):
            with TestClient(app) as test_client:
                yield test_client
    mock_storage.close.assert_called_once()


@pytest.fixture
def publish(mock_storage, level1_payload):
    """Serve a specific source document through the same chain and storage path."""
    def install(schema, mime, content):
        level1_payload["original_metadata"].update(schema=schema, media_type=mime)
        l1 = json.dumps(level1_payload, ensure_ascii=False).encode()
        mock_storage.get_document.side_effect = lambda cid: StoredDocument(
            content=l1 if cid == "internal-level1-cid" else content,
            content_type="application/octet-stream",
        )
    return install
