"""Small standard-library client for the FOUNDRY v1 API."""
import json
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.parse import quote, urlsplit


class APIError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Keep workspace credentials on their configured origin.
        return None


class Client:
    def __init__(self, url, key, timeout=30):
        parsed = urlsplit(url)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username
                or parsed.password or parsed.query or parsed.fragment):
            raise ValueError("Use an API root without credentials, query or fragment")
        if parsed.scheme == "http" and parsed.hostname not in {"127.0.0.1", "::1", "localhost"}:
            raise ValueError("Use HTTPS for a remote API")
        self.url = url.rstrip("/")
        self.key = key
        self.timeout = timeout
        self.opener = build_opener(RejectRedirects())

    def request(self, path, method="GET", body=None, *, headers=None, raw=False):
        if not path.startswith("/v1/") or path.startswith("//"):
            raise ValueError("Use a versioned API path")
        metadata = {"Authorization": "Bearer " + self.key, **(headers or {})}
        data = None
        if body is not None:
            metadata["Content-Type"] = "application/json"
            data = json.dumps(body, allow_nan=False).encode()
        request = Request(self.url + path, data=data, headers=metadata, method=method)
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                return response.read() if raw else json.load(response)
        except HTTPError as exc:
            code = exc.code
            with exc:
                try:
                    message = json.load(exc).get("error", exc.reason)
                except (ValueError, AttributeError):
                    message = exc.reason
            raise APIError(code, message) from exc

    def start(self, specification, *, idempotency_key=None, **options):
        return self.request("/v1/runs", "POST", {**options, "specification": specification},
                            headers={"Idempotency-Key": idempotency_key} if idempotency_key else None)

    def runs(self):
        return self.request("/v1/runs")

    def inspect(self, run_id, scope=None):
        path = "/v1/runs/" + quote(run_id, safe="")
        if scope is not None:
            path += "/" + quote(scope, safe="")
        return self.request(path, raw=scope == "artifact")

    def action(self, run_id, action, payload):
        return self.request("/v1/runs/" + quote(run_id, safe="") + "/" + quote(action, safe=""),
                            "POST", payload)
