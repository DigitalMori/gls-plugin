"""One GLS shipment per order (the plugin owns its table)."""

from sqlalchemy import Column, DateTime, ForeignKey, Integer, LargeBinary, String, Text

from app.core.utils import utc_now
from app.db.base import Base


class GlsShipmentORM(Base):
    __tablename__ = "gls_shipments"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    order_id = Column(Integer, ForeignKey("orders.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    track_id = Column(String(60), nullable=False, unique=True, index=True)  # GLS TrackID, used to cancel and track
    parcel_number = Column(String(60), nullable=True)
    tracking_number = Column(String(120), nullable=True, index=True)
    tracking_url = Column(Text, nullable=True)
    label_pdf = Column(LargeBinary, nullable=True)  # the PDF GLS returned with the shipment (base64-decoded)
    status = Column(String(40), nullable=True)
    status_message = Column(String(200), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utc_now)
    updated_at = Column(DateTime, nullable=False, default=utc_now, onupdate=utc_now)
