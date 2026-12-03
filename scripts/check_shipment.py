import json
from dataclasses import asdict
from datetime import datetime, timezone

from dispatch_kb.logistics_service import EventKind, ShipmentEvent, decide_exception


event = ShipmentEvent(
    shipment_id="SHP-2048",
    event_id="evt-delivery-1",
    kind=EventKind.DELIVERED,
    occurred_at=datetime(2026, 9, 30, 14, 10, tzinfo=timezone.utc),
    promised_at=datetime(2026, 9, 30, 18, 0, tzinfo=timezone.utc),
    location="Suzhou sorting hub",
    note="Carrier marked the parcel delivered",
)

decision = decide_exception(event, now=datetime(2026, 9, 30, 14, 15, tzinfo=timezone.utc))
print(json.dumps(asdict(decision), indent=2))
