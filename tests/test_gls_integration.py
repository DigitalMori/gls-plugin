"""The plugin through the real application: routes exist and are guarded."""

from tests.conftest import client, customer_headers, db_session, registered_customer, setup_test_db  # noqa: F401


def test_order_routes_require_staff(client, customer_headers):
    base = "/api/v1/plugins/gls/orders/1"
    assert client.get(f"{base}/parcel").status_code in (401, 403)
    assert client.post(f"{base}/parcel", headers=customer_headers).status_code == 403
    assert client.get(f"{base}/label", headers=customer_headers).status_code == 403
    assert client.post(f"{base}/parcel/refresh", headers=customer_headers).status_code == 403
    assert client.delete(f"{base}/parcel", headers=customer_headers).status_code == 403
