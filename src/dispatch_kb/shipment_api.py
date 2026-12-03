from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .infrai_gateway import InfraiError, InfraiGateway
from .logistics_service import ExceptionDecision, ShipmentEvent, decide_exception, event_document


COLLECTION = "logistics-events"


class IndexedEvent(BaseModel):
    event: ShipmentEvent
    decision: ExceptionDecision


class KnowledgeQuestion(BaseModel):
    question: str = Field(min_length=3)


class KnowledgeAnswer(BaseModel):
    answer: str
    sources: list[str]


def _matches(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, dict):
        value = data.get("matches", data.get("results", []))
        return value if isinstance(value, list) else []
    return data if isinstance(data, list) else []


def _ranked_texts(data: Any, fallback: list[str]) -> list[str]:
    if not isinstance(data, dict):
        return fallback[:3]
    rows = data.get("results", data.get("items", []))
    if not isinstance(rows, list):
        return fallback[:3]
    texts: list[str] = []
    for row in rows:
        if isinstance(row, str):
            texts.append(row)
        elif isinstance(row, dict):
            candidate = row.get("candidate", row.get("text"))
            if isinstance(candidate, str):
                texts.append(candidate)
    return texts or fallback[:3]


def build_service(gateway: InfraiGateway | None = None) -> FastAPI:
    client = gateway or InfraiGateway()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        client.create_collection(COLLECTION, 1536)
        yield
        client.close()

    app = FastAPI(title="Dispatch Desk Knowledge Bot", lifespan=lifespan)

    @app.exception_handler(InfraiError)
    async def infrai_error_handler(_, exc: InfraiError):
        from fastapi.responses import JSONResponse

        status = exc.status_code if 400 <= exc.status_code < 500 else 502
        return JSONResponse(status_code=status, content={"detail": str(exc), "code": exc.code})

    @app.post("/shipments/events", response_model=IndexedEvent)
    def record_event(event: ShipmentEvent) -> IndexedEvent:
        decision = decide_exception(event)
        document = event_document(event, decision)
        embedding = client.embed(document)
        vector_id = client.stable_event_id(event.shipment_id, event.event_id)
        client.upsert_event(
            COLLECTION,
            vector_id,
            embedding,
            {"shipment_id": event.shipment_id, "event_id": event.event_id, "text": document},
        )
        return IndexedEvent(event=event, decision=decision)

    @app.post("/knowledge/answer", response_model=KnowledgeAnswer)
    def answer_question(request: KnowledgeQuestion) -> KnowledgeAnswer:
        matches = _matches(client.query(COLLECTION, client.embed(request.question)))
        candidates = [
            match["metadata"]["text"]
            for match in matches
            if isinstance(match, dict)
            and isinstance(match.get("metadata"), dict)
            and isinstance(match["metadata"].get("text"), str)
        ]
        if not candidates:
            raise HTTPException(status_code=404, detail="No shipment evidence matched the question")
        context = _ranked_texts(client.rerank(request.question, candidates), candidates)
        return KnowledgeAnswer(answer=client.answer(request.question, context), sources=context)

    return app


app = build_service()

