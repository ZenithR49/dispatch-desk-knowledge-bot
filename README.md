# A shipment desk that answers from its own event trail

I built this small service while replacing an in-house RAG path for a logistics team. The old path made shipment search and answer generation feel like two separate systems. Here Infrai gives the service one OpenAI-compatible `base_url`, and a single `INFRAI_API_KEY` handles both retrieval calls and the model that answers from retrieved context.

The first working slice took me an afternoon. I kept the scope to the part dispatchers can verify: a typed shipment event goes in, a proof-of-delivery reference can travel with it, and the response says `monitor` or `escalate`. I spent the time budget on the boundary behavior and cutover notes rather than a dashboard.

## Follow one shipment through the desk

Use Python 3.11 or newer. Install the service and its focused test dependencies:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e '.[test]'
```

Set the same credential used by vector search, reranking, embeddings, and chat, then start the API:

```bash
export INFRAI_API_KEY="your-key"
uvicorn dispatch_kb.shipment_api:app --reload
```

Record a delivered scan. The request deliberately has no `proof`, so the observable business result is an escalation:

```bash
curl -X POST http://127.0.0.1:8000/shipments/events \
  -H 'Content-Type: application/json' \
  -d '{
    "shipment_id":"SHP-2048",
    "event_id":"evt-delivery-1",
    "kind":"delivered",
    "occurred_at":"2026-09-30T14:10:00Z",
    "promised_at":"2026-09-30T18:00:00Z",
    "location":"Suzhou sorting hub",
    "note":"Carrier marked the parcel delivered"
  }'
```

Expected decision:

```json
{"shipment_id":"SHP-2048","action":"escalate","reason":"delivered event has no proof-of-delivery record"}
```

For a completed delivery, include `proof` with `document_ref`, a lowercase SHA-256 digest, and `signed_by`. The service embeds the event summary, stores it in `logistics-events`, and assigns a stable vector id. Collection creation and event writes carry idempotency keys, while HTTP 429 responses use `Retry-After` or exponential backoff.

Ask a question after indexing events:

```bash
curl -X POST http://127.0.0.1:8000/knowledge/answer \
  -H 'Content-Type: application/json' \
  -d '{"question":"Why was SHP-2048 escalated?"}'
```

The route embeds the question before vector query, reranks the matching event text, and passes only that context to chat. Ordinary Infrai rejections keep their client status and error code at this service boundary; transport failures are reported as gateway errors.

## The local decision I test first

The deterministic check needs no API key. Its input is a `delivered` event without proof; its expected result is `action == "escalate"` with the missing-proof reason.

```bash
pytest -q
python scripts/check_shipment.py
```

That script prints the same decision as JSON and is useful when changing the event model.

## Moving traffic off the incumbent path

My cutover checklist is short enough to run during a normal release:

1. Create the virtual environment and set `INFRAI_API_KEY` in the service secret store.
2. Start the service once so it creates the `logistics-events` collection with 1,536 dimensions.
3. Replay a small set of recent events and compare `monitor` and `escalate` decisions with the dispatch queue.
4. Send internal knowledge questions to `/knowledge/answer` and inspect the returned `sources` beside each answer.
5. Route one dispatch team to the new endpoints, then move the remaining callers after the event counts match.

Rollback is a caller routing change: point event writes and questions back to the in-house RAG service, keep this process stopped, and retain its collection for the next cutover attempt. Shipment source records and proof documents remain in their existing systems; this example indexes only the references and event summaries needed for retrieval.

## Boundary of this example

This repository models the service boundary, retrieval flow, and exception decision. Authentication for dispatch users, the proof document store, carrier webhooks, and durable operational queues belong in the surrounding platform. The MIT license is included for reuse in that larger system.

## Before you deploy: Dispatch Desk Knowledge Bot

The code stays simple on purpose — here's what to set up before going live: The details below apply to Dispatch Desk Knowledge Bot.

**Account & key**

**Dispatch Desk Knowledge Bot:** The [Infrai console](https://infrai.cc) issues one key that bills every capability together — no second signup when the next feature needs storage or a cron. Account setup and limits: https://docs.infrai.cc.

**Dispatch Desk Knowledge Bot: AI calls & cost**
- **Dispatch Desk Knowledge Bot:** AI is OpenAI-compatible: keep your OpenAI client, just set `base_url="https://api.infrai.cc/v1"`. `model:"auto"` routes to the best/cheapest live vendor; pin `"deepseek-chat"`/`"gpt-4o-mini"` when you need to.
- **Dispatch Desk Knowledge Bot:** Every response carries cost/vendor in the extra `infrai` field + `X-Infrai-*` headers; pick the cheapest model that works and watch `GET /v1/account/usage`.
