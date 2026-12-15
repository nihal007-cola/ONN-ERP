from typing import Any
import httpx

from app.core.config import settings


class ERPNextClient:
    """Thin async REST client for the headless ERPNext/Frappe backend."""

    def __init__(self, site_name: str | None = None):
        self.base_url = settings.erpnext_internal_url.rstrip("/")
        self.headers = {
            "Host": site_name or settings.erpnext_site_name,
            "Authorization": f"token {settings.erpnext_api_key}:{settings.erpnext_api_secret}",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }

    async def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=30.0) as client:
            r = await client.request(
                method,
                f"{self.base_url}{path}",
                headers=self.headers,
                **kwargs,
            )
            r.raise_for_status()
            return r.json()

    async def ping(self) -> dict[str, Any]:
        return await self._request("GET", "/api/method/frappe.auth.get_logged_user")

    async def get_list(
        self,
        doctype: str,
        fields: list[str] | None = None,
        filters: dict[str, Any] | list[Any] | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        import json
        params: dict[str, Any] = {"limit_page_length": limit}
        if fields:
            params["fields"] = json.dumps(fields)
        if filters:
            params["filters"] = json.dumps(filters)
        res = await self._request("GET", f"/api/resource/{doctype}", params=params)
        return res.get("data", [])

    async def get_doc(self, doctype: str, name: str) -> dict[str, Any]:
        res = await self._request("GET", f"/api/resource/{doctype}/{name}")
        return res.get("data", {})

    async def create_doc(self, doctype: str, data: dict[str, Any]) -> dict[str, Any]:
        res = await self._request("POST", f"/api/resource/{doctype}", json=data)
        return res.get("data", {})

    async def update_doc(self, doctype: str, name: str, data: dict[str, Any]) -> dict[str, Any]:
        res = await self._request("PUT", f"/api/resource/{doctype}/{name}", json=data)
        return res.get("data", {})

    async def call_method(self, method: str, payload: dict[str, Any] | None = None) -> Any:
        res = await self._request("POST", f"/api/method/{method}", json=payload or {})
        return res.get("message")

    async def submit_doc(self, doctype: str, name: str) -> dict[str, Any]:
        import json as _json
        doc = await self.get_doc(doctype, name)
        doc["docstatus"] = 1
        res = await self._request("POST", "/api/method/frappe.client.submit",
                                   json={"doc": _json.dumps(doc)})
        return res.get("message", {})



erpnext_client = ERPNextClient()
