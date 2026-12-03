"""Authenticated HTTP calls to the local hub, restricted to loopback."""
import http.client
import json
from urllib.parse import urlsplit

from ..paths import profile


def hub_call(path, body=None, source=False):
    config_path = profile() / "config.json"
    if not config_path.is_file():
        raise ValueError("Start the background service first.")
    config = json.loads(config_path.read_text(encoding="utf-8-sig"))
    address = urlsplit(config["url"])
    if (address.scheme != "http" or address.hostname not in {"127.0.0.1", "localhost"}
            or address.username or address.password or address.path not in {"", "/"}
            or address.query or address.fragment):
        raise ValueError("Threadwake requires a local HTTP hub.")
    token = config.get("source", {}).get("key") if source else config.get("owner")
    if not token:
        raise ValueError("The local hub needs an initialized owner and source.")
    connection = http.client.HTTPConnection(address.hostname, address.port or 80, timeout=8)
    try:
        connection.request("GET" if body is None else "POST", path,
                           body=None if body is None else json.dumps(body).encode("utf-8"),
                           headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        response = connection.getresponse()
        result = json.loads(response.read())
        if response.status >= 400:
            raise ValueError(result.get("error") or f"Hub returned HTTP {response.status}.")
        return result
    except (OSError, http.client.HTTPException) as exc:
        raise ValueError("Cannot connect to the local hub. Start the background service.") from exc
    finally:
        connection.close()


def hub_state():
    """The hub's state view, or None when it is offline."""
    try:
        return hub_call("/v1/state")
    except (ValueError, OSError, KeyError):
        return None
