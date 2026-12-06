"""Minimal GLS Web API (ShipIT) REST client: OAuth2 client credentials, then JSON calls with a bearer token."""

import logging
from typing import Any, Dict, Optional
from urllib.parse import quote

import httpx

from app.plugins.gls.config import GlsConfig

logger = logging.getLogger(__name__)

PRODUCTION_BASE = "https://api.gls-group.net"
SANDBOX_BASE = "https://api-sandbox.gls-group.net"
TOKEN_PATH = "/oauth2/v2/token"
SHIPMENTS_PATH = "/shipit-farm/v1/backend/rs/shipments"
TRACKING_PATH = "/tracking/simple/v1/trackids"
SHIPIT_CONTENT_TYPE = "application/glsVersion1+json"
TIMEOUT_SECONDS = 20.0


class GlsAPIError(Exception):
    def __init__(self, message: str, status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code


class GlsClient:
    def __init__(self, config: GlsConfig, transport: Optional[httpx.BaseTransport] = None):
        self._config = config
        self._transport = transport
        self._token: Optional[str] = None

    @property
    def is_configured(self) -> bool:
        return self._config.configured

    @property
    def _base(self) -> str:
        return SANDBOX_BASE if self._config.sandbox else PRODUCTION_BASE

    def _http(self) -> httpx.Client:
        return httpx.Client(timeout=TIMEOUT_SECONDS, transport=self._transport)

    @staticmethod
    def _error_message(response: httpx.Response) -> str:
        message = None
        try:
            body = response.json()
            if isinstance(body, dict):
                error = body.get("error")
                details = body.get("details") or body.get("errors")
                if isinstance(details, list) and details and isinstance(details[0], dict):
                    message = details[0].get("message") or details[0].get("description")
                message = message or body.get("message") or body.get("error_description") or (error if isinstance(error, str) else None)
                if message is None and isinstance(error, dict):
                    message = error.get("message")
        except ValueError:
            pass
        return str(message or f"GLS answered {response.status_code}.")

    def _bearer(self) -> str:
        if self._token:
            return self._token
        try:
            with self._http() as http:
                response = http.post(
                    f"{self._base}{TOKEN_PATH}",
                    auth=(self._config.client_id, self._config.client_secret),
                    data={"grant_type": "client_credentials"},
                    headers={"Accept": "application/json"},
                )
        except httpx.HTTPError as exc:
            logger.warning("GLS authentication failed: %s", exc.__class__.__name__)
            raise GlsAPIError("Could not reach GLS.") from exc
        if response.status_code >= 400:
            raise GlsAPIError(self._error_message(response), response.status_code)
        try:
            token = response.json().get("access_token")
        except (ValueError, AttributeError):
            token = None
        if not token:
            raise GlsAPIError("Invalid response from GLS.", response.status_code)
        self._token = str(token)
        return self._token

    def _request(self, method: str, path: str, **kwargs: Any) -> Any:
        if not self.is_configured:
            raise GlsAPIError("GLS is not configured.")
        headers = {
            "Authorization": f"Bearer {self._bearer()}",
            "Accept": SHIPIT_CONTENT_TYPE,
            "Content-Type": SHIPIT_CONTENT_TYPE,
        }
        try:
            with self._http() as http:
                response = http.request(method, f"{self._base}{path}", headers=headers, **kwargs)
        except httpx.HTTPError as exc:
            logger.warning("GLS request failed: %s", exc.__class__.__name__)
            raise GlsAPIError("Could not reach GLS.") from exc
        if response.status_code >= 400:
            raise GlsAPIError(self._error_message(response), response.status_code)
        if not response.content:
            return {}
        try:
            return response.json()
        except ValueError as exc:
            raise GlsAPIError("Invalid response from GLS.", response.status_code) from exc

    def create_shipment(self, body: Dict[str, Any]) -> Dict[str, Any]:
        """Create the shipment and its label: the answer carries ``CreatedShipment`` (parcel data and base64 print data)."""
        found = self._request("POST", SHIPMENTS_PATH, json=body)
        created = found.get("CreatedShipment") if isinstance(found, dict) else None
        return created if isinstance(created, dict) else {}

    def cancel_shipment(self, track_id: str) -> None:
        self._request("POST", f"{SHIPMENTS_PATH}/cancel/{quote(str(track_id), safe='')}")

    def track(self, track_id: str) -> Dict[str, Any]:
        """The tracking record (events history) of one parcel."""
        found = self._request("GET", f"{TRACKING_PATH}/{quote(str(track_id), safe='')}")
        return found if isinstance(found, dict) else {}
