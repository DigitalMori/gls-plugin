"""Delivery sync on demand: GLS has no push, so staff (or a caller) poll a shipment; a delivery completes the order."""

import logging
from typing import Callable, Optional

from app.plugins.gls.models import GlsShipmentORM
from app.plugins.gls.service import IOrderStatusChanger, ShipmentService

logger = logging.getLogger(__name__)

DELIVERED = "delivered"


class DeliverySync:
    def __init__(
        self,
        service: ShipmentService,
        orders: Optional[IOrderStatusChanger] = None,
        order_status: Optional[Callable[[int], Optional[str]]] = None,
    ):
        self._service = service
        self._orders = orders
        self._order_status = order_status

    def sync(self, order_id: int) -> GlsShipmentORM:
        shipment = self._service.refresh(order_id)
        if shipment.status == DELIVERED:
            self._complete(order_id)
        return shipment

    def _complete(self, order_id: int) -> None:
        if self._orders is None or (self._order_status and self._order_status(order_id) != "shipped"):
            return
        try:
            self._orders.update_status(order_id, "completed", None)
        except Exception:
            logger.warning("Order %s could not be completed after delivery.", order_id, exc_info=True)
