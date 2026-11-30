# Resolver API reference

Base URL: the service root. Interactive documentation: `/docs` (Swagger UI) and
`/redoc`. Authentication: none; the service is public and read-only. CORS allows
all origins.

## Resolution

`GET` or `HEAD /api/v1/arks/{ark}`

`{ark}` is a path, so slashes are allowed: `ark:NAAN/name` (compact) or
`ark:/NAAN/name` (classic). Behind the deployer's edge proxy the public route
usually maps `/` to this path, so users see `https://host/ark:NAAN/name`.

| Query | Response | Reads |
|---|---|---|
| *(none)* | Redirect to the on-chain `url` with `RESOLVER_REDIRECT_STATUS` (default `302`) | Chain |
| `?info` | `200` JSON `ArkInfoResponse` | Chain + Level 1 |
| `?metadata` | Configured representation (OAI Dublin Core by default) if available, otherwise `303` to `?metadata=original` | Chain + Level 1, plus Level 2 for conversion |
| `?metadata=<format>` | `200` XML in the requested profile | Chain + Level 1 + Level 2 |
| `?metadata=original` | `200` exact Level-2 bytes with the media type from Level 1 | Chain + Level 1 + Level 2 |
| `?info&metadata` | `400` `Select a single ARK view` | none |

### Conversion matrix

| Source in Level 1 | Supported XML representations |
|---|---|
| `xoai` | `xoai`, `oai_dc`, `dim`, `mods`, `datacite`, `openaire4` |
| `oai_dc` | `oai_dc` |
| `dim` | `dim`, `oai_dc` |
| `mods` | `mods`, `oai_dc` |
| `datacite` (XML or JSON) | `datacite`, `oai_dc` |
| `openaire4` | `openaire4`, `oai_dc` |

For MODS, each title in a `titleInfo` includes its following subtitles in the
same language, for example `São Paulo: Memória`. Alternate and translated titles
retain their order and language in separate `dc:title` elements. A related work's
title and subtitle appear in `dc:relation`.

A request for DataCite XML from XOAI requires a DOI of the described resource,
creators, title, publisher, year of publication and resource type. OpenAIRE's
literature view applies to a publication record, including untyped DSpace items.
It uses the first resource URI as its primary identifier and a separately declared
resource DOI as an alternate identifier. The records served here have already
been published to dARK. Repository access control and withdrawn-item handling
belong to the original repository's OAI provider.

### MIME types and the UTF-8 deposit contract

Level 1 identifies the bibliographic schema and the media type of the original
Level-2 document. The Resolver uses the schema to select the crosswalk and
the media type to select its input reader.

| Declared media type in L1 | Reader | Supported source schemas |
|---|---|---|
| `application/xml`, `text/xml`, or a subtype ending in `+xml` | XML | All six schemas above |
| `application/json` or a subtype ending in `+json` | JSON | DataCite |

For example, MODS deposited as `application/mods+xml` can be requested as
`?metadata=oai_dc`. DataCite deposited as `application/vnd.api+json` can
be downloaded as JSON with `?metadata=original` or rendered as Dublin Core XML.
Every generated representation uses `application/xml; charset=utf-8`.

Minter accepts the original record as a string in its JSON request and the
publisher encodes that string as UTF-8 for L2. Clients should decode the
repository record using its source encoding before submitting it. If they emit
an XML declaration, its encoding must agree with UTF-8. For example, a client
that reads a Latin-1 file containing `São Paulo` should submit the Unicode
text and update or omit the old encoding declaration. Changing a MIME label
alone cannot repair text that was already decoded incorrectly.

To verify preservation, compare the UTF-8 bytes of the submitted string with
the body of `?metadata=original`. This includes whitespace, a deposited BOM,
JSON escapes and combining characters. The original response uses the type and
subtype recorded in L1 and includes an explicit UTF-8 charset when recorded.
The current Minter records the base type and subtype from the request. The
Resolver also handles L1 records that include parameters. Other parameters are
omitted from the response. An invalid or ambiguous MIME declaration yields
`application/octet-stream` for the original.

If a schema, reader or crosswalk is unavailable, bare `?metadata` redirects
to the original (`303`). An explicit format request returns `406` with a
query-relative alternate link. A recognized input with invalid bytes,
a conflicting charset or an invalid document returns `502 invalid_source`
for the generated view and includes a link to the original bytes.

### `ArkInfoResponse`

| Field | Source |
|---|---|
| `ark` | Canonical ARK from the chain |
| `target` | On-chain `url` |
| `created_at`, `updated_at` | On-chain timestamps |
| `metadata_schema` | `original_metadata.schema` of Level 1 |
| `title` | Required bibliographic field from Level 1 |
| `authors`, `year`, `publisher`, `resource_type`, `language`, `abstract`, `subjects`, `rights`, `alternate_urls` | Level 1, or `null` when absent |
| `alternate_identifiers` | List of `{schema, value}` or `null` when absent |

The `?info` projection does not include the internal metadata CIDs. The raw
`?metadata=original` document is returned unchanged and may itself contain identifiers.

### Errors

Representation failures return `{"detail":{"code":"...","message":"..."}}`. Other failures use a short string in `detail`.

| Status | Cause |
|---|---|
| `400` | Malformed ARK or repeated/conflicting view parameters |
| `404` | ARK not found on chain; Level-2 missing or not found (`?metadata`) |
| `406` | `unsupported_conversion` for an unavailable reader or crosswalk, or `insufficient_fields` when the target cannot be populated |
| `502` | Chain or Store read failed, published Level 1 is missing, a published document is invalid, or its L2 input exceeds `CROSSWALK_MAX_BYTES` (`source_too_large`) |
| `503` | `crosswalk_busy` while all transformation slots are in use |

## Health

| Path | Behavior |
|---|---|
| `GET /health/live` | `{"status": "alive"}`; no RPC or storage call |
| `GET /health` | Calls the chain (`blockchain_connected`, `current_block`) and storage (`metadata_storage`: `healthy` / `unhealthy`). Always `200`; `status` is `healthy` or `degraded` with an error field |

There are no `/health/read` or `/health/write` endpoints in this service (those
belong to the Store API).
