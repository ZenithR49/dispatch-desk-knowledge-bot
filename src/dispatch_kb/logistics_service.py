from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import re


class EventKind(str, Enum):
    PICKED_UP = "picked_up"
    IN_TRANSIT = "in_transit"
    DELIVERY_ATTEMPTED = "delivery_attempted"
    DELIVERED = "delivered"
    EXCEPTION = "exception"


@dataclass
class ProofOfDelivery:
    document_ref: str
    sha256: str
    signed_by: str

    def __post_init__(self) -> None:
        if not self.document_ref or not self.signed_by:
            raise ValueError("proof document_ref and signed_by must not be empty")
        if re.fullmatch(r"[a-f0-9]{64}", self.sha256) is None:
            raise ValueError("proof sha256 must be a lowercase SHA-256 digest")


@dataclass
class ShipmentEvent:
    shipment_id: str
    event_id: str
    kind: EventKind
    occurred_at: datetime
    promised_at: datetime
    location: str
    note: str = ""
    proof: ProofOfDelivery | None = None

    def __post_init__(self) -> None:
        if not self.shipment_id or not self.event_id or not self.location:
            raise ValueError("shipment_id, event_id, and location must not be empty")
        if not isinstance(self.kind, EventKind):
            self.kind = EventKind(self.kind)
        if isinstance(self.proof, dict):
            self.proof = ProofOfDelivery(**self.proof)


@dataclass
class ExceptionDecision:
    shipment_id: str
    action: str
    reason: str


def decide_exception(event: ShipmentEvent, now: datetime | None = None) -> ExceptionDecision:
    clock = now or datetime.now(timezone.utc)
    if event.kind == EventKind.DELIVERED and event.proof is None:
        return ExceptionDecision(
            shipment_id=event.shipment_id,
            action="escalate",
            reason="delivered event has no proof-of-delivery record",
        )
    if event.kind != EventKind.DELIVERED and clock > event.promised_at:
        return ExceptionDecision(
            shipment_id=event.shipment_id,
            action="escalate",
            reason="shipment is past its promised delivery time",
        )
    if event.kind == EventKind.EXCEPTION:
        return ExceptionDecision(
            shipment_id=event.shipment_id,
            action="escalate",
            reason="carrier reported an exception",
        )
    return ExceptionDecision(
        shipment_id=event.shipment_id,
        action="monitor",
        reason="shipment remains inside the expected workflow",
    )


def event_document(event: ShipmentEvent, decision: ExceptionDecision) -> str:
    proof = event.proof.document_ref if event.proof else "none"
    return (
        f"Shipment {event.shipment_id}; event {event.kind.value} at {event.location}; "
        f"occurred {event.occurred_at.isoformat()}; note: {event.note or 'none'}; "
        f"proof reference: {proof}; desk action: {decision.action}; reason: {decision.reason}."
    )
