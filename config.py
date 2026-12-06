"""Plugin configuration read from the store ``extra_settings`` (SRP: parsing only, no I/O)."""

from dataclasses import dataclass
from typing import Any, Mapping

from app.core.security import decrypt_field

CLIENT_ID_KEY = "gls_api_key"        # "api_key" in the name: stored encrypted (the OAuth2 client id)
CLIENT_SECRET_KEY = "gls_api_secret"  # "secret" in the name: stored encrypted
SANDBOX_KEY = "gls_sandbox"
CONTACT_ID_KEY = "gls_contact_id"
PRODUCT_KEY = "gls_product"
SENDER_NAME_KEY = "gls_sender_name"
SENDER_ADDRESS_KEY = "gls_sender_address"
SENDER_POSTAL_CODE_KEY = "gls_sender_postal_code"
SENDER_CITY_KEY = "gls_sender_city"
SENDER_COUNTRY_KEY = "gls_sender_country"

DEFAULT_PRODUCT = "PARCEL"
PRODUCTS = ("PARCEL", "EXPRESS")


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


@dataclass(frozen=True)
class GlsConfig:
    client_id: str = ""
    client_secret: str = ""
    sandbox: bool = False
    contact_id: str = ""          # GLS contact id of the shipper (optional when the sender address is given)
    product: str = DEFAULT_PRODUCT
    sender_name: str = ""
    sender_address: str = ""
    sender_postal_code: str = ""
    sender_city: str = ""
    sender_country: str = ""

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    @property
    def has_sender_address(self) -> bool:
        return bool(
            self.sender_name and self.sender_address and self.sender_postal_code
            and self.sender_city and len(self.sender_country) == 2
        )

    @property
    def can_buy_labels(self) -> bool:
        return self.configured and bool(self.contact_id or self.has_sender_address)

    @classmethod
    def from_settings(cls, extra: Mapping[str, Any]) -> "GlsConfig":
        product = _text(extra.get(PRODUCT_KEY)).upper()
        return cls(
            client_id=(decrypt_field(extra.get(CLIENT_ID_KEY, "")) or "").strip(),
            client_secret=(decrypt_field(extra.get(CLIENT_SECRET_KEY, "")) or "").strip(),
            sandbox=extra.get(SANDBOX_KEY) in (True, "true", "True", "1", 1),
            contact_id=_text(extra.get(CONTACT_ID_KEY)),
            product=product if product in PRODUCTS else DEFAULT_PRODUCT,
            sender_name=_text(extra.get(SENDER_NAME_KEY)),
            sender_address=_text(extra.get(SENDER_ADDRESS_KEY)),
            sender_postal_code=_text(extra.get(SENDER_POSTAL_CODE_KEY)),
            sender_city=_text(extra.get(SENDER_CITY_KEY)),
            sender_country=_text(extra.get(SENDER_COUNTRY_KEY)).upper(),
        )
