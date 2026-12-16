from __future__ import annotations

import hashlib
import json as _json
import mimetypes
import re
import time
import uuid
import warnings
import webbrowser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from ._origin import normalize_origin
from ._version import __version__
from .endpoints import Endpoints
from .social import SocialAPI
from .scopes import SCOPE_LABELS, has_scope as _has_scope, scope_bit, scope_names as _scope_names

BASE_URL = "https://nookara.cc"
CATALOGUE = _json.loads(Path(__file__).with_name("catalogue.json").read_text(encoding="utf-8"))
OPERATIONS = {r["operationId"]: r for r in CATALOGUE["routes"]}
SCOPES = CATALOGUE["scopes"]
MAX_MULTIPART_BYTES = 64 * 1024 * 1024


# a personal sticker message: its picture link on Nookara (Ember's stickerLink.js uses the same pattern)
_STICKER_LINK = re.compile(r'^https://(?:(?:cdn\.)?nookara\.cc|velora\.ikelene\.net)/uploads/stickers/(s[0-9a-f]{10})\.(png|gif)(?:#(\w{1,32}))?$')


def _upload_fields(name, source):
    """multipart fields for an emoji/sticker upload: name, and from (where a copied picture came from)"""
    out = {}
    if name:
        out['name'] = name
    if source:
        out['from'] = source
    return out or None

class APIError(Exception):
    """HTTP or protocol error. Inspect status, error, payload and retry_after."""

    def __init__(self, status, payload, headers=None):
        self.status = status
        self.payload = payload
        self.error = payload.get("error", payload.get("message", "api_error")) if isinstance(payload, dict) else "http_error"
        self.required_scope = payload.get("required_scope") if isinstance(payload, dict) else None
        self.disabled_by_admin = bool(payload.get("disabled_by_admin")) if isinstance(payload, dict) else False
        self.moved_to = payload.get("moved_to") if isinstance(payload, dict) else None
        self.reason = payload.get("reason") if isinstance(payload, dict) else None
        value = (headers or {}).get("Retry-After")
        if isinstance(payload, dict):
            value = payload.get("retry_after", value)
        try:
            self.retry_after = max(0.0, float(value)) if value is not None else None
        except (ValueError, TypeError):
            self.retry_after = None
        safe = str(self.error)
        label = safe if re.fullmatch(r"[a-zA-Z0-9_ :.-]{1,100}", safe) else "api_error"
        super().__init__(f"Nookara API {status}: {label}")


class ScopeError(APIError):
    """A token lacks a scope for this call (``insufficient_scope``) or an admin switched the service off
    for the account (``scope_disabled``). Scopes are optional on the consent screen, so a person may have
    declined it: show a "log in again to use this" message instead of failing hard.

    ``scope`` is the identifier (for example ``"MEDIA_UPLOAD"``) when the server named the scope bit,
    ``label`` its consent-screen name, ``disabled_by_admin`` is true for ``scope_disabled``.
    Instances answer a plain ``insufficient_scope`` without a bit.
    """

    def __init__(self, status, payload, headers=None):
        super().__init__(status, payload, headers)
        bit = self.required_scope
        self.scope = next((n for n, b in SCOPES.items() if b == bit), None) if isinstance(bit, int) else None
        self.label = SCOPE_LABELS.get(self.scope) if self.scope else None


class TransportError(Exception):
    """Network failure. A failed write may already have reached the server."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _safe_part(value):
    value = str(value)
    if not value or value in (".", ".."):
        raise ValueError("Path parameters cannot be empty or dot segments")
    return quote(value, safe="")


def _multipart(data, files):
    boundary = "velora-" + uuid.uuid4().hex
    chunks = []
    total = 0
    def quoted(value):
        value = str(value)
        if any(c in value for c in '\r\n"\\'):
            raise ValueError("Invalid multipart field or filename")
        return value
    for name, value in (data or {}).items():
        if value is None:
            continue
        if isinstance(value, (dict, list, bool)):
            value = _json.dumps(value, ensure_ascii=False)
        chunks.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="{quoted(name)}"\r\n\r\n'.encode(), str(value).encode("utf-8"), b"\r\n"])
    for name, value in files.items():
        if isinstance(value, (str, Path)):
            p = Path(value)
            if p.stat().st_size > MAX_MULTIPART_BYTES:
                raise ValueError("Upload too large for buffered multipart; use chunked video upload")
            filename, content = p.name, p.read_bytes()
            mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
        else:
            filename, content, mime = value
            if hasattr(content, "read"):
                content = content.read(MAX_MULTIPART_BYTES + 1)
            content = bytes(content)
        total += len(content)
        if total > MAX_MULTIPART_BYTES:
            raise ValueError("Uploads exceed the SDK's 64 MiB buffered limit; use chunks")
        if "\r" in mime or "\n" in mime:
            raise ValueError("Invalid MIME type")
        chunks.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="{quoted(name)}"; filename="{quoted(filename)}"\r\nContent-Type: {mime}\r\n\r\n'.encode("utf-8"), content, b"\r\n"])
    chunks.append(f"--{boundary}--\r\n".encode())
    return b"".join(chunks), "multipart/form-data; boundary=" + boundary


_HOSTING_RETIRED = ("Nookara-hosted Ember servers are retired: servers live on homeservers now (nookara.cc's for Nookara "
                    "accounts), and hosted ones were moved there with their addresses kept. See Homeserver.")


class Client(SocialAPI, Endpoints):
    """Synchronous REST client. No automatic retries of reads or writes.

    The ``social_*`` methods are the Ember social API Nookara serves for Nookara accounts at ``/api/v2`` (friends
    across homeservers, end-to-end encrypted DMs, profiles, keys): the same names work on a ``Homeserver``."""

    def __init__(self, token=None, *, base_url=BASE_URL, auth_scheme="Bearer", timeout=30, allow_insecure=False, origin=None):
        parsed = urlsplit(base_url)
        if parsed.scheme not in ("https", "http") or not parsed.netloc or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("base_url must be an HTTP(S) origin without credentials or query")
        if parsed.scheme != "https" and not allow_insecure:
            raise ValueError("HTTPS required; allow_insecure is for local tests only")
        if auth_scheme not in ("Bearer", "Bot"):
            raise ValueError("auth_scheme must be Bearer or Bot")
        if token and any(c in token for c in "\r\n"):
            raise ValueError("Invalid token")
        self.token, self.base_url = token, base_url.rstrip("/")
        self.origin = origin
        self.auth_scheme, self.timeout = auth_scheme, timeout
        self._opener = build_opener(_NoRedirect())

    def __repr__(self):
        return f"Client(base_url={self.base_url!r}, authenticated={bool(self.token)})"

    def request(self, method, path, *, query=None, json=None, data=None, files=None, auth=True, raw=False):
        """Call a relative route. JSON/text is decoded; raw=True returns bytes."""
        if not path.startswith("/") or path.startswith("//") or "\\" in path or "#" in path:
            raise ValueError("Use an origin-relative API path")
        if json is not None and (data is not None or files is not None):
            raise ValueError("Use json OR multipart/form fields")
        params = {}
        for key, value in (query or {}).items():
            if value is not None:
                params[key] = str(value).lower() if isinstance(value, bool) else value
        url = self.base_url + path
        if params:
            url += ("&" if "?" in path else "?") + urlencode(params, doseq=True)
        headers = {"Accept": "application/json", "User-Agent": "nookara-python/" + __version__}
        if auth and self.token:
            headers["Authorization"] = self.auth_scheme + " " + self.token
        if self.origin:
            headers["Origin"] = self.origin
        body = None
        if json is not None:
            body = _json.dumps(json, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif files is not None:
            body, headers["Content-Type"] = _multipart(data, files)
        elif data is not None:
            body = urlencode(data).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        req = Request(url, data=body, headers=headers, method=method.upper())
        try:
            with self._opener.open(req, timeout=self.timeout) as response:
                content = response.read()
                content_type = response.headers.get("Content-Type", "")
        except HTTPError as exc:
            content = exc.read()
            exc.close()
            try:
                payload = _json.loads(content)
            except (ValueError, UnicodeDecodeError):
                payload = {"error": "http_error"}
            if exc.code == 403 and isinstance(payload, dict) and payload.get("error") in ("insufficient_scope", "scope_disabled"):
                raise ScopeError(exc.code, payload, exc.headers) from None
            raise APIError(exc.code, payload, exc.headers) from None
        except (URLError, TimeoutError, OSError):
            raise TransportError("Nookara request failed; check connectivity before retrying writes") from None
        if raw:
            return content
        if not content:
            return None
        if "json" in content_type:
            return _json.loads(content)
        if content_type.startswith("text/"):
            return content.decode("utf-8")
        return content

    def call(self, operation_id, *, query=None, json=None, data=None, files=None, raw=False, **path_params):
        route = OPERATIONS[operation_id]
        names = {p["name"] for p in route["params"]}
        if set(path_params) - names:
            raise TypeError("Unknown path parameters: " + ", ".join(sorted(set(path_params) - names)))
        path = route["path"]
        for param in route["params"]:
            name = param["name"]
            value = path_params.get(name)
            if value is None:
                if not param["optional"]:
                    raise TypeError("Missing path parameter: " + name)
                path = path.replace("/:" + name + "?", "")
            else:
                path = path.replace(":" + name + ("?" if param["optional"] else ""), _safe_part(value))
        auth = route["auth"]
        if self.token and auth in ("bearer", "bot") and self.auth_scheme != ("Bot" if auth == "bot" else "Bearer"):
            raise ValueError("This route requires " + auth + " authentication")
        return self.request(route["method"], path, query=query, json=json, data=data, files=files, raw=raw, auth=auth in ("bearer", "bot"))

    def product(self, product_id):
        """A product's public details: name, price, plans, who gets the money, the managing app."""
        return self.request("GET", f"/products/{quote(str(product_id), safe='')}")["product"]

    def products_of(self, username):
        """What someone sells."""
        return self.request("GET", "/products", query={"seller": username})["products"]

    def add_to_cart(self, product_id, *, plan=None, quantity=None):
        """Put a product in the cart (no credits scope needed). plan: "period" or "yearly". Returns ``checkout_url``: open it for the person."""
        body = {"product_id": product_id}
        if plan is not None:
            body["plan"] = plan
        if quantity is not None:
            body["quantity"] = quantity
        return self.request("POST", "/cart/items", json=body)

    def add_payment_to_cart(self, to, amount, *, note=None):
        """Put a payment to a person in the cart. They still confirm it on the checkout page."""
        body = {"to": to, "amount": amount}
        if note:
            body["note"] = note
        return self.request("POST", "/cart/items", json=body)

    def add_game_to_cart(self, game_id):
        """Put a Hyperfocus game in the cart."""
        return self.request("POST", "/cart/items", json={"game_id": game_id})

    def quote_directly(self, items):
        """What pay_directly would cost: ``{total, lines}``. items: ``[{"product_id": ...}, {"to": ..., "amount": ...}, {"game_id": ...}]``."""
        return self.request("POST", "/checkout/direct/quote", json={"items": items})

    def pay_directly(self, items, expected_total, *, idempotency_key=None):
        """Pay without the checkout page (needs Transfer Credits). The person is notified. Anything that bills later needs checkout
        (``checkout_required``). Keep the key and send it again on a retry: the same key never charges twice."""
        key = idempotency_key or uuid.uuid4().hex
        return self.request("POST", "/checkout/direct", json={"items": items, "expected_total": expected_total, "idempotency_key": key})

    def product_access(self, product_id):
        """Does this person have it? ``{owned, count, membership}``. The app managing the product can always ask; others need View Credits."""
        return self.request("GET", f"/products/{quote(str(product_id), safe='')}/access")

    def servers(self):
        """Legacy: Nookara-hosted servers that have not moved. Use ``Instance.servers()`` for Ember."""
        warnings.warn("Nookara-hosted chat is legacy and read-only; use Instance for Ember servers", DeprecationWarning, stacklevel=2)
        return self.get_chat_servers()["servers"]

    def server(self, sid):
        """Legacy: one Nookara-hosted server (read-only)."""
        warnings.warn("Nookara-hosted chat is legacy and read-only; use Instance for Ember servers", DeprecationWarning, stacklevel=2)
        return self.get_chat_servers_by_sid(sid=sid)

    def messages(self, cid, *, before=None, after=None, limit=50):
        """Legacy: history of a Nookara-hosted channel (read-only)."""
        warnings.warn("Nookara-hosted chat is legacy and read-only; use Instance for Ember servers", DeprecationWarning, stacklevel=2)
        return self.get_chat_channels_by_cid_messages(cid=cid, query={"before": before, "after": after, "limit": limit})

    def send_message(self, cid, message, *, reply_to=None, attachments=None):
        """Legacy: writes answer ``server_read_only``. Use ``Instance.send_message`` for Ember."""
        warnings.warn("Nookara-hosted chat is legacy and read-only; use Instance for Ember servers", DeprecationWarning, stacklevel=2)
        return self.post_chat_channels_by_cid_messages(cid=cid, json={"message": message, "reply_to": reply_to, "attachments": attachments or []})

    def send_dm(self, username, message, *, reply_to=None):
        """Send a DM to a BOT as plain text, from any client, with no encrypted-DM setup (POST /im/send {to, message}).

        DMs with bots are never encrypted (bots cannot hold keys). People are different: their DMs are end-to-end
        encrypted, so plain text to a person is refused with a RuntimeError: use ``nookara.EncryptedDMs`` for them.
        A bot DM refused by the server (blocked, ``cannot_dm_bot``...) raises ``APIError``; a person's ``dm_privacy`` also applies.
        """
        body = {"to": username, "message": str(message)}
        if reply_to is not None:
            body["reply_to"] = reply_to
        try:
            return self.post_im_send(json=body)
        except APIError as error:
            if error.error == "e2ee_required":
                raise RuntimeError("Direct messages to people are end-to-end encrypted, so plain text is refused (only bots take plain text). Use nookara.EncryptedDMs: it makes this client's keys and asks the person to approve it.") from None
            raise

    def bot_account(self, bot_id):
        """GET /chat/bots/by-id/:id: ``{"id", "username", "pfp", "dm"}`` for a bot account (``dm`` is false only for HYPERFOCUS).
        Handy to turn a gallery id into the username you pass to ``send_dm``; 404 ``bot_not_found`` otherwise."""
        return self.get_chat_bots_by_id_by_id(id=bot_id)

    def lookup(self, username):
        """One public profile (GET /account/lookup/:username). Friends-only profiles are limited for non-friends.

        ``display_name`` is the name to show (None = they have none: show ``username``); see ``shown_name``.
        """
        return self.get_account_lookup_by_username(username=username)

    def set_display_name(self, name):
        """Set your display name, shown instead of your username in Ember and on your profile (needs Modify Account Settings).

        1-32 characters, trimmed; ``None`` or ``""`` clears it (your username shows again). The username stays your
        handle: mentions and links still use it. Refusals (APIError.code): ``display_name_too_long``,
        ``display_name_bad_characters`` (invisible / control characters), ``display_name_at`` (starts with @),
        ``display_name_reserved`` (reads as Nookara, the system or staff), ``display_name_impersonation`` (a staff
        member's name). Returns ``{"success": True, "display_name": <saved value>}``.
        """
        return self.patch_account_update(json={"display_name": name or None})

    def clear_display_name(self):
        """Remove your display name (your username shows again)."""
        return self.set_display_name(None)

    def display_name(self):
        """Your own display name, or None (GET /account/me ``account.display_name``)."""
        return ((self.get_account_me() or {}).get("account") or {}).get("display_name") or None

    def lookup_many(self, usernames):
        """Public profiles of many people at once: {lower-case username: profile}.

        Same shape and privacy rules as ``lookup``; unknown or blocked names are left out. Sends one
        GET /account/lookup?u=... per 100 names (the server's limit).
        """
        names = list(dict.fromkeys(str(n).strip() for n in usernames if str(n).strip()))
        out = {}
        for i in range(0, len(names), 100):
            res = self.get_account_lookup(query={"u": ",".join(names[i:i + 100])})
            for user in (res or {}).get("users", []):
                out[str(user.get("username", "")).lower()] = user
        return out

    def members(self, sid, *, limit=None, offset=None):
        """Legacy: one page of a Nookara-hosted server's member list (``total`` / ``next_offset`` when paged)."""
        warnings.warn("Nookara-hosted chat is legacy and read-only; use Instance for Ember servers", DeprecationWarning, stacklevel=2)
        return self.get_chat_servers_by_sid_members(sid=sid, query={"limit": limit, "offset": offset})

    def can_reply_to_status(self, username):
        """{"can": True, "text": ...} or {"can": False, "reason": ...} (own, bot, no_status, friends_only, not_found)."""
        return self.get_im_status_reply_by_username(username=username)

    def reply_to_status(self, username, message):
        """DM `username` as a reply to their current custom status (the server rejects it with status_changed if it changed)."""
        info = self.can_reply_to_status(username)
        if not info.get("can"):
            raise ValueError("cannot reply to this status: %s" % info.get("reason"))
        return self.post_im_send(json={"to": username, "message": message, "status_reply": {"text": info["text"]}})

    def set_activity(self, name, *, key="python-client", ttl=600, **fields):
        """Over HTTP nobody hears presses, so ``ui=[...]`` may only hold buttons with a ``url`` or ``copy``.
        Use ``RealtimeClient.set_activity(..., on_press=...)`` for controls your app answers."""
        return self.post_chat_presence_activity(json={**fields, "name": name, "key": key, "ttl": ttl})

    def clear_activity(self, key="python-client"):
        return self.delete_chat_presence_activity_by_key(key=key)

    def storage_get(self, storage_id, key):
        return self.get_storage_by_storageid_by_key(storageId=storage_id, key=key)["value"]

    def storage_set(self, storage_id, key, value):
        if not isinstance(value, str):
            raise TypeError("Storage values are strings; use json.dumps for objects")
        return self.put_storage_by_storageid_by_key(storageId=storage_id, key=key, json={"value": value})

    def notifications(self, *, unread=False, category=None, cursor=None, limit=None):
        """{"notifications": [...], "next_cursor": id or None, "unread": n}, newest first (up to 50 per page).

        title/body are plain text with **bold** as the only markup; never render them as HTML.
        """
        return self.get_account_notifications(query={"unread": 1 if unread else None, "category": category,
                                                     "cursor": cursor, "limit": limit})

    def unread_notifications(self):
        """The number for the bell."""
        return self.get_account_notifications_unread_count()["unread"]

    def mark_notifications_read(self, ids=None, *, all=False):
        """Mark these ids (or every notification with all=True) read. Returns {"success", "unread"}."""
        if all:
            return self.post_account_notifications_read(json={"all": True})
        return self.post_account_notifications_read(json={"ids": list(ids or [])})

    def mark_notifications_unread(self, ids):
        return self.post_account_notifications_unread(json={"ids": list(ids)})

    def delete_notification(self, notification_id):
        return self.delete_account_notifications_by_id(id=notification_id)

    def notification_settings(self):
        """[{key, label, description, icon, locked, staff, email, list}, ...]; locked ones are always on."""
        return self.get_account_notification_settings()["categories"]

    def set_notification_settings(self, prefs):
        """prefs = {"friends": {"list": True, "email": False}, ...}; locked and unknown categories are ignored."""
        return self.patch_account_notification_settings(json={"prefs": prefs})

    def send_notification(self, title, body=None, *, link=None):
        """App tokens with Send Notifications: notify the person whose token this is, under "From apps".

        Shown as "**<your app>**: <title>". title 1-100 characters, body up to 500, link only to one of your App's
        https addresses. 10 an hour and 50 a day per person (429 rate_limited, with retry_after). Returns
        {"success": True, "delivered": bool}; delivered is False when they turned "From apps" off.
        """
        return self.post_account_notifications_send(json={k: v for k, v in {"title": title, "body": body, "link": link}.items() if v is not None})

    def blocked_people(self):
        """The people you blocked: {"blocks": [{id, username, pfp_url, color, created_at}]}. An App token needs View Blocked People."""
        return self.get_account_blocks()

    def block(self, username):
        """Block someone (removes any friendship or pending request). An App token needs Block and Unblock."""
        return self.post_account_blocks(json={"username": username})

    def unblock(self, username):
        """Unblock someone you blocked. An App token needs Block and Unblock."""
        return self.delete_account_blocks_by_username(username=username)

    def upload_dm_file(self, path, *, destination="temp"):
        """Upload a file for a DM. destination="temp": Nookara's temporary storage (free; expires after a while
        nobody opens it, every load resets the clock). destination="account": your Nookara account storage (counts
        toward your storage quota, stays until you delete it; needs the Media Upload scope). Returns the attachment
        {url, type, name, size, width, height, ...}; temp uploads also carry expires and ttl_days."""
        if destination not in ("temp", "account"):
            raise ValueError('destination must be "temp" or "account"')
        op = self.post_chat_media_temp if destination == "temp" else self.post_chat_media_account
        return op(files={"file": path})["attachment"]

    def upload_destinations(self):
        """Where DM files can go: {choice, account: {...remaining}, temp: {max_mb, days}} (choice = your Ember setting)."""
        return self.get_chat_media_destinations()

    def game_downloads(self):
        return self.get_chat_game_downloads()

    def game_instances(self, sid):
        return self.get_chat_game_servers_by_sid_instances(sid=sid)

    def game_unlink(self, sid, iid):
        return self.delete_chat_game_servers_by_sid_instances_by_iid(sid=sid, iid=iid)

    def game_unclaimed(self, sid, *, q=None, tag=None, page=None):
        return self.get_chat_game_unclaimed(query={"sid": sid, "q": q, "tag": tag, "page": page})

    def game_claim(self, sid, cid=None, *, hint=None):
        body = {"sid": sid, **({"cid": cid} if cid else {}), **({"hint": hint} if hint else {})}
        return self.post_chat_game_claims(json=body)

    def game_claim_state(self, code):
        return self.get_chat_game_claims_by_code(code=code)

    def game_status(self, cid):
        return self.get_chat_game_channels_by_cid_status(cid=cid)

    def game_console(self, cid, *, before=None):
        return self.get_chat_game_channels_by_cid_console(cid=cid, query={"before": before})

    def game_exec(self, cid, command):
        return self.post_chat_game_channels_by_cid_console(cid=cid, json={"command": command})

    def game_audit(self, sid, *, before=None):
        return self.get_chat_game_servers_by_sid_audit(sid=sid, query={"before": before})

    def ember_session(self):
        """``GET /bonfire/session`` for any token: ``{granted, effective, disabled, not_granted, ...}``.
        ``granted`` is the mask the person approved, ``effective`` also drops what an admin switched off."""
        return self.get_bonfire_session()

    def granted_scopes(self):
        """The scope mask this token can use right now (approved and not switched off by an admin)."""
        return int(self.ember_session()["effective"])

    def scope_names(self):
        """Identifiers of the usable scopes, for example ``["PROFILE_READ", "CHAT"]``."""
        return _scope_names(self.granted_scopes())

    def has_scope(self, scope):
        """True when the token can use ``"CHAT"`` / ``"Chat Messaging"`` / ``2048``. One request per call; cache the result."""
        return _has_scope(self.granted_scopes(), scope)

    def require_scope(self, scope):
        """Raise ``ScopeError`` unless the token holds the scope (so you can show "log in again to use this")."""
        bit = scope_bit(scope)
        if not _has_scope(self.granted_scopes(), bit):
            raise ScopeError(403, {"error": "insufficient_scope", "required_scope": bit})
        return bit

    def ember_scopes(self):
        """What the official Ember apps ask for (public): ``[{id, bit, required: False, name, reason, ...}]``."""
        return self.get_bonfire_scopes_json()["scopes"]

    def instance_token(self, url):
        """Short-lived token for one instance (needs Chat). Hand it to that instance only."""
        return self.post_bonfire_instance_token(json={"instance": url})

    def signing_key(self):
        """The account's Ed25519 signing key (needs the Sign Messages scope). Keep it in memory."""
        return self.get_bonfire_signing_key()

    def ember_instances(self):
        return self.get_bonfire_instances()["instances"]

    def set_ember_instances(self, urls):
        """Replace the saved instance list with these URLs, in this order."""
        return self.put_bonfire_instances(json={"instances": [{"url": normalize_origin(u)} for u in urls]})["instances"]

    def sync_ember_instances(self, local_urls=()):
        """Union of the saved list (server order first) and local_urls; saves and returns it."""
        merged = []
        for url in [i["url"] for i in self.ember_instances()] + [normalize_origin(u) for u in local_urls]:
            if url not in merged:
                merged.append(url)
        return self.set_ember_instances(merged)

    def ember_default_instance(self):
        """The official server every account gets once (``GET /bonfire/instances`` -> ``default_instance``), or None."""
        return self.get_bonfire_instances()["default_instance"]

    def ember_default_joined(self, url=None):
        """Tell Nookara this client joined (or skipped) the official server, so other devices do not auto-join again."""
        return self.post_bonfire_instances_default_joined(json={"url": normalize_origin(url)} if url else {})["instances"]

    def ember_instance_prefs(self, url, *, muted=None, push=None):
        """Per-server push consent: ``muted=True`` mutes it, ``push=False`` stops offline-mention pushes."""
        body = {"url": normalize_origin(url), "muted": muted, "push": push}
        return self.patch_bonfire_instances_prefs(json={k: v for k, v in body.items() if v is not None})

    def ember_profiles(self, ids):
        """Current names and pictures of Nookara accounts (public, up to 100 ids): ``[{id, username, display_name, pfp}]``."""
        return self.get_bonfire_profiles(query={"ids": ",".join(str(i) for i in ids)})["profiles"]

    def ember_key(self, kid):
        """Public signing key by id (public): ``{kid, user_id, public_key, created_at, revoked_at}``."""
        return self.get_bonfire_keys_kid_by_kid(kid=kid)

    def ember_user_keys(self, user_id):
        """Every signing key of an account, revoked ones included (public)."""
        return self.get_bonfire_keys_user_by_userid(userId=user_id)["keys"]

    def inbox_mentions(self, *, before=None, limit=None):
        """Ember's Inbox, Mentions (needs Chat): messages from the last 30 days in your servers that mention you
        (``@name``, a reply to you, ``@everyone`` / ``@here``, one of your roles), newest first.
        Returns ``{messages, has_more}``; each message has ``channel_name``, ``server_name``, ``server_icon`` and
        ``unread``. ``before`` is a message id for the next page; ``limit`` is 1 to 50 (default 30)."""
        return self.get_chat_inbox_mentions(query={"before": before, "limit": limit})

    def saved_messages(self, *, before=None, limit=None):
        """Your saved messages, newest first (needs Chat): ``{saved: [{id, kind, saved_at, message?, with?,
        missing?, hidden?}], has_more}``. ``kind`` is ``channel``, ``dm`` or ``group``. ``missing`` means the
        original is gone or you lost access; ``hidden`` is a saved DM this token may not read (no Read Instant
        Messages). ``before`` is a saved id; ``limit`` is 1 to 100 (default 50)."""
        return self.get_chat_saved(query={"before": before, "limit": limit})

    def save_message(self, kind, message_id=None, *, snapshot=None):
        """Save a message and return its saved id. ``kind="channel"``: ``message_id`` is a channel message id.
        ``kind="dm"``: ``message_id`` is the DM id (needs Read Instant Messages). ``kind="group"``: pass
        ``snapshot={room, room_name, user, message, created_at, id}`` instead. At most 500 saved
        (``APIError`` with ``too_many_saved``)."""
        if kind not in ("channel", "dm", "group"):
            raise ValueError("kind must be channel, dm or group")
        if kind == "group":
            if not snapshot:
                raise ValueError("a group message needs a snapshot")
            body = {"kind": kind, "snapshot": snapshot}
        else:
            if message_id is None:
                raise ValueError("message_id is required")
            body = {"kind": kind, "id": str(message_id)}
        return self.post_chat_saved(json=body)["id"]

    def unsave_message(self, saved_id):
        """Remove a saved message by its saved id (what ``save_message`` returned)."""
        return self.delete_chat_saved_by_id(id=saved_id)

    def saved_ids(self, kind, ids):
        """Which of these messages are saved? ``{message id: saved id}``; unsaved ones are left out (200 ids at most)."""
        return self.post_chat_saved_check(json={"kind": kind, "ids": [str(i) for i in ids]})["saved"]

    def translate(self, text, to="en", *, source=None):
        """Translate text on Nookara (needs Chat; 3000 characters, 40 a minute). ``to`` is a language tag such as
        ``"en"`` or ``"pt-BR"``; ``source`` is optional (detected). Returns ``{text, from, to}``."""
        return self.post_chat_translate(json={"text": text, "to": to, "from": source} if source else {"text": text, "to": to})

    def cancel_friend_request(self, username):
        """Take back a friend request you sent that hasn't been answered (needs View Friends and Manage Friends).
        Returns True, or False when there was no pending request to that person."""
        name = str(username).strip().lower()
        for req in self.get_friends_requests().get("outgoing", []):
            if str(req.get("to_username", "")).lower() == name:
                self.delete_friends_request_by_id(id=req["id"])
                return True
        return False

    def ember_beta(self):
        """Do you have Ember Beta? (needs Chat). Returns ``{beta, membership, product}``: ``beta`` is True only with a
        live active or trialing membership of the Ember Beta product (selling it doesn't count), ``membership`` is
        ``{status, period, current_period_end, cancel_at_period_end, test}`` or None, ``product`` is the public
        product view or None. The server caches the answer for 30 seconds."""
        return self.get_chat_beta()

    def refresh_ember_beta(self):
        """Same answer as ``ember_beta()`` but skips the 30 second cache (use it right after a purchase or a cancel)."""
        return self.post_chat_beta_refresh()

    def channel_viewers(self, cid):
        """Who can see a channel (needs Chat), for a member list. You must be able to see the channel yourself
        (otherwise 404). Returns ``{"all": True}`` when nothing limits who sees it, or ``{"all": False, "ids": [...]}``
        with the user ids (strings) of the server members who can (role overwrites, private channels, game console
        channels; owners, admins and Manage channels always see)."""
        return self.get_chat_channels_by_cid_viewers(cid=cid)

    def personal_emojis(self):
        """Your personal emojis (needs Chat): custom emojis that belong to your Nookara account and work on every Ember
        server, in DMs and in group chats. Returns ``{"emojis": [{eid, name, animated, url, created_at}], "max", "pro_max"}``
        (``max`` is your limit: 25, or 100 with Pro). In a message use ``<:name:eid>``, or ``<a:name:eid>`` when animated."""
        return self.get_chat_personal_emojis()

    def add_personal_emoji(self, file, name=None, source=None):
        """Add a personal emoji from a PNG, JPG, GIF or WebP file (a path or ``(name, bytes, mime)``, at most 2 MB).
        ``name`` is letters, digits and ``_`` up to 32 (the file name is used when you leave it out). ``source``: the
        address of the picture when you copied someone else's (the Ember server it is from gets asked about its clone
        lock). Returns the new emoji ``{eid, name, animated, url, created_at}``. Raises ``APIError`` with
        ``too_many_emojis`` at your limit, ``file_too_large`` (413), ``invalid_emoji``, ``upload_suspended`` (403),
        ``clone_locked`` (403: someone's locked personal emoji/sticker) or ``cloning_disabled`` (403)."""
        return self.post_chat_personal_emojis(data=_upload_fields(name, source), files={'file': file})['emoji']

    def rename_personal_emoji(self, eid, name):
        """Rename one of your personal emojis (``not_found`` if it is not yours)."""
        return self.patch_chat_personal_emojis_by_eid(eid=eid, json={'name': name})

    def delete_personal_emoji(self, eid):
        """Delete one of your personal emojis (``not_found`` if it is not yours)."""
        return self.delete_chat_personal_emojis_by_eid(eid=eid)

    def personal_stickers(self):
        """Your personal stickers (needs Chat): stickers that belong to your Nookara account and can be sent anywhere
        (Ember servers, DMs, group chats). Returns ``{"stickers": [{sid, name, animated, url, send, created_at}], "max",
        "pro_max"}`` (``max`` is your limit: 10, or 50 with Pro). To send one, send its ``send`` text as the whole message
        (see ``personal_sticker_text``)."""
        return self.get_chat_personal_stickers()

    def add_personal_sticker(self, file, name=None, source=None):
        """Add a personal sticker from a PNG, JPG, GIF or WebP file (a path or ``(name, bytes, mime)``, at most 4 MB).
        Nookara shrinks it to fit 320 px (GIFs and animated WebP stay animated, as GIF; 1 MB after shrinking).
        ``name`` is letters, digits and ``_`` up to 32 (the file name is used when you leave it out). Returns the new
        sticker ``{sid, name, animated, url, send, created_at}``. Raises ``APIError`` with ``too_many_stickers`` at your
        limit, ``file_too_large`` (413), ``invalid_sticker``, ``images_only``, ``upload_suspended`` (403),
        ``clone_locked`` or ``cloning_disabled`` (403, see ``add_personal_emoji``; ``source`` works the same)."""
        return self.post_chat_personal_stickers(data=_upload_fields(name, source), files={'file': file})['sticker']

    # games played outside Hyperfocus (0.11.0)
    def played_games(self):
        """Your games played outside Hyperfocus, as Ember saved them from your activity (needs Chat): ``{"games": [{id,
        name, icon, seconds, first_played, last_played, hidden}], "saving": bool}``."""
        return self.get_chat_games()

    def hide_played_game(self, id, hidden=True):
        """Hide one of those games from everyone else, or show it again with ``hidden=False``."""
        return self.patch_chat_games_by_id(id=id, json={'hidden': bool(hidden)})

    def forget_played_game(self, id):
        """Delete one of those games and its time. It comes back, from zero, when you play it again."""
        return self.delete_chat_games_by_id(id=id)

    def forget_played_games(self):
        """Delete every one of those games. ``save_played_games(False)`` also stops saving new ones."""
        return self.delete_chat_games()

    def save_played_games(self, on=True):
        """Turn saving of games played outside Hyperfocus on or off (the chat setting ``save_games``). Returns your settings."""
        return self.patch_chat_settings(json={'save_games': bool(on)})

    # What's new + evolving badges (0.14.0)
    def whats_new(self):
        """What Ember's "What's new" popup would show you: ``{"entries": [{id, date, title, markdown}], "evolutions": [{slug,
        family, max_level, from: {level, name, description, icon_url}, to: {...}}]}``. Entries are newest first, and only the
        ones this account hasn't seen yet, on any device. ``evolutions`` are your evolving badges (account age, Pro streak,
        credits) that went up a level since you last looked."""
        return self.get_account_whats_new()

    def mark_whats_new_seen(self, ids=None):
        """Close the popup: the entries with these ids (default: everything ``whats_new()`` gives now) are seen on every
        device, and your badges are seen at their level."""
        if ids is None:
            ids = [e.get('id') for e in (self.whats_new() or {}).get('entries') or []]
        return self.post_account_whats_new_seen(json={'ids': list(ids)})

    def badges_of(self, username):
        """Someone's badges: ``[{id, name, description, icon_url, granted_at, slug}]``. An evolving badge (``slug``
        ``account_age``, ``pro`` or ``credits``) also has ``family``, ``level``, ``max_level`` and ``progress``: ``{current,
        next, unit, next_name}`` toward the next level (``None`` at the top; ``current`` of credits is only there for you)."""
        return (self.get_badges_user_by_username(username=username) or {}).get('badges') or []

    def badge_levels(self):
        """Every badge there is. Evolving ones list each level: ``levels: [{level, name, description, icon_url, at}]``
        (``at`` = months for account age and Pro streak, credits for credits, ``None`` for the Mogul rule)."""
        return (self.get_badges_all() or {}).get('badges') or []

    # name looks + video backgrounds (0.15.0)
    def cosmetics_catalog(self):
        """What can be picked: ``{"fonts": [{id, name, file, scale, weight}], "effects": [...], "gradient": {max_stops, pro},
        "video_bg": {pro, max_seconds, max_upload_bytes, max_height}}``. ``scale`` is the size against a normal name, so rows
        stay the same height. No sign-in needed."""
        return self.get_account_cosmetics_catalog()

    def my_cosmetics(self):
        """Your name look: ``{name_font: {name, file} | None, name_effect, color_gradient: {angle, stops} | None,
        video_bg: {url, poster} | None, pro}``. Without Pro the gradient and video carry ``locked: True``: kept, but nobody
        else sees them until you resubscribe."""
        return self.get_account_cosmetics()

    def set_cosmetics(self, **changes):
        """Change any of ``name_font`` (a font name from ``cosmetics_catalog()``), ``name_effect`` (``shimmer``, ``wave``,
        ``glow``, ``bounce``, ``slide``) and ``color_gradient`` (``{"angle": 90, "stops": ["#rrggbb", ...]}``, 2 to 5 colours,
        Pro; your ``color`` becomes its first colour). ``None`` clears one. Raises ``APIError`` with ``unknown_font``,
        ``unknown_effect``, ``invalid_gradient`` or ``pro_only`` (403)."""
        allowed = {'name_font', 'name_effect', 'color_gradient'}
        bad = set(changes) - allowed
        if bad:
            raise TypeError('unknown cosmetics: ' + ', '.join(sorted(bad)))
        return self.patch_account_cosmetics(json=changes)

    def set_name_font(self, name):
        """Your username font (``None`` = the usual one)."""
        return self.set_cosmetics(name_font=name)

    def set_name_effect(self, effect):
        """The animation played when someone hovers your name (``None`` = none)."""
        return self.set_cosmetics(name_effect=effect)

    def set_color_gradient(self, stops, angle=90):
        """Nookara Pro: your accent colour as a gradient (``stops``: 2 to 5 ``#rrggbb``). ``set_color_gradient(None)`` goes
        back to a solid colour."""
        return self.set_cosmetics(color_gradient=None if stops is None else {'angle': angle, 'stops': list(stops)})

    def upload_video_bg(self, file):
        """Nookara Pro: a video (or GIF, 60 MB at most, a path or ``(name, bytes, mime)``) that plays muted behind your
        profile. The server keeps the first 15 seconds at up to 720p, without sound. Returns ``{success, url, poster,
        bytes}``. Raises ``APIError`` with ``pro_only`` (403), ``bad_video``, ``unsupported_type``, ``file_too_large`` (413)
        or ``busy`` (503: try again in a minute)."""
        return self.post_media_video_bg(files={'file': file})

    def remove_video_bg(self):
        """Take your video background off (works without Pro too)."""
        return self.delete_media_video_bg()

    # Nookara Pro gifts (0.16.0)
    def gift_price(self):
        """``{price_per_week, max_weeks, pay: {credits: True, money: 'coming_soon'}}``. No sign-in needed."""
        return self.get_gifts_price()

    def my_gifts(self):
        """Your gift inventory, newest first: ``[{id, code, link, weeks, length, status, source, price, created_at,
        redeemed_by: {id, username} | None, redeemed_at, pro_until}]``. ``status`` is ``active`` (not redeemed yet),
        ``redeemed``, ``revoked`` or ``refunded``. The website and Nookara's own apps only."""
        return (self.get_gifts_mine() or {}).get('gifts') or []

    def buy_gift(self, weeks):
        """Buy a Nookara Pro gift of ``weeks`` weeks (1 to 520) with credits (50 a week). It goes into your inventory;
        send its ``link`` (``https://nookara.cc/gift/<code>``) to anyone. Returns ``{gift, cost}``. Raises ``APIError`` with
        ``insufficient_balance``, ``invalid_weeks`` or ``too_many_weeks``. Paying with money is not there yet."""
        return self.post_gifts(json={'weeks': int(weeks), 'pay': 'credits'})

    def gift_info(self, code):
        """What a gift link shows: ``{code, link, weeks, length, from: {username, pfp_url}, status, mine,
        redeemed_by_you}``. ``code`` may be the whole link. No sign-in needed."""
        return self.request('GET', '/gifts/' + gift_code(code))  # (signed in: also mine and redeemed_by_you)

    def redeem_gift(self, code):
        """Redeem a gift for yourself (``code`` or the whole link). The weeks go on top of the Pro you have. Returns
        ``{redeemed, weeks, length, applied_to, pro_until}``. Raises ``APIError`` with ``already_redeemed``,
        ``already_redeemed_by_you``, ``gift_revoked``, ``lasting_pro`` (your Pro never ends) or ``not_found``."""
        return self.post_gifts_by_code_redeem(code=gift_code(code))

    # Ember server tags (0.17.0)
    def my_server_tag(self):
        """The server tag on your profile: ``{server_tag: {id, sid, home, home_url, tag, icon_url} | None}``, plus
        ``hidden: {id, reason, tag, name}`` when the one you picked doesn't show any more (``reason`` ``revoked``: Nookara's
        staff took that server's tags away; ``removed``: the server has no tag now). Picking one goes through the server's
        homeserver, which checks you're a member: ``Homeserver.wear_server_tag(sid)``."""
        return self.request('GET', '/account/server-tag')

    def clear_server_tag(self):
        """Stop showing a server tag on your profile."""
        return self.request('DELETE', '/account/server-tag')

    def server_tag_info(self, tag_id):
        """The card a server tag opens (``tag_id`` is ``server_tag['id']``): ``{id, sid, home, home_url, tag, icon_url, name,
        description, banner_url, member_count, categories, listed, joins_open, joinable, invite_url, address, slug}``.
        ``invite_url`` only when ``joinable`` (on Discover or open joining). No sign-in needed. ``not_found`` when it
        doesn't show."""
        return (self.request('GET', '/ember/server-tags/' + quote(str(tag_id), safe=''), auth=False) or {}).get('server')

    def games_of(self, username):
        """The games someone played outside Hyperfocus and shows: ``[{id, name, icon, seconds, first_played, last_played}]``
        (``other_games`` of ``GET /hyperfocus/profile/:username``, which also has their Hyperfocus games). No sign-in needed."""
        return self.get_hyperfocus_profile_by_username(username=username).get('other_games') or []

    # clone locks (0.9.10)
    def lock_my_emojis(self, on=True):
        """Lock (or unlock) your personal emojis and stickers: nobody else can clone them to a server or add them to their
        own (the chat setting ``lock_emojis``, Ember's Privacy > Lock my emojis and stickers). Returns your settings."""
        return self.patch_chat_settings(json={'lock_emojis': bool(on)})

    def clone_check(self, picture, velora_id=None):
        """May this exact picture be copied? ``picture`` is the file's bytes or its SHA-256 (64 hex). ``velora_id``: whose
        copy it would be (its owner is never locked out). Returns ``{"locked": bool, "reason"?: "clone_locked"}``.
        No sign-in needed. (An Ember server answers the same for its own pictures at ``GET /api/v1/clone-check``.)"""
        digest = picture if isinstance(picture, str) else hashlib.sha256(bytes(picture)).hexdigest()
        query = {'sha256': digest}
        if velora_id is not None:
            query['velora_id'] = str(velora_id)
        return self.get_chat_clone_check(query=query)

    def rename_personal_sticker(self, sid, name):
        """Rename one of your personal stickers (``not_found`` if it is not yours). Messages already sent keep the old name."""
        return self.patch_chat_personal_stickers_by_sid(sid=sid, json={'name': name})

    def delete_personal_sticker(self, sid):
        """Delete one of your personal stickers (``not_found`` if it is not yours). Its picture goes too, so messages
        that sent it show "Sticker deleted" in Ember."""
        return self.delete_chat_personal_stickers_by_sid(sid=sid)

    def personal_sticker_info(self, sid):
        """Whose personal sticker this is (needs Chat): ``{sticker: {sid, name, animated, url, send}, owner: {username,
        pfp}}``. ``not_found`` (404) once its owner deleted it."""
        return self.get_chat_personal_stickers_by_sid_info(sid=sid)

    @staticmethod
    def personal_sticker_text(sticker):
        """The message text that sends a personal sticker: its picture link with ``#name`` on the end. Send it as the
        whole message (``send_dm_message``, a channel message, a group message ...); Ember shows it as a sticker and
        other apps as a picture. ``sticker`` is a sticker dict from ``personal_stickers()`` / ``add_personal_sticker()``."""
        return sticker.get('send') or f"{sticker['url']}#{sticker['name']}"

    @staticmethod
    def parse_personal_sticker(text):
        """If a message's whole text is a personal sticker, ``{sid, name, url, animated}``; otherwise None."""
        m = _STICKER_LINK.match(str(text or '').strip())
        if not m:
            return None
        return {'sid': m.group(1), 'name': m.group(3) or 'sticker', 'url': str(text).strip().split('#')[0], 'animated': m.group(2) == 'gif'}

    def emoji_info(self, eid):
        """Who an emoji belongs to (needs Chat). A server emoji answers ``{emoji, server}``; a personal emoji answers
        ``{emoji, server: None, personal: {owner: {username, pfp}}}``. One a Discord / Fluxer bridge brought in (the Ember
        server didn't have it, so a copy is kept to show it) answers ``{emoji, server: None, external: {platform, server}}``."""
        return self.get_chat_emojis_by_eid_info(eid=eid)

    def link_info(self, sid, cid):
        """What a link to a channel or message on a Nookara server is called (needs Chat), for showing it like Ember's
        "server > #channel" pill. ``{server: {sid, name, icon}, channel: {cid, name} | None, joined}``. Members get the
        channel when they can see it; anyone else only for a discoverable server and a channel @everyone can see
        (otherwise 404 ``not_found``). ``parse_message_link(url)`` gives you the sid and cid of a link."""
        return self.get_chat_link_info_by_sid_by_cid(sid=sid, cid=cid)

    def ember_jwks(self):
        """Nookara's identity keys (JWKS), used to verify instance tokens, receipts and bot-add tickets."""
        return self.get_well_known_bonfire_jwks_json()

    def ember_discovery(self):
        """``/.well-known/ember`` for the nookara.cc domain: ``{homeserver: <origin>, protocol: 2, push_gateway,
        denylist, jwks_uri, social}``. ``homeserver`` is where Nookara accounts' servers live
        (``Homeserver.from_domain("nookara.cc")`` follows it)."""
        return self.get_well_known_ember()

    def ember_homeserver(self, **kwargs):
        """The nookara.cc homeserver as a ``Homeserver``, signed in with this account's Nookara ticket (needs Chat)."""
        from .homeserver import Homeserver
        doc = self.ember_discovery()
        hs = Homeserver(doc['homeserver'], nookara_url=self.base_url, allow_insecure=self.base_url.startswith('http:'), **kwargs)
        hs.login_with_nookara(self)
        return hs

    def remote_token(self, audience):
        """A cross-homeserver token (needs Chat): ``{token, expires_in}`` for one sign-in on the homeserver at
        ``audience`` (``Homeserver.login_remote(client)`` does both steps), for example to open a DM hosted there."""
        return self.post_api_v2_auth_remote_token(json={"audience": normalize_origin(audience, allow_insecure=self.base_url.startswith("http:"))})

    def ember_payment_links(self):
        """Homeserver accounts this Nookara account pays for (PROTOCOL 19.0c): ``[{id, instance, account, handle, created_at}]``."""
        return self.get_ember_payment_links()["links"]

    def remove_ember_payment_link(self, link_id):
        """Stop paying for that homeserver account; the homeserver is told at once."""
        return self.delete_ember_payment_links_by_id(id=link_id)

    def server_latest(self):
        """The official bonfire-server build instances compare themselves with (public)."""
        return self.get_bonfire_server_latest_json()

    def ember_payout(self, url):
        """Who is paid for role-shop purchases on an instance you own."""
        return self.get_bonfire_instances_payout(query={"url": normalize_origin(url)})

    def ember_import_platforms(self):
        """Discord / Fluxer import sources and whether your account is linked: ``[{id, name, ready, bot, invite, linked}]``."""
        return self.get_bonfire_import_platforms()["platforms"]

    def ember_import_guilds(self, platform):
        return self.get_bonfire_import_by_platform_guilds(platform=platform)["guilds"]

    def start_ember_import(self, platform, guild_id, channels, instance, *, roles=(), options=None):
        """Build an import bundle on Nookara. Returns ``{job_id, ticket, instance, expires_at}``; the ticket goes to
        ``Instance.import_from_nookara``. The bundle has channels, roles and emoji, no members or messages."""
        body = {"platform": platform, "guild_id": guild_id, "channels": list(channels), "roles": list(roles),
                "instance": normalize_origin(instance)}
        if options:
            body["options"] = options
        return self.post_bonfire_import(json=body)

    def ember_import_job(self, job_id):
        return self.get_bonfire_import_by_job_id(job_id=job_id)

    def ember_directory(self, q=None, page=None):
        """Public directory of listed instances; no sign-in needed."""
        return self.get_bonfire_directory(query={"q": q, "page": page})

    def featured_projects(self, q=None, *, service=None, featured=None, limit=None, offset=None):
        """{"total", "limit", "offset", "projects": [...]}: approved projects, featured first. service = a key from
        project_services(); featured=True only featured ones; limit 1-100 (default 60). Text fields are plain text."""
        return self.request("GET", "/api/projects", query={"q": q, "service": service, "featured": 1 if featured else None,
                                                           "limit": limit, "offset": offset}, auth=False)

    def featured_project(self, slug):
        """One project by its slug: {"project": {...}}. With the submitter's token a project that isn't approved shows too."""
        return self.request("GET", "/api/projects/" + quote(str(slug), safe=""))

    def project_services(self):
        """[{"key": "login", "label": "Sign in with Nookara"}, ...]"""
        return self.request("GET", "/api/projects/services", auth=False)["services"]

    def my_projects(self):
        """Your submissions in every state (pending / approved / rejected with reject_reason / hidden)."""
        return self.request("GET", "/api/projects/mine")["projects"]

    def submit_project(self, title, tagline, url, services, *, description=None, icon=None, cover=None):
        """Send a project for review (pending). url must be https; icon / cover are a data:image URI or an https image link."""
        body = {"title": title, "tagline": tagline, "url": url, "services": list(services),
                "description": description, "icon": icon, "cover": cover}
        return self.request("POST", "/api/projects", json={k: v for k, v in body.items() if v is not None})

    def list_gallery(self, q=None, *, tag=None, page=None):
        """Public gallery of approved (verified) bots, 24 per page, most trusted first. No sign-in needed."""
        return self.get_bonfire_bots_gallery(query={"q": q, "tag": tag, "page": page})

    def gallery_tags(self):
        """Top 50 tags with the number of approved bots: ``[{"tag": "music", "count": 3}]``."""
        return self.get_bonfire_bots_gallery_tags()["tags"]

    def gallery_bot(self, bot_id):
        """Public detail of an approved bot. With the owner's (or staff) token an unlisted bot shows too, with its state."""
        return self.get_bonfire_bots_gallery_by_id(id=bot_id)

    def gallery_status(self, bot_id):
        """Owner view: ``{"gallery": {state, review_message, can_submit, can_withdraw, ...}, "log": [...]}``.
        ``state`` is private, pending, approved, rejected, delisted or banned."""
        return self.get_chat_bots_by_id_gallery(id=bot_id)

    def save_gallery_listing(self, bot_id, *, long_description=None, tags=None, support_url=None, links=None, permissions=None):
        """Save the listing fields without changing the review state (live at once for an approved bot)."""
        return self.put_chat_bots_by_id_gallery(id=bot_id, json=self._gallery_fields(long_description, tags, support_url, links, permissions))

    def submit_to_gallery(self, bot_id, *, long_description=None, tags=None, support_url=None, links=None, permissions=None):
        """Submit (or resubmit after a rejection / delisting) for review. The state becomes ``pending``.
        The bot needs a description of at least 10 characters and an avatar; the listing fields are optional and saved first."""
        return self.post_chat_bots_by_id_gallery_submit(id=bot_id, json=self._gallery_fields(long_description, tags, support_url, links, permissions))

    def resubmit_to_gallery(self, bot_id, **fields):
        """Alias of submit_to_gallery for a rejected or delisted bot."""
        return self.submit_to_gallery(bot_id, **fields)

    def withdraw_from_gallery(self, bot_id):
        """Back to ``private``. Servers that already have the bot keep it."""
        return self.post_chat_bots_by_id_gallery_withdraw(id=bot_id)

    def gallery_ticket(self, bot_id, instance):
        """Single-use add-ticket (5 minutes) for adding a listed bot to a server on ``instance``.
        Pass the ticket to ``Instance.add_gallery_bot(ticket, sid)``."""
        return self.post_bonfire_bots_gallery_by_id_ticket(id=bot_id, json={"instance": instance})

    @staticmethod
    def _gallery_fields(long_description, tags, support_url, links, permissions):
        fields = {"long_description": long_description, "tags": tags, "support_url": support_url, "links": links, "permissions": permissions}
        return {k: v for k, v in fields.items() if v is not None}

    def bot_installs(self):
        """For a *bot program* (``Client(bot_token, auth_scheme="Bot")``): the Ember instances this Nookara bot is
        installed on, ``[{origin, name, test, added_at, seen_at}]``. Open one ``Instance(origin, bot_token=...)`` bot
        gateway per entry (see ``BotProgram``) and poll again every few minutes."""
        return self.get_bonfire_bots_self_installs()["instances"]

    def hosting_plans(self):
        warnings.warn(_HOSTING_RETIRED, DeprecationWarning, stacklevel=2)
        return self.get_bonfire_hosting_plans()

    def hosting_slug_available(self, slug):
        return self.get_bonfire_hosting_slug_by_slug(slug=slug)

    def hosting_servers(self):
        return self.get_bonfire_hosting_servers()

    def hosting_server_by_url(self, url):
        return self.get_bonfire_hosting_servers_by_url(query={"url": url})["server"]

    def create_hosting_server(self, slug, name, plan="starter", *, weeks=None, restore_backup=None):
        """Deprecated: Nookara hosting is retired. Servers now live on homeservers (the nookara.cc homeserver for Nookara
        accounts: ``Homeserver.create_community`` / ``request_server``); hosted servers were moved there."""
        warnings.warn(_HOSTING_RETIRED, DeprecationWarning, stacklevel=2)
        body = {"slug": slug, "name": name, "plan": plan, "weeks": weeks, "restore_backup": restore_backup}
        return self.post_bonfire_hosting_servers(json={k: v for k, v in body.items() if v is not None})

    def buy_hosting_weeks(self, slug, weeks):
        warnings.warn(_HOSTING_RETIRED, DeprecationWarning, stacklevel=2)
        return self.post_bonfire_hosting_servers_by_slug_weeks(slug=slug, json={"weeks": weeks})

    def set_hosting_plan(self, slug, plan="starter"):
        """Switch to the free plan. Upgrading to Plus is buy_hosting_weeks()."""
        warnings.warn(_HOSTING_RETIRED, DeprecationWarning, stacklevel=2)
        return self.patch_bonfire_hosting_servers_by_slug(slug=slug, json={"plan": plan})

    def restart_hosting_server(self, slug):
        return self.post_bonfire_hosting_servers_by_slug_restart(slug=slug)

    def backup_hosting_server(self, slug):
        return self.post_bonfire_hosting_servers_by_slug_backup(slug=slug)["backup"]

    def delete_hosting_server(self, slug):
        """Backs the server up, then removes it. The name stays yours for 30 days."""
        return self.delete_bonfire_hosting_servers_by_slug(slug=slug, json={"confirm": slug})

    def hosting_backups(self):
        return self.get_bonfire_hosting_backups()["backups"]

    def download_hosting_backup(self, backup_id):
        return self.get_bonfire_hosting_backups_by_id_download(id=backup_id, raw=True)

    def upload_hosting_backup(self, path, name, url, *, slug=None):
        data = {"name": name, "url": url, "slug": slug}
        return self.post_bonfire_hosting_backups_upload(data=data, files={"file": path})["backup"]

    def delete_hosting_backup(self, backup_id):
        return self.delete_bonfire_hosting_backups_by_id(id=backup_id)


_GIFT_RE = re.compile(r'^(?:https://(?:www\.|ember\.)?nookara\.cc/(?:gift/|(?:chat)?#/gift/))?([A-Za-z0-9]{16})/?$')


def gift_code(link_or_code):
    """The code of a Nookara Pro gift: from ``https://nookara.cc/gift/<code>``, ``https://ember.nookara.cc/gift/<code>``,
    ``https://ember.nookara.cc/#/gift/<code>`` or the bare 16-character code. Raises ``ValueError`` for anything else."""
    m = _GIFT_RE.match(str(link_or_code or '').strip())
    if not m:
        raise ValueError('not a Nookara Pro gift link or code')
    return m.group(1)


def shown_name(user):
    """The name to show for a person: their `display_name` when they have one, else their `username`.

    Works on Nookara profiles (`lookup`), `/account/me`'s `account` and Ember server members / message authors (an
    Ember server's own `display_name` already falls back to the username).
    """
    user = user or {}
    return (user.get("display_name") or "").strip() or user.get("username") or ""


def _pkce():
    import base64, hashlib, secrets
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    return verifier, challenge


class AppLinkLogin:
    """A desktop App's sign-in in progress (see ``start_app_link_login``). Keep it until the app link comes back.

    ``url`` is the page to open in the person's browser. ``finish(link)`` takes the whole link your app was opened with
    (``myapp://signed-in?nookara_code=...&nookara_grant=...&state=...``), or ``finish(grant=...)`` the sign-in code the
    person pasted, and returns ``(token, scopes)``. It works once and only within 10 minutes.
    """

    def __init__(self, client, app_id, link, code, state, verifier, url):
        self._client, self.app_id, self.link, self.code, self.state, self._verifier, self.url = client, app_id, link, code, state, verifier, url

    def matches(self, link):
        """Is this app link the answer to this sign-in (same code and state)?"""
        from urllib.parse import parse_qs
        q = {k: v[0] for k, v in parse_qs(urlsplit(str(link)).query).items()}
        return q.get("nookara_code") == self.code and q.get("state") == self.state

    def finish(self, link=None, *, grant=None):
        from urllib.parse import parse_qs
        if link is not None:
            q = {k: v[0] for k, v in parse_qs(urlsplit(str(link)).query).items()}
            if q.get("nookara_code") != self.code or q.get("state") != self.state:
                raise ValueError("That app link belongs to a different sign-in")
            grant = q.get("nookara_grant")
        if not grant or not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", str(grant).strip()):
            raise ValueError("Pass the app link your app was opened with, or the sign-in code")
        result = self._client.request("POST", "/auth/ext-code/exchange", json={"code": self.code, "grant": str(grant).strip(), "code_verifier": self._verifier}, auth=False)
        return result["token"], result.get("scopes")


def start_app_link_login(app_id, link, *, base_url=BASE_URL, allow_insecure=False):
    """Start signing in a desktop or phone app that has an app link (My Account > Apps > Desktop app links).

    ``link`` is one of those links exactly, like ``myapp://signed-in``; your app has to be registered with the system to open
    it. Returns an ``AppLinkLogin``: open its ``url`` in the browser, and when the system opens your app with the link, pass
    that link to ``finish()``. It uses PKCE, so a grant some other program catches is useless without this object.
    The token works with no Origin (from your program), and from a web page only on the App's own sites.
    """
    import secrets
    if not re.fullmatch(r"app_[0-9a-f]{20}", str(app_id)):
        raise ValueError("Use the app ID from My Account > Apps")
    verifier, challenge = _pkce()
    state = secrets.token_urlsafe(24)
    client = Client(base_url=base_url, allow_insecure=allow_insecure)
    code = client.request("POST", "/auth/ext-code", json={"app_id": app_id, "redirect_uri": link, "code_challenge": challenge, "code_challenge_method": "S256", "state": state}, auth=False)["code"]
    url = base_url.rstrip("/") + "/login?" + urlencode({"code": code})
    return AppLinkLogin(client, app_id, link, code, state, verifier, url)


def device_sign_in(app_id, *, device_name=None, on_code=None, timeout=None, base_url=BASE_URL, allow_insecure=False, sleep=time.sleep):
    """Sign in a program that has no browser (a command line on a server) with a short code. Returns ``(token, scopes)``.

    The person types the code at ``verification_uri`` (https://nookara.cc/device) on any device, where they see the App's
    normal permission screen with ``device_name`` on it. ``on_code`` is called once with the code to show:
    ``{"user_code": "ABCD-EFGH", "verification_uri": ..., "verification_uri_complete": ..., "expires_in": 600, "interval": 5}``;
    without it the code is printed. This polls until the person approves, and raises ``APIError`` with ``error`` set to
    ``access_denied`` (they pressed Deny), ``expired_token`` (10 minutes passed) or ``invalid_client`` (not an App), or
    ``TimeoutError`` after ``timeout`` seconds. The token works with no Origin, like a desktop sign-in. Keep it as private as a password.
    """
    if not re.fullmatch(r"app_[0-9a-f]{20}", str(app_id)):
        raise ValueError("Use the app ID from My Account > Apps")
    client = Client(base_url=base_url, allow_insecure=allow_insecure)
    body = {"app_id": app_id}
    if device_name:
        body["device_name"] = str(device_name)[:60]
    start = client.request("POST", "/auth/device/code", json=body, auth=False)
    shown = {k: start[k] for k in ("user_code", "verification_uri", "verification_uri_complete", "expires_in", "interval") if k in start}
    if on_code:
        on_code(shown)
    else:
        print("Open %s and enter the code %s" % (shown["verification_uri"], shown["user_code"]))
    interval = max(1, int(start.get("interval") or 5))
    deadline = time.monotonic() + min(timeout if timeout is not None else 1e9, int(start.get("expires_in") or 600))
    while True:
        if time.monotonic() >= deadline:
            raise TimeoutError("Nookara device sign-in was not approved in time")
        sleep(interval)
        try:
            result = client.request("POST", "/auth/device/token", json={"device_code": start["device_code"]}, auth=False)
        except APIError as e:
            if e.error == "authorization_pending":
                continue
            if e.error == "slow_down":
                interval += 5
                continue
            raise
        return result["token"], result.get("scopes")


def login_app(app_id, *, port=0, timeout=300, on_url=None, base_url=BASE_URL, allow_insecure=False):
    """Sign in through a registered app (My Account > Apps). Returns ``(token, origin)``. Never asks for a password.

    The app needs ``http://localhost`` in its authorized URLs: the browser comes back to a small one-shot server on this
    computer with a one-time grant, which is swapped for the token. Since 0.9.6 this uses PKCE, which makes it a desktop
    sign-in: the token works from your program with no Origin at all, and from a web page only on the App's own sites.
    ``Client(token, origin=origin)`` keeps working too. Keep the token as private as a password.
    For an app with its own app link (myapp://...), use ``start_app_link_login`` instead.
    """
    import secrets
    import http.server, threading
    from urllib.parse import parse_qs
    if not re.fullmatch(r"app_[0-9a-f]{20}", str(app_id)):
        raise ValueError("Use the app ID from My Account > Apps")
    got = {}
    page = (b"<!doctype html><title>Nookara</title><p>Signed in. You can close this tab.</p><script>"
            b"fetch('/done',{method:'POST',body:location.hash.slice(1)}).then(()=>{history.replaceState(null,'','/');});</script>")

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200); self.send_header("Content-Type", "text/html"); self.send_header("Content-Length", str(len(page))); self.end_headers()
            self.wfile.write(page)

        def do_POST(self):
            body = self.rfile.read(min(int(self.headers.get("Content-Length") or 0), 4096)).decode("ascii", "replace")
            got.update({k: v[0] for k, v in parse_qs(body).items()})
            self.send_response(204); self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", port), Handler)
    server.timeout = 1
    origin = "http://localhost:%d" % server.server_address[1]
    client = Client(base_url=base_url, allow_insecure=allow_insecure)
    try:
        verifier, challenge = _pkce()
        code = client.request("POST", "/auth/ext-code", json={"app_id": app_id, "redirect_uri": origin + "/signed-in", "code_challenge": challenge, "code_challenge_method": "S256"}, auth=False)["code"]
        url = base_url.rstrip("/") + "/login?" + urlencode({"code": code})
        if on_url:
            on_url(url)
        else:
            webbrowser.open(url)
        deadline = time.monotonic() + min(timeout, 300)
        while time.monotonic() < deadline and "nookara_grant" not in got:
            server.handle_request()
    finally:
        server.server_close()
    if got.get("nookara_code") != code or "nookara_grant" not in got:
        raise TimeoutError("Nookara sign-in was not completed before the authorization code expired")
    result = client.request("POST", "/auth/ext-code/exchange", json={"code": code, "grant": got["nookara_grant"], "code_verifier": verifier}, auth=False)
    return result["token"], origin


def login(*, project_name="Python Nookara client", scopes=2049, optional_scopes=0, timeout=300, on_url=None, base_url=BASE_URL):
    """Ask the user to approve a scoped token in their browser. Never asks for a password.

    ``scopes`` is the mask you *request* (``scope_mask("PROFILE_READ", "CHAT")`` is 2049). Nothing can be
    required any more: the person may untick any scope, so check what came back with
    ``Client(token).granted_scopes()`` and handle ``ScopeError``. ``optional_scopes`` is kept for old code and
    is simply merged into ``scopes``. Project names that start with ``Ember (`` are reserved for the official apps.
    """
    if not isinstance(scopes, int) or not isinstance(optional_scopes, int) or scopes < 0 or optional_scopes < 0:
        raise ValueError("Use integer scope masks")
    requested = scopes | optional_scopes
    if not 0 < requested <= 65535:
        raise ValueError("Request at least one supported scope (bits up to 32768)")
    if re.match(r"\s*bonfire\s*\(", project_name, re.I):
        raise ValueError("Project names starting with 'Ember (' are reserved for the official apps")
    client = Client(base_url=base_url)
    mask = requested << 16
    code = client.post_auth_ext_code(json={"project_name": project_name, "permissions_integer": mask})["code"]
    url = base_url.rstrip("/") + "/login?" + urlencode({"code": code, "project": project_name, "permissions": mask})
    if on_url:
        on_url(url)
    else:
        webbrowser.open(url)
    deadline = time.monotonic() + min(timeout, 300)
    while time.monotonic() < deadline:
        result = client.get_auth_ext_code_status(query={"code": code})
        if result.get("ready"):
            return result["token"]
        time.sleep(1.5)
    raise TimeoutError("Nookara sign-in was not completed before the authorization code expired")
