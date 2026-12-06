from typing import Optional

from sqlalchemy.orm import Session

from app.plugins.gls.models import GlsShipmentORM


class GlsShipmentRepository:
    def __init__(self, db: Session):
        self.db = db

    def for_order(self, order_id: int) -> Optional[GlsShipmentORM]:
        return self.db.query(GlsShipmentORM).filter(GlsShipmentORM.order_id == order_id).first()

    def add(self, shipment: GlsShipmentORM) -> GlsShipmentORM:
        self.db.add(shipment)
        return shipment

    def delete(self, shipment: GlsShipmentORM) -> None:
        self.db.delete(shipment)

    def commit(self) -> None:
        self.db.commit()
