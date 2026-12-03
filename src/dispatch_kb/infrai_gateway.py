from __future__ import annotations

import hashlib
import os
import time
from contextlib import contextmanager
from collections.abc import Iterator
from typing import Any

import httpx
from openai import APIStatusError, OpenAI


BASE_URL = "https://api.infrai.cc/v1"
HTTP_ORIGIN = "https://api.infrai.cc"


class InfraiError(RuntimeError):
    def __init__(self, code: str, detail: dict[str, Any], status_code: int) -> None:
        super().__init__(detail.get("message", code))
        self.code = code
        self.detail = detail
        self.status_code = status_code


class InfraiGateway:
    def __init__(self, api_key: str | None = None, transport: httpx.BaseTransport | None = None) -> None:
        self.api_key = api_key or os.environ["INFRAI_API_KEY"]
        self.http = httpx.Client(
            base_url=HTTP_ORIGIN,
            headers={"Authorization": f"Bearer {self.api_key}"},
            transport=transport,
            timeout=20.0,
        )
        # A single INFRAI_API_KEY and base_url run retrieval and the answering model.
        self.ai = OpenAI(api_key=self.api_key, base_url="https://api.infrai.cc/v1")

    def close(self) -> None:
        self.http.close()
        self.ai.close()

    def _request(
        self,
        method: str,
        path: str,
        payload: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> Any:
        headers = {"Idempotency-Key": idempotency_key} if idempotency_key else None
        for attempt in range(4):
            response = self.http.request(method=method, url=path, json=payload, headers=headers)
            try:
                envelope = response.json()
            except ValueError:
                response.raise_for_status()
                raise RuntimeError("Infrai returned a non-JSON response")

            if response.status_code == 429 and attempt < 3:
                retry_after = response.headers.get("Retry-After")
                delay = float(retry_after) if retry_after else 0.5 * (2**attempt)
                time.sleep(delay)
                continue
            if not envelope.get("ok"):
                error = envelope.get("error") or {}
                raise InfraiError(error.get("code", "INFRAI_ERROR"), error, response.status_code)
            if response.status_code >= 500:
                response.raise_for_status()
            return envelope.get("data")
        raise RuntimeError("retry loop ended without a response")

    def create_collection(self, collection: str, dimension: int) -> Any:
        return self._request(
            "POST",
            "/v1/vector/collection/create",
            {"collection": collection, "dimension": dimension, "metric": "cosine", "metadata": {"domain": "logistics"}},
            idempotency_key=f"collection:{collection}",
        )

    @staticmethod
    @contextmanager
    def _translate_ai_errors() -> Iterator[None]:
        try:
            yield
        except APIStatusError as exc:
            body = exc.body
            error = body.get("error", body) if isinstance(body, dict) else None
            detail = dict(error) if isinstance(error, dict) else {"message": str(exc)}
            raise InfraiError(detail.get("code") or "INFRAI_ERROR", detail, exc.status_code) from exc

    def embed(self, text: str) -> list[float]:
        with self._translate_ai_errors():
            result = self.ai.embeddings.create(model="text-embedding-3-small", input=text)
        return result.data[0].embedding

    def upsert_event(self, collection: str, event_id: str, embedding: list[float], metadata: dict[str, Any]) -> Any:
        return self._request(
            "POST",
            "/v1/vector/upsert",
            {"collection": collection, "vectors": [{"id": event_id, "values": embedding, "metadata": metadata}]},
            idempotency_key=f"event:{collection}:{event_id}",
        )

    def query(self, collection: str, embedding: list[float], top_k: int = 6) -> Any:
        return self._request(
            "POST",
            "/v1/vector/query",
            {"collection": collection, "embedding": embedding, "top_k": top_k, "include_metadata": True},
        )

    def rerank(self, query: str, candidates: list[str], top_k: int = 3) -> Any:
        return self._request(
            "POST",
            "/v1/ai/rerank",
            {"query": query, "candidates": candidates, "top_k": top_k, "model": "auto", "vendor": "jina"},
        )

    def answer(self, question: str, context: list[str]) -> str:
        joined = "\n".join(context)
        with self._translate_ai_errors():
            response = self.ai.chat.completions.create(
                model="auto",
                messages=[
                    {"role": "system", "content": "Answer only from the shipment context. State when evidence is absent."},
                    {"role": "user", "content": f"Shipment context:\n{joined}\n\nQuestion: {question}"},
                ],
            )
        return response.choices[0].message.content or ""

    @staticmethod
    def stable_event_id(shipment_id: str, event_id: str) -> str:
        return hashlib.sha256(f"{shipment_id}:{event_id}".encode()).hexdigest()
