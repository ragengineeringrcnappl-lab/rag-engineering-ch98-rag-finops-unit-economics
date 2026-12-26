"""Every endpoint is documented: summary, tag, and the error responses the caller must handle."""

from app.control_plane.api import app as control_app
from app.data_plane.api import app as data_app


def _operations(app):
    for route in app.routes:
        if not hasattr(route, "methods") or route.path.startswith(("/docs", "/redoc", "/openapi")):
            continue
        for method in route.methods:
            if method in ("HEAD", "OPTIONS"):
                continue
            yield route.path, method, route


def test_every_control_endpoint_has_a_summary_and_a_tag():
    for path, method, route in _operations(control_app):
        assert route.summary, f"{method} {path} has no summary"
        assert route.tags, f"{method} {path} has no tag"


def test_every_data_endpoint_has_a_summary_and_a_tag():
    for path, method, route in _operations(data_app):
        assert route.summary, f"{method} {path} has no summary"
        assert route.tags, f"{method} {path} has no tag"


def test_query_endpoint_documents_its_budget_status_codes():
    spec = data_app.openapi()
    responses = spec["paths"]["/v1/query"]["post"]["responses"]
    for code in ("200", "402", "403", "429", "503"):
        assert code in responses


def test_openapi_documents_are_served_by_both_services():
    assert control_app.openapi()["info"]["title"].startswith("RAG FinOps")
    assert data_app.openapi()["info"]["title"].startswith("RAG FinOps")
