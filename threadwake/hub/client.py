"""The local hub: authenticated HTTP calls, restricted to loopback, and read-only access to its database."""
from contextlib import closing
import http.client
import json
import sqlite3
from urllib.parse import urlsplit

from ..paths import profile
from .messages import translate, translate_state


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
            raise ValueError(translate(result.get("error")) or f"Hub returned HTTP {response.status}.")
        return result
    except (OSError, http.client.HTTPException) as exc:
        raise ValueError("Cannot connect to the local hub. Start the background service.") from exc
    finally:
        connection.close()


def hub_database(path, timeout=3):
    """Open the hub's database read-only: only the engine writes it."""
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=timeout)


def hub_state():
    """The hub's state view, in English where the engine wrote it, or None when it is offline."""
    try:
        state = hub_call("/v1/state")
    except (ValueError, OSError, KeyError):
        return None
    ids = [card["id"] for field in ("cards", "recentCards") for card in state.get(field) or []
           if isinstance(card, dict) and type(card.get("id")) is int]
    return translate_state(state, card_keys(ids))


def card_keys(ids):
    """Each card's key, which says who wrote it. The state view leaves keys out, so they come from the hub's database,
    read-only. Without it no key is known, and no card counts as the engine's."""
    hub_path = profile() / "hub.db"
    if not ids or not hub_path.is_file():
        return {}
    try:
        with closing(hub_database(hub_path)) as db:
            marks = ",".join("?" * len(ids))
            return dict(db.execute(f"SELECT id,key FROM cards WHERE id IN ({marks})", ids))
    except sqlite3.DatabaseError:
        return {}
