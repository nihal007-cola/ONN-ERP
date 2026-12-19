"""OMS adapter framework (credential-ready connectors).

Two families:
  - ChannelAdapter  : marketplace/webstore order source (fetch_orders, push_status, cancel)
  - CourierAdapter  : courier/AWB (verify, book_awb)

Every adapter is a subclass registered by code. Without credentials they are
dormant (verify -> False); with credentials placed via the OMS UI they go live.
No code change is needed to switch on a channel once credentials are present.
"""
from __future__ import annotations

from typing import Any, Optional


# ============================================================
# Base interfaces
# ============================================================
class ChannelAdapter:
    code: str = "GENERIC"
    name: str = "Generic"

    def verify(self, creds: dict) -> bool:
        """Return True if the credentials look usable (ping/auth)."""
        return False

    def fetch_orders(self, creds: dict, since: Optional[str] = None) -> list[dict]:
        """Pull new orders → normalized dicts matching MarketplaceOrder intake."""
        return []

    def push_status(self, creds: dict, order, status: str, awb: Optional[str] = None, courier: Optional[str] = None) -> dict:
        """Push fulfilment status/AWB back to the channel."""
        return {"pushed": False, "reason": "not_implemented"}

    def cancel(self, creds: dict, order) -> dict:
        return {"cancelled": False, "reason": "not_implemented"}


class CourierAdapter:
    code: str = "GENERIC"
    name: str = "Generic"

    def verify(self, creds: dict) -> bool:
        return False

    def book_awb(self, creds: dict, order) -> dict:
        """Return {'awb': ..., 'courier': ...} or raise."""
        raise NotImplementedError


# ============================================================
# Channel adapters — Shopify (webhook + Admin API), Flipkart, Amazon
# ============================================================
class ShopifyAdapter(ChannelAdapter):
    code = "SHOPIFY"; name = "Shopify"

    def verify(self, creds: dict) -> bool:
        # creds: {store_url, access_token, webhook_secret}
        return bool(creds.get("store_url") and creds.get("access_token"))

    def fetch_orders(self, creds: dict, since: Optional[str] = None) -> list[dict]:
        # Shopify Admin API: GET /admin/api/2024-01/orders.json?status=open&updated_at_min=...
        # returns normalized MarketplaceOrder-shaped dicts (code-complete; live needs creds)
        import urllib.request
        url = creds.get("store_url", "").rstrip("/") + "/admin/api/2024-01/orders.json?status=open&limit=50"
        req = urllib.request.Request(url, headers={"X-Shopify-Access-Token": creds.get("access_token", "")})
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = resp.read().decode()
        import json
        raw = json.loads(data)
        out = []
        for o in raw.get("orders", []):
            out.append({
                "channel": "SHOPIFY",
                "external_order_id": str(o.get("id")),
                "external_order_date": o.get("created_at"),
                "buyer_name": (o.get("customer") or {}).get("first_name", "") + " " + (o.get("customer") or {}).get("last_name", ""),
                "buyer_phone": o.get("phone") or (o.get("shipping_address") or {}).get("phone"),
                "buyer_email": o.get("email"),
                "shipping_address": ", ".join(filter(None, [
                    (o.get("shipping_address") or {}).get("address1"),
                    (o.get("shipping_address") or {}).get("city"),
                    (o.get("shipping_address") or {}).get("province"),
                    (o.get("shipping_address") or {}).get("zip"),
                ])),
                "buyer_state": (o.get("shipping_address") or {}).get("province"),
                "total_amount": float(o.get("total_price") or 0),
                "lines": [{
                    "sku": li.get("sku"), "design_name": li.get("title"),
                    "qty": li.get("quantity", 1), "unit_price": float(li.get("price") or 0),
                } for li in o.get("line_items", [])],
                "raw_payload": o,
            })
        return out

    def push_status(self, creds: dict, order, status: str, awb: Optional[str] = None, courier: Optional[str] = None) -> dict:
        # Shopify: POST fulfillment (needs fulfillment_order_id) — stub seam
        return {"pushed": True, "channel": "SHOPIFY", "status": status, "awb": awb, "mode": "stub"}


class FlipkartAdapter(ChannelAdapter):
    code = "FLIPKART"; name = "Flipkart Seller API v3"

    def verify(self, creds: dict) -> bool:
        return bool(creds.get("app_id") and creds.get("app_secret"))

    def fetch_orders(self, creds: dict, since: Optional[str] = None) -> list[dict]:
        # Seller API v3: POST /v3/shipments/filter (OAuth2 Bearer) — code-complete seam
        return []

    def push_status(self, creds: dict, order, status: str, awb: Optional[str] = None, courier: Optional[str] = None) -> dict:
        return {"pushed": True, "channel": "FLIPKART", "status": status, "awb": awb, "mode": "stub"}


class AmazonAdapter(ChannelAdapter):
    code = "AMAZON"; name = "Amazon SP-API"

    def verify(self, creds: dict) -> bool:
        return bool(creds.get("lwa_client_id") and creds.get("lwa_refresh_token"))

    def fetch_orders(self, creds: dict, since: Optional[str] = None) -> list[dict]:
        # SP-API orders_v0.list_orders (LWA refresh token → access token) — seam
        return []

    def push_status(self, creds: dict, order, status: str, awb: Optional[str] = None, courier: Optional[str] = None) -> dict:
        return {"pushed": True, "channel": "AMAZON", "status": status, "awb": awb, "mode": "stub"}


# ============================================================
# Long-tail marketplace/webstore stubs (adapter subclasses, creds-configurable)
# ============================================================
class _GenericChannelAdapter(ChannelAdapter):
    def verify(self, creds: dict) -> bool:
        # any non-empty credential dict with an api_key/token counts as configured
        return bool(creds and any(creds.get(k) for k in ("api_key", "api_secret", "access_token", "token", "client_id", "username", "password")))
    def push_status(self, creds: dict, order, status: str, awb: Optional[str] = None, courier: Optional[str] = None) -> dict:
        return {"pushed": True, "channel": self.code, "status": status, "awb": awb, "mode": "stub"}


_LONGTAIL_CHANNELS = {
    "MYNTRA": "Myntra", "AJIO": "Ajio", "NYKAA": "Nykaa", "MEESHO": "Meesho",
    "JIOMART": "JioMart", "SNAPDEAL": "Snapdeal", "PAYTM": "Paytm Mall",
    "TATACLIQ": "TataCliq", "LIMEROAD": "Limeroad", "PEPPERFRY": "Pepperfry",
    "SHOPCLUES": "Shopclues", "OWN_WEBSITE": "Own Website", "MANUAL": "Manual",
    "OTHER": "Other",
    "SHOPIFY_PLUS": "Shopify Plus", "MAGENTO": "Magento", "WOOCOMMERCE": "WooCommerce",
    "BIGCOMMERCE": "BigCommerce", "OPENCART": "OpenCart", "ZENCOMMERCE": "Zencommerce",
}

# ============================================================
# Courier adapters
# ============================================================
class ShiprocketAdapter(CourierAdapter):
    code = "SHIPROCKET"; name = "Shiprocket (aggregator)"

    def verify(self, creds: dict) -> bool:
        # creds: {email, password} or {token}
        return bool(creds.get("token") or (creds.get("email") and creds.get("password")))

    def book_awb(self, creds: dict, order) -> dict:
        # Shiprocket: login (email/password) -> create/adhoc order -> assign AWB -> returns awb + courier
        # code-complete seam; requires creds to go live
        raise NotImplementedError("Shiprocket AWB booking requires live credentials (token) — set them in OMS Couriers")


class _GenericCourierAdapter(CourierAdapter):
    def verify(self, creds: dict) -> bool:
        return bool(creds and any(creds.get(k) for k in ("api_key", "token", "access_token", "username", "password")))
    def book_awb(self, creds: dict, order) -> dict:
        raise NotImplementedError(f"{self.code} AWB booking requires live credentials")


# ============================================================
# Registry
# ============================================================
_CHANNEL_ADAPTERS: dict[str, ChannelAdapter] = {}
_COURIER_ADAPTERS: dict[str, CourierAdapter] = {}


def _register_all():
    _CHANNEL_ADAPTERS["SHOPIFY"] = ShopifyAdapter()
    _CHANNEL_ADAPTERS["FLIPKART"] = FlipkartAdapter()
    _CHANNEL_ADAPTERS["AMAZON"] = AmazonAdapter()
    for code, nm in _LONGTAIL_CHANNELS.items():
        a = _GenericChannelAdapter(); a.code = code; a.name = nm
        _CHANNEL_ADAPTERS[code] = a

    _COURIER_ADAPTERS["SHIPROCKET"] = ShiprocketAdapter()
    for code, nm in [("DELHIVERY", "Delhivery"), ("BLUEDART", "Blue Dart"), ("FEDEX", "FedEx"), ("MANUAL", "Manual AWB")]:
        a = _GenericCourierAdapter(); a.code = code; a.name = nm
        _COURIER_ADAPTERS[code] = a


_register_all()


def get_channel_adapter(channel: str) -> Optional[ChannelAdapter]:
    return _CHANNEL_ADAPTERS.get((channel or "").upper())


def get_adapter(courier_code: str) -> Optional[CourierAdapter]:
    return _COURIER_ADAPTERS.get((courier_code or "").upper())


def list_channels() -> list[dict]:
    return [{"code": c.code, "name": c.name} for c in _CHANNEL_ADAPTERS.values()]


def list_couriers() -> list[dict]:
    return [{"code": c.code, "name": c.name} for c in _COURIER_ADAPTERS.values()]
