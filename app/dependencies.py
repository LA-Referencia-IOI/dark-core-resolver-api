"""Construct long-lived, read-only clients for one Resolver application."""

from dark_core_lib import CoreConfig, DARKCoreClient, get_metadata_storage
from dark_core_lib.metadata import MetadataStorage

from app.config import Settings


def build_core_client(settings: Settings) -> DARKCoreClient:
    settings.validate_blockchain_config()
    return DARKCoreClient(CoreConfig(
        rpc_url=settings.dark_rpc_url, chain_id=settings.dark_chain_id,
        dark_contract_address=settings.dark_contract_address, read_only=True,
        validate_chain_id=settings.dark_validate_chain_id,
    ))


def build_storage(settings: Settings) -> MetadataStorage:
    storage_type = settings.metadata_storage_type.lower()
    if storage_type == "filesystem":
        return get_metadata_storage(storage_type="filesystem", storage_path=settings.metadata_storage_path,
                                    read_only=True)
    if storage_type == "store_api":
        return get_metadata_storage(storage_type="store_api", store_api_url=settings.metadata_store_api_url,
                                    timeout_seconds=settings.metadata_store_api_timeout_seconds)
    raise ValueError("Unsupported metadata storage type")
