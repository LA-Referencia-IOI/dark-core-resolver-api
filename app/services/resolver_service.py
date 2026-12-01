"""Core resolution service for redirect, info, and metadata flows."""

from fastapi import HTTPException, Response
from fastapi.responses import RedirectResponse

from dark_core_lib import DARKCoreClient, parse_ark_id
from dark_core_lib.exceptions import ARKError, ARKNotFoundError
from dark_core_lib.metadata import (
    Level1Metadata,
    MetadataNotFoundError,
    MetadataService,
    MetadataStorage,
)

from app.crosswalks.formats import DEFAULT_METADATA_SCHEMA, supports_conversion
from app.crosswalks.media import MediaType
from app.crosswalks.render import XML_UTF8, Crosswalks, RepresentationError
from app.models.public import AlternateIdentifierResponse, ArkInfoResponse


class ResolverService:
    """Resolve ARKs from blockchain plus shared metadata storage."""

    def __init__(
        self,
        corelib_client: DARKCoreClient,
        metadata_storage: MetadataStorage,
        crosswalks: Crosswalks,
        redirect_status: int = 302,
        default_metadata_schema: str = DEFAULT_METADATA_SCHEMA,
    ):
        self.corelib_client = corelib_client
        self.metadata_service = MetadataService(metadata_storage)
        self.redirect_status = redirect_status
        self.crosswalks = crosswalks
        self.default_metadata_schema = default_metadata_schema

    def _get_ark_info(self, raw_ark: str):
        try:
            parsed = parse_ark_id(raw_ark)
        except ARKError as exc:
            raise HTTPException(status_code=400, detail="Invalid ARK") from exc

        try:
            return self.corelib_client.get_ark(parsed.naan, parsed.name)
        except ARKNotFoundError as exc:
            raise HTTPException(status_code=404, detail="ARK not found") from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail="Blockchain resolution failed") from exc

    def _get_level1_metadata(self, level1_cid: str) -> Level1Metadata:
        if not level1_cid:
            raise HTTPException(status_code=502, detail="Published metadata is missing")

        try:
            return self.metadata_service.load_level1(level1_cid)
        except MetadataNotFoundError as exc:
            raise HTTPException(status_code=502, detail="Published metadata not found in storage") from exc
        except ValueError as exc:
            raise HTTPException(status_code=502, detail="Invalid Level-1 metadata payload") from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail="Metadata backend unavailable") from exc

    def redirect_to_target(self, raw_ark: str) -> RedirectResponse:
        info = self._get_ark_info(raw_ark)
        return RedirectResponse(url=info.url, status_code=self.redirect_status)

    def build_public_info(self, raw_ark: str) -> ArkInfoResponse:
        info = self._get_ark_info(raw_ark)
        level1 = self._get_level1_metadata(info.cid)

        alternate_identifiers = None
        if level1.alternate_identifiers:
            alternate_identifiers = [
                AlternateIdentifierResponse(schema=item.schema_, value=item.value)
                for item in level1.alternate_identifiers
            ]

        return ArkInfoResponse(
            ark=info.ark_id,
            target=info.url,
            created_at=info.created_at,
            updated_at=info.updated_at,
            metadata_schema=level1.original_metadata.schema_,
            title=level1.title,
            authors=level1.authors,
            year=level1.year,
            publisher=level1.publisher,
            resource_type=level1.resource_type,
            language=level1.language,
            abstract=level1.abstract,
            subjects=level1.subjects,
            rights=level1.rights,
            alternate_identifiers=alternate_identifiers,
            alternate_urls=level1.alternate_urls,
        )

    def build_metadata_response(self, raw_ark: str, target: str | None, *, source_view: bool = False) -> Response:
        info = self._get_ark_info(raw_ark)
        level1 = self._get_level1_metadata(info.cid)
        ref = level1.original_metadata
        if not ref.cid:
            raise HTTPException(status_code=404, detail="Original metadata is not available")

        # A query-only link works at the public gateway and at the internal API path.
        original = "?metadata=original"
        requested = target or self.default_metadata_schema
        media = MediaType.from_l1(ref.media_type)
        if requested != "original" and not supports_conversion(ref.schema_, media.family, requested):
            return self._unavailable(target, ref.schema_, original, "unsupported_conversion",
                                     "No crosswalk is available for the source schema and media type in the requested representation")
        try:
            document = self.metadata_service.load_level2(level1)
        except MetadataNotFoundError as exc:
            raise HTTPException(status_code=404, detail="Original metadata not found in storage") from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail="Metadata backend unavailable") from exc

        policy = "sandbox; default-src 'none'"
        if requested == "original":
            content, mime = document.content, media.original_header
        else:
            try:
                content, mime = self.crosswalks.render(ref.schema_, media, document.content, requested)
                # Native XML viewers use inline styles to display their document tree.
                if source_view and mime == XML_UTF8:
                    mime = "text/plain; charset=utf-8"
                elif mime == XML_UTF8:
                    policy += "; style-src 'unsafe-inline'"
            except RepresentationError as exc:
                if exc.status == 406:
                    return self._unavailable(target, ref.schema_, original, exc.code, str(exc))
                if exc.code == "invalid_source":
                    raise HTTPException(exc.status, {"code": exc.code, "message": str(exc), "original": original},
                                        headers={"Link": f'<{original}>; rel="alternate"'}) from exc
                raise HTTPException(exc.status, {"code": exc.code, "message": str(exc)}) from exc
        return Response(content=content, headers={
            "Content-Type": mime,
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": policy,
        })

    @staticmethod
    def _unavailable(target: str | None, source: str, original: str, code: str, message: str) -> Response:
        if target is None:
            return RedirectResponse(original, status_code=303)
        raise HTTPException(406, {
            "code": code, "message": message, "source_schema": source,
            "requested_format": target, "original": original,
        }, headers={"Link": f'<{original}>; rel="alternate"'})
