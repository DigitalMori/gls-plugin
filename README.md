# GLS

Buy GLS labels for orders from ZenShop and keep tracking and delivery status in sync, directly with GLS (no aggregator). The core is untouched.

## Which GLS API
The plugin uses the **GLS Group Web API "ShipIT"** (REST/JSON, OAuth2 client credentials) from the GLS developer portal (api.gls-group.net). It is GLS's current official API for EU merchants: it covers all GLS Europe countries with one contract, has a sandbox, and returns the label PDF in the same call. The older MyGLS API is country-specific (one endpoint family per national GLS company) and the legacy ShipIT SOAP/web-service is being phased out, so neither fits a single plugin for EU stores.

## Setup
1. Register an application on the GLS developer portal and ask GLS to enable ShipIT for your contact ID. Paste the client ID and client secret in the plugin settings (stored encrypted).
2. Enter your GLS **contact ID**, or fill in the **sender address** fields (name, street and number, postal code, city, country) when you have no contact ID.
3. Choose the product (`PARCEL`, the default, or `EXPRESS`) as contracted with GLS.
4. Tick **Use the GLS sandbox** while testing: sandbox labels are not valid for shipping. Untick it for production.

## API (permission `orders:manage`, under `/api/v1/plugins/gls`)
- `POST /orders/{id}/parcel` creates the shipment and label (idempotent) and moves the order to *shipped*.
- `GET /orders/{id}/parcel` carrier, tracking number and URL, status.
- `GET /orders/{id}/label` the label PDF (stored in the `gls_shipments` table). `DELETE /orders/{id}/parcel` cancels the shipment at GLS.
- `POST /orders/{id}/parcel/refresh` reads the tracking events from GLS and stores the latest status. A *delivered* event completes a shipped order.

The "order shipped" email and the order detail show carrier and tracking code (the plugin answers the core's `get_shipment_tracking` hook). The order detail has a Shipping label panel (create, download, update status, cancel).

## Limits (v1.0.0)
- **No rates at checkout**: the courier fee stays the store's own weight tiers.
- **No return labels.**
- **No pickup points / parcel shop chooser**: labels are home deliveries only.
- **No push**: GLS has no delivery webhook, so status is synced on demand (button or the refresh endpoint). There is no background job; an order is completed only when someone refreshes it after delivery.
- One parcel per order, no cash on delivery, no customs documents for non-EU destinations, minimum parcel weight 0.1 kg.

## Unverified against live API
The client was written from the GLS ShipIT documentation as remembered and tested **only with mocked HTTP transports**. Nothing has been run against GLS. With real (sandbox) credentials confirm:
- the token URL (`/oauth2/v2/token`) and the sandbox host (`api-sandbox.gls-group.net`);
- the shipment endpoint (`/shipit-farm/v1/backend/rs/shipments`), the `application/glsVersion1+json` content type, and the request fields (`Shipment.Product`, `Consignee.Address`, `Shipper.ContactID` / `Shipper.Address`, `ShipmentUnit.Weight`, `PrintingOptions.ReturnLabels`);
- the response shape (`CreatedShipment.ParcelData[].TrackID`, `PrintData[].Data` base64 PDF) and that a parcel number or track ID is what customers can track;
- the cancel endpoint (`/shipments/cancel/{TrackID}`);
- the tracking endpoint (`/tracking/simple/v1/trackids/{TrackID}`), its response (`UnitItem[].History[].Evtdesc`, newest first) and the keywords used to recognise "delivered" (`tracking.py`);
- the public tracking page URL, and whether your contract needs extra services or a different product code.
Error messages are read from `message`, `details[].message`, `error_description` or `error`, with a generic fallback.

## Tests
From the ZenShop dir, with the plugin copied to `app/plugins/gls`: `python -m pytest -q -p tests.conftest ../plugin/tests`
