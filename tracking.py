"""Reading a GLS tracking record (SRP: pure parsing, no I/O)."""

from dataclasses import dataclass
from typing import Any, Dict, List

TRACKING_PAGE = "https://gls-group.com/EU/en/parcel-tracking?match="
# GLS event descriptions are localised free text: match the delivered wording of the EU languages.
DELIVERED_MARKERS = ("delivered", "zugestellt", "consegnat", "entregad", "livré", "livre au destinataire")
NOT_DELIVERED_MARKERS = ("not delivered", "nicht zugestellt", "non consegnat", "no entregad", "non livré")


@dataclass(frozen=True)
class TrackingState:
    status: str = ""
    delivered: bool = False


def tracking_url(track_id: str) -> str:
    return f"{TRACKING_PAGE}{track_id}"


def _events(record: Dict[str, Any]) -> List[Dict[str, Any]]:
    units = record.get("UnitItem") or record.get("unitItem") or []
    unit = units[0] if isinstance(units, list) and units and isinstance(units[0], dict) else {}
    history = unit.get("History") or unit.get("history") or []
    return [e for e in history if isinstance(e, dict)] if isinstance(history, list) else []


def parse_tracking(record: Dict[str, Any]) -> TrackingState:
    """The latest event of the record (GLS lists the history newest first) and whether it is a delivery."""
    events = _events(record)
    if not events:
        return TrackingState()
    latest = events[0]
    text = str(latest.get("Evtdesc") or latest.get("evtdesc") or latest.get("Description") or "").strip()
    lowered = text.lower()
    delivered = any(m in lowered for m in DELIVERED_MARKERS) and not any(m in lowered for m in NOT_DELIVERED_MARKERS)
    return TrackingState(status=text[:200], delivered=delivered)
