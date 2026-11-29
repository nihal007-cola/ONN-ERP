"""Locust load test for ONN Apparel ERP — multi-tenant.

15 concurrent users across 2 real tenants, 5 minutes, 0% failures, p95 < 500ms.

Run against the local stack:
    locust -f locustfile.py --headless -u 15 -r 3 -t 5m --host http://127.0.0.1:8020

Weights resolve -u 15 to ~8 ONN users and ~7 Sheriff users.
All paths verified against live /openapi.json (2026-11-29).
"""
from locust import HttpUser, task, between


class _TenantUser(HttpUser):
    abstract = True
    wait_time = between(1, 3)

    _email = ""
    _password = ""
    _slug = ""

    def on_start(self):
        r = self.client.post(
            "/api/auth/login",
            json={"email": self._email, "password": self._password, "business_slug": self._slug},
            name="POST /api/auth/login",
        )
        if r.status_code != 200:
            raise RuntimeError(f"Login failed for {self._slug}: {r.status_code} {r.text[:200]}")
        token = r.json().get("access_token", "")
        self.client.headers.update({"Authorization": f"Bearer {token}"})

    @task(6)
    def list_buyer_orders(self):
        self.client.get("/buyer-order/orders", name="GET /buyer-order/orders")

    @task(4)
    def list_rm_orders(self):
        self.client.get("/rm-order/orders", name="GET /rm-order/orders")

    @task(3)
    def list_grn_buyer_orders(self):
        self.client.get("/grn/buyer-orders", name="GET /grn/buyer-orders")

    @task(3)
    def list_bom_orders(self):
        self.client.get("/bom/orders", name="GET /bom/orders")

    @task(2)
    def list_issue_rm_orders(self):
        self.client.get("/issue-rm/orders", name="GET /issue-rm/orders")

    @task(2)
    def list_fg_inspections(self):
        self.client.get("/fg-inspection/orders", name="GET /fg-inspection/orders")

    @task(2)
    def list_fg_inventory(self):
        self.client.get("/fg-inventory/orders", name="GET /fg-inventory/orders")

    @task(1)
    def list_master_parties(self):
        self.client.get("/master/all", name="GET /master/all")

    @task(1)
    def list_rm_inventory(self):
        self.client.get("/master/inventory/", name="GET /master/inventory/")

    @task(1)
    def me(self):
        self.client.get("/api/auth/me", name="GET /api/auth/me")

    @task(1)
    def health(self):
        self.client.get("/utils/health", name="GET /utils/health")


class TenantONN(_TenantUser):
    weight = 8
    _email = "admin@onnerp.com"
    _password = "admin123"
    _slug = "onn"


class TenantSheriff(_TenantUser):
    weight = 7
    _email = "nihalnawnit@gmail.com"
    _password = "nihalandnihal"
    _slug = "sheriff-menswear"
