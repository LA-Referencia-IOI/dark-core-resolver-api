"""Build the public ARK routes with this instance's metadata preference."""

from fastapi import APIRouter

from app.api.arks import resolve_ark
from app.crosswalks.formats import REPRESENTATIONS


def build_api_router(default_metadata_schema: str) -> APIRouter:
    router = APIRouter(prefix="/arks", tags=["ARKs"])
    views = {"parameters": [
        {"name": "view", "in": "query", "schema": {"type": "string", "enum": ["source"]},
         "description": "Display generated XML as UTF-8 text with its markup and whitespace."},
        {"name": "info", "in": "query", "schema": {"type": "string"}, "allowEmptyValue": True},
        {"name": "metadata", "in": "query", "allowEmptyValue": True,
         "description": "An empty value selects this Resolver's default representation.",
         "schema": {"type": "string", "enum": list(REPRESENTATIONS), "default": default_metadata_schema}},
    ]}
    router.add_api_route("/{ark:path}", resolve_ark, methods=["HEAD"],
                         summary="Inspect ARK response headers", openapi_extra=views)
    router.add_api_route(
        "/{ark:path}", resolve_ark, methods=["GET"], summary="Resolve an ARK",
        description=("The bare ARK redirects to its target. Use ?info for public Level 1 and "
                     "?metadata for the configured representation. If unavailable, ?metadata "
                     "redirects to ?metadata=original."),
        openapi_extra=views,
    )
    return router
