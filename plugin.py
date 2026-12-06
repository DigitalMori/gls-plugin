from typing import Any, Dict, List, Optional

from fastapi import APIRouter

from app.core.i18n import N_
from app.core.plugins import BasePlugin
from app.plugins.gls.config import (
    CLIENT_ID_KEY, CLIENT_SECRET_KEY, CONTACT_ID_KEY, PRODUCT_KEY, SANDBOX_KEY, SENDER_ADDRESS_KEY,
    SENDER_CITY_KEY, SENDER_COUNTRY_KEY, SENDER_NAME_KEY, SENDER_POSTAL_CODE_KEY,
)
from app.plugins.gls.models import GlsShipmentORM
from app.plugins.gls.repository import GlsShipmentRepository
from app.plugins.gls.router import MANAGE_PERMISSION, router as gls_router

ORDER_PANEL_TEMPLATE = "gls/templates/order_label_overlay.jinja2"


def _text_field(key: str, label: str, description: str) -> Dict[str, Any]:
    return {"key": key, "label": label, "type": "text", "default": "", "description": description}


class GlsPlugin(BasePlugin):
    """Shipping labels, GLS tracking numbers and delivery status through the GLS Web API (ShipIT)."""

    id = "gls"
    name = "GLS"
    version = "1.0.0"
    description = "Buy GLS labels for orders from the back office and keep tracking and delivery status in sync."
    author = "ZenShop Team"

    def get_models(self) -> List[Any]:
        return [GlsShipmentORM]

    def get_api_router(self) -> Optional[APIRouter]:
        return gls_router

    def get_backoffice_overlays(self) -> List[Dict[str, str]]:
        return [{"template": ORDER_PANEL_TEMPLATE, "permission": MANAGE_PERMISSION}]

    def get_shipment_tracking(self, order_id: int, session: Any) -> Optional[Dict[str, str]]:
        """Carrier and tracking of the order's shipment, for the "order shipped" email."""
        shipment = GlsShipmentRepository(session).for_order(order_id)
        if shipment is None or not shipment.tracking_number:
            return None
        return {
            "carrier_name": "GLS",
            "tracking_code": shipment.tracking_number,
            "tracking_url": shipment.tracking_url or "",
        }

    def get_extra_settings_schema(self) -> List[Dict[str, Any]]:
        return [
            _text_field(CLIENT_ID_KEY, N_("GLS client ID"),
                        N_("Client ID of your GLS Web API (ShipIT) application, from the GLS developer portal. Stored encrypted.")),
            _text_field(CLIENT_SECRET_KEY, N_("GLS client secret"),
                        N_("Client secret of the same application. Stored encrypted.")),
            {
                "key": SANDBOX_KEY,
                "label": N_("Use the GLS sandbox"),
                "type": "boolean",
                "default": False,
                "description": N_("Send requests to the GLS test environment: the labels it returns are not valid for shipping."),
            },
            _text_field(CONTACT_ID_KEY, N_("GLS contact ID"),
                        N_("Optional when the sender address below is filled in. Your GLS contact ID (shipper) from your GLS agreement.")),
            _text_field(PRODUCT_KEY, N_("GLS product"),
                        N_("PARCEL (default) or EXPRESS, as contracted with GLS.")),
            _text_field(SENDER_NAME_KEY, N_("Sender: name"), N_("Name or company printed as sender when no GLS contact ID is set.")),
            _text_field(SENDER_ADDRESS_KEY, N_("Sender: street and number"), N_("Street and house number of the sender.")),
            _text_field(SENDER_POSTAL_CODE_KEY, N_("Sender: postal code"), N_("Postal code of the sender.")),
            _text_field(SENDER_CITY_KEY, N_("Sender: city"), N_("City of the sender.")),
            _text_field(SENDER_COUNTRY_KEY, N_("Sender: country"), N_("Two-letter ISO country code of the sender (e.g. IT).")),
        ]
