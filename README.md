# dark-core-resolver-api

New platform developer: follow [developer onboarding](https://github.com/LA-Referencia-IOI/dark-deployer/blob/main/docs/developer-onboarding.md)
for the complete local stack, signed requests and component iteration.

Read-only ARK resolution service backed by blockchain and shared metadata storage.

## Overview

`dark-core-resolver-api` is the public read-only side of the dARK stack.

- blockchain is the source of truth for ARK existence and target URLs
- L1 is always stored as JSON
- L2 is stored as raw bytes
- `dark-store-api` is raw storage only; the resolver reconstructs L2 semantics from `L1.original_metadata`

The service does not keep:

- local lifecycle database
- worker process
- write endpoints

## Behavior

- `GET /api/v1/arks/{ark}` redirects to the on-chain target
- `GET /api/v1/arks/{ark}?info` returns a public Level-1 projection
- `GET /api/v1/arks/{ark}?metadata` prefers the configured representation (`RESOLVER_DEFAULT_METADATA_SCHEMA`, initially `oai_dc`) and redirects to the original when the conversion is unavailable
- `?metadata=<format>` selects a representation from the [conversion matrix](docs/api-reference.md)
- `?metadata=oai_dc&view=source` displays the generated XML with literal tags and whitespace in browsers such as Safari. See [Reading XML in a browser](docs/api-reference.md#reading-xml-in-a-browser).
- `?metadata=original` returns the exact published Level-2 bytes and their declared media type

The [MIME and UTF-8 deposit contract](docs/api-reference.md#mime-types-and-the-utf-8-deposit-contract)
describes the XML and JSON readers, the original download, and how to diagnose
an encoding mismatch.

The `?info` projection omits internal metadata CIDs. The `?metadata=original` view
returns the original document unchanged, including any identifiers it contains.

## Resolution Model

```text
blockchain cid -> load raw L1 JSON from shared storage -> load raw L2 bytes from shared storage
```

- default resolution uses only the on-chain target
- `?info` uses blockchain + L1
- `?metadata` uses blockchain + L1 + L2

## Shared Dependencies

This service relies on `dark-core-lib` for:

- `DARKCoreClient` in `read_only=True`
- `parse_ark_id(...)`
- `dark_core_lib.metadata.MetadataService`
- `dark_core_lib.metadata.get_metadata_storage(...)`

That keeps the minter and resolver aligned on:

- the Level-1 schema
- the Level-2 reference shape: `schema`, `media_type`, `cid`
- content-type reconstruction for `?metadata`

## Operational Notes

- default runtime is `METADATA_STORAGE_TYPE=store_api`
- default public port is `8002`
- default local store URL is `http://localhost:8003`
- inside the installed Docker stack, the resolver points to `http://store-api:8003`
- with `METADATA_STORAGE_TYPE=filesystem`, the resolver must mount the same metadata directory as the minter in read-only mode
- if storage is unavailable, default redirect can still work as long as blockchain resolution is healthy

## Documentation

- [Architecture](docs/architecture.md): modules, resolution flow, failure model.
- [Configuration](docs/configuration.md): environment variables, ports, image.
- [API reference](docs/api-reference.md): resolution views, errors, health.
- [Operations](docs/operations.md): run, test, deploy, troubleshoot.
- Platform context: [dARK documentation](https://github.com/LA-Referencia-IOI/dark-deployer/blob/main/docs/README.md)
  and [architecture](https://github.com/LA-Referencia-IOI/dark-deployer/blob/main/docs/architecture.md)
  in the dark-deployer repository.

Note: the public resolver route is mounted at `/api/v1/arks/{ark}`; edge proxies
usually publish it at `/` (`/ark:NAAN/name`).
