import json
from datetime import datetime, timezone
from urllib import error, parse, request


class SecureCloudClient:
    def __init__(
        self,
        api_url="",
        token="",
        token_expiry="",
        username="",
        role="",
        tenant_code="",
        tenant_id="",
        business_name="",
        plan_type="",
    ):
        self.api_url = (api_url or "").rstrip("/")
        self.token = token or ""
        self.token_expiry = token_expiry or ""
        self.username = username or ""
        self.role = role or ""
        self.tenant_code = tenant_code or ""
        self.tenant_id = tenant_id or ""
        self.business_name = business_name or ""
        self.plan_type = plan_type or ""

    def is_authenticated(self):
        if not self.token:
            return False
        if not self.token_expiry:
            return True
        try:
            expiry = datetime.fromisoformat(self.token_expiry)
            # Make expiry timezone-aware if it isn't already
            if expiry.tzinfo is None:
                expiry = expiry.replace(tzinfo=timezone.utc)
            return expiry > datetime.now(timezone.utc)
        except ValueError:
            return True

    def logout(self):
        self.token = ""
        self.token_expiry = ""
        self.username = ""
        self.role = ""
        self.tenant_id = ""
        self.business_name = ""
        self.plan_type = ""

    def _url(self, path):
        if not self.api_url:
            raise RuntimeError("Cloud API URL is not configured.")
        return f"{self.api_url}{path}"

    def _parse_response(self, response):
        payload = response.read().decode("utf-8")
        if not payload:
            return {}
        try:
            return json.loads(payload)
        except json.JSONDecodeError:
            return {"raw": payload}

    def _request(self, method, path, data=None, headers=None, form_encoded=False):
        request_headers = headers.copy() if headers else {}
        body = None
        if data is not None:
            if form_encoded:
                body = parse.urlencode(data).encode("utf-8")
                request_headers["Content-Type"] = "application/x-www-form-urlencoded"
            else:
                body = json.dumps(data).encode("utf-8")
                request_headers["Content-Type"] = "application/json"
        req = request.Request(self._url(path), data=body, headers=request_headers, method=method.upper())
        try:
            with request.urlopen(req, timeout=10) as response:
                return self._parse_response(response)
        except error.HTTPError as exc:
            payload = exc.read().decode("utf-8", errors="ignore")
            try:
                data = json.loads(payload)
                message = data.get("detail") or data
            except json.JSONDecodeError:
                message = payload or str(exc)
            raise RuntimeError(f"HTTP {exc.code}: {message}") from exc
        except error.URLError as exc:
            raise RuntimeError(f"Network error: {exc.reason}") from exc

    def auth_headers(self):
        if not self.is_authenticated():
            raise RuntimeError("Cloud session is not authenticated.")
        return {"Authorization": f"Bearer {self.token}"}

    def login(self, username, password, tenant_code=""):
        payload = {"username": username, "password": password}
        request_headers = {}
        resolved_tenant_code = (tenant_code or self.tenant_code or "").strip()
        if resolved_tenant_code:
            request_headers["X-Tenant-Code"] = resolved_tenant_code
        data = self._request("POST", "/login", data=payload, headers=request_headers, form_encoded=True)
        token = data.get("access_token")
        if not token:
            raise RuntimeError("Cloud API did not return an access token.")
        self.token = token
        self.token_expiry = data.get("expires_at", "")
        self.username = data.get("username", username)
        self.role = data.get("role", "")
        self.tenant_code = data.get("tenant_code", resolved_tenant_code)
        self.tenant_id = data.get("tenant_id", "")
        self.business_name = data.get("business_name", "")
        self.plan_type = data.get("plan_type", "")
        return data

    def fetch_me(self):
        return self._request("GET", "/auth/me", headers=self.auth_headers())

    def fetch_health(self):
        return self._request("GET", "/health")

    def fetch_ready(self):
        return self._request("GET", "/ready")

    def fetch_secure_inventory(self):
        return self._request("GET", "/inventory/secure-list", headers=self.auth_headers())

    def fetch_tenant_profile(self):
        return self._request("GET", "/tenant/me", headers=self.auth_headers())

    def fetch_tenant_status(self):
        return self._request("GET", "/tenant/status", headers=self.auth_headers())

    def fetch_executive_dashboard(self):
        return self._request("GET", "/dashboard/executive", headers=self.auth_headers())

    def fetch_activity_heatmap(self):
        return self._request("GET", "/analytics/activity-heatmap", headers=self.auth_headers())

    def rotate_api_key(self):
        return self._request("POST", "/tenant/api-key/rotate", headers=self.auth_headers())

    def post_sale(self, payload):
        return self._request("POST", "/sales/secure", data=payload, headers=self.auth_headers())

    def post_purchase(self, payload):
        return self._request("POST", "/purchases/secure", data=payload, headers=self.auth_headers())

    def post_expense(self, payload):
        return self._request("POST", "/expenses/secure", data=payload, headers=self.auth_headers())
