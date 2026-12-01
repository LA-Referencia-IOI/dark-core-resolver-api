"""Public ARK resolution endpoints."""

from fastapi import HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse


def resolve_ark(request: Request, ark: str):
    query = request.query_params
    if len(query.getlist("info")) + len(query.getlist("metadata")) > 1:
        raise HTTPException(400, "Select a single ARK view")
    service = request.app.state.resolver
    if "metadata" in query:
        return service.build_metadata_response(ark, query["metadata"] or None,
                                               source_view=query.get("view") == "source")
    if "info" in query:
        # Safari needs an explicit charset when displaying JSON directly.
        return JSONResponse(jsonable_encoder(service.build_public_info(ark)),
                            media_type="application/json; charset=utf-8")
    return service.redirect_to_target(ark)
