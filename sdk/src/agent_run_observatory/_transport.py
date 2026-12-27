"""One HTTP request, using only the standard library. Retrying is the sender's job."""

import http.client
import urllib.error
import urllib.request

NO_RESPONSE = 0


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    """Following a redirect could send the API key to another server."""

    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


class Transport:
    def __init__(self, url: str, api_key: str, timeout: float, version: str) -> None:
        self._base = url.rstrip("/") + "/api/v1"
        self._timeout = timeout
        self._headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": f"agent-run-observatory-sdk/{version}",
        }
        self._opener = urllib.request.build_opener(_NoRedirects)

    def post(self, path: str, body: bytes) -> tuple[int, float]:
        """Return (HTTP status, seconds the server asked us to wait). Never raises for failures."""
        request = urllib.request.Request(  # noqa: S310 (the client only accepts http and https)
            self._base + path, data=body, headers=self._headers, method="POST"
        )
        try:
            with self._opener.open(request, timeout=self._timeout) as response:
                response.read()
                if response.headers.get_content_type() != "application/json":
                    return NO_RESPONSE, 0.0  # a web page from a host that is still waking up
                return response.status, 0.0
        except urllib.error.HTTPError as error:
            with error:
                return error.code, _seconds(error.headers.get("Retry-After"))
        except (OSError, http.client.HTTPException):  # refused, reset, timed out, not HTTP
            return NO_RESPONSE, 0.0


def _seconds(header: str | None) -> float:
    return float(header) if header and header.isascii() and header.isdigit() else 0.0
