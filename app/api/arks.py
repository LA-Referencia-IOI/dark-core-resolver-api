"""Public ARK resolution endpoints."""

from fastapi import HTTPException, Request


def resolve_ark(request: Request, ark: str):
    query = request.query_params
    if len(query.getlist("info")) + len(query.getlist("metadata")) > 1:
        raise HTTPException(400, "Select a single ARK view")
    service = request.app.state.resolver
    if "metadata" in query:
        return service.build_metadata_response(ark, query["metadata"] or None,
                                               source_view=query.get("view") == "source")
    if "info" in query:
        return service.build_public_info(ark)
    return service.redirect_to_target(ark)
