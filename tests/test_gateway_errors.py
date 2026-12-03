import httpx
import pytest
from fastapi.testclient import TestClient
from openai import OpenAI

from dispatch_kb.infrai_gateway import InfraiGateway


@pytest.mark.parametrize("operation", ["embed", "answer"])
@pytest.mark.parametrize("nested", [False, True])
def test_sdk_rejections_preserve_status_and_code(monkeypatch, operation, nested):
    monkeypatch.setenv("INFRAI_API_KEY", "test-key")
    from dispatch_kb.shipment_api import build_service

    error = {"code": "MODEL_NOT_ALLOWED", "message": "Model is unavailable"}
    gateway = InfraiGateway(api_key="test-key")
    gateway.ai.close()
    gateway.ai = OpenAI(
        api_key="test-key",
        max_retries=0,
        http_client=httpx.Client(transport=httpx.MockTransport(
            lambda request: httpx.Response(403, json={"error": error} if nested else error)
        )),
    )
    # Reach chat independently of retrieval; embeddings are exercised separately.
    if operation == "answer":
        monkeypatch.setattr(gateway, "embed", lambda text: [0.1])
        monkeypatch.setattr(gateway, "query", lambda *args: [{"metadata": {"text": "Shipment evidence"}}])
        monkeypatch.setattr(gateway, "rerank", lambda *args: {})
    try:
        client = TestClient(build_service(gateway))
        response = client.post("/knowledge/answer", json={"question": "Where is the shipment?"})
        assert response.status_code == 403
        assert response.json() == {"detail": error["message"], "code": error["code"]}
    finally:
        gateway.close()
