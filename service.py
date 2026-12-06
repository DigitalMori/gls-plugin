"""Buying labels and keeping shipments in step with GLS (orders are reached only through ports)."""

import base64
import binascii
import logging
from typing import Any, Callable, Dict, Optional, Protocol

from app.plugins.gls.address import split_address
from app.plugins.gls.client import GlsAPIError, GlsClient
from app.plugins.gls.config import GlsConfig
from app.plugins.gls.errors import GlsNotConfiguredError, GlsShipmentError, GlsShipmentNotFoundError
from app.plugins.gls.models import GlsShipmentORM
from app.plugins.gls.repository import GlsShipmentRepository
from app.plugins.gls.tracking import parse_tracking, tracking_url

logger = logging.getLogger(__name__)

MIN_WEIGHT_KG = 0.1  # GLS refuses lighter parcels
CARRIER_NAME = "GLS"


class IOrderStatusChanger(Protocol):
    def update_status(self, order_id: int, new_status: str, current_user: Optional[Any] = None) -> Any: ...


def _shipper(config: GlsConfig) -> Dict[str, Any]:
    if config.contact_id:
        return {"ContactID": config.contact_id}
    street, number = split_address(config.sender_address)
    return {"Address": {
        "Name1": config.sender_name, "CountryCode": config.sender_country, "ZIPCode": config.sender_postal_code,
        "City": config.sender_city, "Street": street, "StreetNumber": number,
    }}


def shipment_payload(order: Any, config: GlsConfig) -> Dict[str, Any]:
    """The ShipIT ``Shipment`` request body for ``order`` (a customer-facing order DTO)."""
    street, number = split_address(getattr(order, "shipping_address", "") or "")
    weight = max(float(getattr(order, "total_weight", 0) or 0), MIN_WEIGHT_KG)
    address: Dict[str, Any] = {
        "Name1": (getattr(order, "shipping_name", None) or "")[:40],
        "CountryCode": (getattr(order, "shipping_country", None) or "").upper(),
        "ZIPCode": getattr(order, "shipping_postal_code", None) or "",
        "City": getattr(order, "shipping_city", None) or "",
        "Street": street,
        "StreetNumber": number,
    }
    phone = getattr(order, "shipping_phone", None)
    email = getattr(order, "shipping_email", None)
    if phone:
        address["MobilePhoneNumber"] = phone
    if email:
        address["eMail"] = email
    return {
        "Shipment": {
            "Product": config.product,
            "ShipmentReference": [order.order_number],
            "Consignee": {"Address": address},
            "Shipper": _shipper(config),
            "ShipmentUnit": [{"Weight": round(weight, 2), "ShipmentUnitReference": [order.order_number]}],
        },
        "PrintingOptions": {"ReturnLabels": {"TemplateSet": "NONE", "LabelFormat": "PDF"}},
    }


def _missing_fields(payload: Dict[str, Any]) -> list:
    address = payload["Shipment"]["Consignee"]["Address"]
    required = (("Name1", "name"), ("Street", "address"), ("City", "city"), ("ZIPCode", "postal_code"), ("CountryCode", "country"))
    return [label for key, label in required if not address.get(key)]


def _label_bytes(created: Dict[str, Any]) -> Optional[bytes]:
    for item in created.get("PrintData") or []:
        data = item.get("Data") if isinstance(item, dict) else None
        if data:
            try:
                return base64.b64decode(data, validate=False)
            except (binascii.Error, ValueError):
                return None
    return None


class ShipmentService:
    def __init__(
        self,
        client: GlsClient,
        config: GlsConfig,
        shipments: GlsShipmentRepository,
        order_reader: Callable[[int], Any],
        orders: Optional[IOrderStatusChanger] = None,
    ):
        self._client = client
        self._config = config
        self._shipments = shipments
        self._order_reader = order_reader
        self._orders = orders

    def shipment_of(self, order_id: int) -> Optional[GlsShipmentORM]:
        return self._shipments.for_order(order_id)

    def create_label(self, order_id: int, current_user: Optional[Any] = None, mark_shipped: bool = True) -> GlsShipmentORM:
        """Idempotent: an order that already has a shipment gets that shipment back."""
        if not self._config.can_buy_labels:
            raise GlsNotConfiguredError("Set the GLS credentials and the sender in the plugin settings.")
        existing = self._shipments.for_order(order_id)
        if existing is not None:
            return existing
        order = self._order_reader(order_id)
        if getattr(order, "delivery_method", "shipping") != "shipping":
            raise GlsShipmentError("Only orders shipped by courier can get a label.")
        payload = shipment_payload(order, self._config)
        missing = _missing_fields(payload)
        if missing:
            raise GlsShipmentError("The order is missing: " + ", ".join(missing) + ".")
        try:
            created = self._client.create_shipment(payload)
        except GlsAPIError as exc:
            raise GlsShipmentError(str(exc)) from exc
        parcels = created.get("ParcelData") or []
        parcel = parcels[0] if parcels and isinstance(parcels[0], dict) else {}
        track_id = str(parcel.get("TrackID") or "").strip()
        if not track_id:
            raise GlsShipmentError("Invalid response from GLS.")
        shipment = self._shipments.add(GlsShipmentORM(
            order_id=order_id,
            track_id=track_id,
            parcel_number=str(parcel.get("ParcelNumber") or "") or None,
            tracking_number=track_id,
            tracking_url=tracking_url(track_id),
            label_pdf=_label_bytes(created),
            status="created",
        ))
        self._shipments.commit()
        if mark_shipped and self._orders is not None:
            self._mark_shipped(order, current_user)
        return shipment

    def _mark_shipped(self, order: Any, current_user: Optional[Any]) -> None:
        if getattr(order, "status", None) in ("pending", "processing"):
            try:
                self._orders.update_status(order.id, "shipped", current_user)
            except Exception:  # the label is bought and stored: a status refusal must not hide it
                logger.warning("Order %s could not be marked as shipped after its label was created.", order.id, exc_info=True)

    def label_pdf(self, order_id: int) -> bytes:
        shipment = self._shipments.for_order(order_id)
        if shipment is None or not shipment.label_pdf:
            raise GlsShipmentNotFoundError("No label for this order.")
        return bytes(shipment.label_pdf)

    def cancel(self, order_id: int) -> None:
        shipment = self._shipments.for_order(order_id)
        if shipment is None:
            raise GlsShipmentNotFoundError("No shipment for this order.")
        try:
            self._client.cancel_shipment(shipment.track_id)
        except GlsAPIError as exc:
            raise GlsShipmentError(str(exc)) from exc
        self._shipments.delete(shipment)
        self._shipments.commit()

    def refresh(self, order_id: int) -> GlsShipmentORM:
        """Read the tracking record from GLS and store the latest status."""
        shipment = self._shipments.for_order(order_id)
        if shipment is None:
            raise GlsShipmentNotFoundError("No shipment for this order.")
        try:
            record = self._client.track(shipment.track_id)
        except GlsAPIError as exc:
            raise GlsShipmentError(str(exc)) from exc
        state = parse_tracking(record)
        if state.status:
            shipment.status = "delivered" if state.delivered else "in_transit"
            shipment.status_message = state.status
        self._shipments.commit()
        return shipment
