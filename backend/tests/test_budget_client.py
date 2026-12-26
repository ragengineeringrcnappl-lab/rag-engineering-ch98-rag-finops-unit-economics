"""Budget gate client: fail closed on every transport failure, and recover once the control plane answers again."""

import httpx
import pytest

from app.agents.budget_gate_agent import BudgetClient, BudgetUnavailable

OK_BODY = {"action": "allow"}


def test_healthy_decision_is_returned_with_the_service_token():
    seen = {}

    def handler(request):
        seen["token"] = request.headers.get("X-Service-Token")
        return httpx.Response(200, json=OK_BODY)

    client = BudgetClient("http://control", "secret-token-value", 1.0, transport=httpx.MockTransport(handler))
    assert client.decide({"request_id": "r"}) == OK_BODY
    assert seen["token"] == "secret-token-value"


def test_connection_failure_fails_closed():
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    client = BudgetClient("http://control", "s", 1.0, transport=httpx.MockTransport(handler))
    with pytest.raises(BudgetUnavailable):
        client.decide({})


def test_server_error_fails_closed():
    client = BudgetClient("http://control", "s", 1.0,
                          transport=httpx.MockTransport(lambda r: httpx.Response(503, json={})))
    with pytest.raises(BudgetUnavailable):
        client.decide({})


def test_recovers_on_the_next_request_after_the_control_plane_comes_back():
    outcomes = iter([httpx.ConnectTimeout("slow", request=None), None])

    def handler(request):
        step = next(outcomes)
        if step is not None:
            raise step
        return httpx.Response(200, json=OK_BODY)

    client = BudgetClient("http://control", "s", 1.0, transport=httpx.MockTransport(handler))
    with pytest.raises(BudgetUnavailable):
        client.decide({})
    assert client.decide({}) == OK_BODY
