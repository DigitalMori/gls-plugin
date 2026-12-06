import base64
import json
import re
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.plugins.gls.address import split_address
from app.plugins.gls.client import GlsAPIError, GlsClient
from app.plugins.gls.config import GlsConfig
from app.plugins.gls.errors import GlsNotConfiguredError, GlsShipmentError, GlsShipmentNotFoundError
from app.plugins.gls.service import ShipmentService, shipment_payload
from app.plugins.gls.sync import DeliverySync
from app.plugins.gls.tracking import parse_tracking

CONFIG = GlsConfig(client_id="id", client_secret="sec", contact_id="276A123456", sandbox=True)
PDF = b"%PDF-1.4 label"
CREATED = {"CreatedShipment": {
    "ParcelData": [{"TrackID": "TRK1", "ParcelNumber": "123456789"}],
    "PrintData": [{"Data": base64.b64encode(PDF).decode(), "LabelFormat": "PDF"}],
}}


def _order(**kw):
    base = dict(id=5, order_number="ZS-5", status="processing", delivery_method="shipping", shipping_name="Mario Rossi",
                shipping_address="Via Roma 12/A", shipping_city="Milano", shipping_postal_code="20100", shipping_country="it",
                shipping_phone="123", shipping_email="m@x.it", total_weight=0.0)
    base.update(kw)
    return SimpleNamespace(**base)


class FakeShipments:
    def __init__(self):
        self.rows = {}
    def for_order(self, oid): return self.rows.get(oid)
    def add(self, s): self.rows[s.order_id] = s; return s
    def delete(self, s): self.rows.pop(s.order_id, None)
    def commit(self): pass


class FakeOrders:
    def __init__(self): self.calls = []
    def update_status(self, oid, status, user=None): self.calls.append((oid, status))


def _client(handler, config=CONFIG):
    def wrapped(req):
        if req.url.path.endswith("/oauth2/v2/token"):
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        return handler(req)
    return GlsClient(config, transport=httpx.MockTransport(wrapped))


def _service(handler, orders=None, order=None, config=CONFIG):
    shipments = FakeShipments()
    return ShipmentService(_client(handler, config), config, shipments, lambda oid: order or _order(), orders=orders), shipments


def _ok(req):
    return httpx.Response(200, json=CREATED)


def test_config_parsing_and_capabilities():
    c = GlsConfig.from_settings({"gls_sandbox": "true", "gls_product": "express", "gls_contact_id": " 1 2 ", "gls_sender_country": "it"})
    assert c.sandbox and c.product == "EXPRESS" and c.contact_id == "1 2" and c.sender_country == "IT"
    assert not c.configured and not c.can_buy_labels
    assert GlsConfig.from_settings({"gls_product": "weird"}).product == "PARCEL"
    assert not GlsConfig("id", "sec").can_buy_labels
    assert CONFIG.can_buy_labels
    sender = GlsConfig("id", "sec", sender_name="Shop", sender_address="Via X 1", sender_postal_code="20100", sender_city="Milano", sender_country="IT")
    assert sender.can_buy_labels


@pytest.mark.parametrize("line,expected", [
    ("Via Roma 12/A", ("Via Roma", "12/A")), ("12 Baker Street", ("Baker Street", "12")), ("Piazza Duomo", ("Piazza Duomo", "")),
])
def test_split_address(line, expected):
    assert split_address(line) == expected


def test_payload_shape():
    p = shipment_payload(_order(), CONFIG)
    unit = p["Shipment"]["ShipmentUnit"][0]
    address = p["Shipment"]["Consignee"]["Address"]
    assert unit["Weight"] == 0.1 and address["Street"] == "Via Roma" and address["StreetNumber"] == "12/A"
    assert address["CountryCode"] == "IT" and p["Shipment"]["Shipper"] == {"ContactID": "276A123456"}
    assert p["Shipment"]["Product"] == "PARCEL" and p["PrintingOptions"]["ReturnLabels"]["LabelFormat"] == "PDF"


def test_payload_uses_sender_address_without_contact_id():
    cfg = GlsConfig("id", "sec", sender_name="Shop", sender_address="Via X 1", sender_postal_code="20100", sender_city="Milano", sender_country="IT")
    shipper = shipment_payload(_order(), cfg)["Shipment"]["Shipper"]["Address"]
    assert shipper["Name1"] == "Shop" and shipper["Street"] == "Via X" and shipper["ZIPCode"] == "20100"


def test_client_authenticates_and_targets_sandbox():
    seen = []
    def handler(req):
        seen.append((str(req.url), req.headers["authorization"]))
        return httpx.Response(200, json=CREATED)
    _client(handler).create_shipment({})
    assert seen == [("https://api-sandbox.gls-group.net/shipit-farm/v1/backend/rs/shipments", "Bearer tok")]
    seen.clear()
    _client(handler, GlsConfig("id", "sec")).create_shipment({})
    assert seen[0][0].startswith("https://api.gls-group.net/")


def test_client_error_mapping():
    with pytest.raises(GlsAPIError, match="Bad zip") as e:
        _client(lambda r: httpx.Response(400, json={"message": "Bad zip"})).create_shipment({})
    assert e.value.status_code == 400
    with pytest.raises(GlsAPIError, match="Consignee invalid"):
        _client(lambda r: httpx.Response(422, json={"details": [{"message": "Consignee invalid"}]})).create_shipment({})
    with pytest.raises(GlsAPIError, match="answered 500"):
        _client(lambda r: httpx.Response(500, text="boom")).create_shipment({})
    with pytest.raises(GlsAPIError, match="Invalid response"):
        _client(lambda r: httpx.Response(200, text="not json")).create_shipment({})
    with pytest.raises(GlsAPIError, match="not configured"):
        GlsClient(GlsConfig()).create_shipment({})


def test_client_reports_auth_and_network_failures():
    bad = GlsClient(CONFIG, transport=httpx.MockTransport(lambda r: httpx.Response(401, json={"error_description": "bad client"})))
    with pytest.raises(GlsAPIError, match="bad client"):
        bad.create_shipment({})
    def boom(req): raise httpx.ConnectError("down")
    with pytest.raises(GlsAPIError, match="Could not reach"):
        GlsClient(CONFIG, transport=httpx.MockTransport(boom)).track("X")


def test_create_label_stores_pdf_and_marks_shipped_once():
    seen = []
    def handler(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json=CREATED)
    orders = FakeOrders()
    service, _ = _service(handler, orders)
    first = service.create_label(5)
    again = service.create_label(5)
    assert first is again and len(seen) == 1
    assert (first.track_id, first.tracking_number, first.parcel_number) == ("TRK1", "TRK1", "123456789")
    assert "TRK1" in first.tracking_url
    assert service.label_pdf(5) == PDF
    assert orders.calls == [(5, "shipped")]


def test_create_label_preconditions():
    service, _ = _service(_ok, config=GlsConfig("i", "s"))
    with pytest.raises(GlsNotConfiguredError):
        service.create_label(5)
    service, _ = _service(_ok, order=_order(delivery_method="store_pickup"))
    with pytest.raises(GlsShipmentError):
        service.create_label(5)
    service, _ = _service(_ok, order=_order(shipping_city=""))
    with pytest.raises(GlsShipmentError, match="city"):
        service.create_label(5)


def test_gls_error_is_reported_without_storing():
    service, shipments = _service(lambda r: httpx.Response(400, json={"message": "Invalid ZIP"}))
    with pytest.raises(GlsShipmentError, match="Invalid ZIP"):
        service.create_label(5)
    assert shipments.rows == {}
    service, shipments = _service(lambda r: httpx.Response(200, json={"CreatedShipment": {}}))
    with pytest.raises(GlsShipmentError, match="Invalid response"):
        service.create_label(5)


def test_label_missing_and_cancel():
    calls = []
    service, shipments = _service(lambda r: (calls.append((r.method, r.url.path)), httpx.Response(200, json=CREATED))[1])
    with pytest.raises(GlsShipmentNotFoundError):
        service.label_pdf(5)
    with pytest.raises(GlsShipmentNotFoundError):
        service.cancel(5)
    service.create_label(5)
    service.cancel(5)
    assert calls[-1] == ("POST", "/shipit-farm/v1/backend/rs/shipments/cancel/TRK1") and shipments.rows == {}


def test_cancel_failure_keeps_the_shipment():
    state = {"cancel": False}
    def handler(req):
        if "cancel" in req.url.path:
            return httpx.Response(409, json={"message": "Already collected"})
        return httpx.Response(200, json=CREATED)
    service, shipments = _service(handler)
    service.create_label(5)
    with pytest.raises(GlsShipmentError, match="Already collected"):
        service.cancel(5)
    assert 5 in shipments.rows


def _tracking(text):
    return {"UnitItem": [{"History": [{"Evtdesc": text, "Date": "2026-01-02"}, {"Evtdesc": "Picked up"}]}]}


def test_parse_tracking():
    assert parse_tracking(_tracking("Delivered")).delivered
    assert parse_tracking(_tracking("Paket zugestellt")).delivered
    assert not parse_tracking(_tracking("Not delivered")).delivered
    assert not parse_tracking(_tracking("In transit")).delivered
    assert parse_tracking({}).status == ""


def _sync(text, order_status="shipped"):
    def handler(req):
        if req.method == "GET":
            return httpx.Response(200, json=_tracking(text))
        return httpx.Response(200, json=CREATED)
    orders = FakeOrders()
    service, _ = _service(handler, orders)
    service.create_label(5)
    orders.calls.clear()
    return DeliverySync(service, orders=orders, order_status=lambda oid: order_status), orders


def test_poll_delivery_completes_a_shipped_order_only():
    sync, orders = _sync("Delivered")
    shipment = sync.sync(5)
    assert shipment.status == "delivered" and orders.calls == [(5, "completed")]
    sync, orders = _sync("Delivered", order_status="cancelled")
    sync.sync(5)
    assert orders.calls == []
    sync, orders = _sync("In transit")
    assert sync.sync(5).status == "in_transit" and orders.calls == []


def test_refresh_without_shipment_is_not_found():
    service, _ = _service(_ok)
    with pytest.raises(GlsShipmentNotFoundError):
        DeliverySync(service).sync(5)


def test_tracking_hook_and_overlay_are_declared():
    from app.core.plugin_contracts import ShipmentTrackingProvider
    from app.plugins.gls.models import GlsShipmentORM
    from app.plugins.gls.plugin import GlsPlugin
    plugin = GlsPlugin()
    assert plugin.get_backoffice_overlays()[0]["permission"] == "orders:manage"
    assert isinstance(plugin, ShipmentTrackingProvider)
    row = GlsShipmentORM(order_id=5, track_id="T9", tracking_number="T9", tracking_url="https://x/T9")

    class Repo:
        def __init__(self, session): pass
        def for_order(self, oid): return row if oid == 5 else None

    import app.plugins.gls.plugin as module
    original = module.GlsShipmentRepository
    module.GlsShipmentRepository = Repo
    try:
        assert plugin.get_shipment_tracking(5, None) == {"carrier_name": "GLS", "tracking_code": "T9", "tracking_url": "https://x/T9"}
        assert plugin.get_shipment_tracking(6, None) is None
    finally:
        module.GlsShipmentRepository = original


def test_credential_keys_are_encrypted_by_name():
    keys = [f["key"] for f in __import__("app.plugins.gls.plugin", fromlist=["x"]).GlsPlugin().get_extra_settings_schema()]
    assert all(k.startswith("gls_") for k in keys)
    assert "gls_api_key" in keys and "gls_api_secret" in keys


@pytest.mark.parametrize("code", ["it", "de", "es", "fr"])
def test_every_visible_string_is_translated(code):
    root = Path(__file__).resolve().parent.parent
    found = set(re.findall(r'N_\("((?:[^"\\]|\\.)*)"\)', (root / "plugin.py").read_text(encoding="utf-8")))
    for name in ("service.py", "client.py"):
        found |= set(re.findall(r'(?:Error|Violation)\(\s*"((?:[^"\\]|\\.)*)"[,)]', (root / name).read_text(encoding="utf-8")))
    found |= set(re.findall(r"_\('((?:[^'\\]|\\.)*)'\)", (root / "templates/order_label_overlay.jinja2").read_text(encoding="utf-8")))
    catalog = json.loads((root / "locales" / f"{code}.json").read_text(encoding="utf-8"))
    assert found and not sorted(s for s in found if s not in catalog)
