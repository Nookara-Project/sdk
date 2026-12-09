"""Ember homeservers (protocol v2): one server process with a domain, its own accounts and many servers.

A homeserver (``https://chat.example``, domain ``chat.example``) hosts accounts (``alice@chat.example``) and any
number of servers, each with an address ``slug@domain``. ``Homeserver`` is an ``Instance`` (every ``/api/v1`` route
still works with its tokens) plus the v2 routes: OAuth sign-in with PKCE and rotating refresh tokens, cross-homeserver
sign-in, friends and end-to-end encrypted DMs across homeservers, server requests, payments, push and the admin API
(registration, federation holds, branding, limits, reports).

    hs = Homeserver.from_domain("b.example")                  # follows a delegating /.well-known/ember
    login = hs.start_login("http://localhost:8765/auth/callback.html")
    print("Open", login.url)                                  # the person signs in on the homeserver's own page
    hs.finish_login(login, callback_url)                      # -> {access_token, refresh_token, account}
    print(hs.social_friends())

DMs are end-to-end encrypted (nke1, PROTOCOL 4d): the routes here list, start and manage them, but message bodies are
sealed envelopes your client makes and opens. This package does not seal v2 DM messages for you.
"""
from __future__ import annotations

import base64
import hashlib
import re
import secrets
import time
from urllib.parse import parse_qs, quote, unquote, urlencode, urlsplit

from ._origin import normalize_origin
from .client import APIError, Client
from .instance import Instance
from .social import SocialAPI, _body, _q

__all__ = ['Homeserver', 'HomeserverLogin', 'DeviceLogin', 'SocialAPI', 'parse_address', 'format_address', 'invite_link',
           'parse_invite_link', 'nookara_id', 'is_nookara_account', 'pkce_pair', 'discover_homeserver',
           'EMBER_SOFTWARE', 'NOOKARA_KINDS']

EMBER_SOFTWARE = ('ember-server', 'bonfire-server')
NOOKARA_KINDS = ('nookara', 'velora')
DEVICE_CLIENT = 'device'
DEVICE_GRANT = 'urn:ietf:params:oauth:grant-type:device_code'
_SLUG = re.compile(r'^[a-z0-9](?:[a-z0-9-]{1,30}[a-z0-9])$')
_DOMAIN = re.compile(r'^(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*(?::\d{1,5})?$')


def nookara_id(user):
    """The Nookara account id of a user object, or None. Protocol v2 servers send ``nookara_id``; older ones only
    ``velora_id`` (both are sent for now)."""
    if not isinstance(user, dict):
        return None
    value = user.get('nookara_id')
    if value is None:
        value = user.get('velora_id')
    return None if value is None else str(value)


def is_nookara_account(user):
    """True for a Nookara account on an Ember server: ``kind`` is ``"nookara"`` or the stored old value ``"velora"``."""
    return isinstance(user, dict) and user.get('kind') in NOOKARA_KINDS


def parse_address(address):
    """``"camp-fire@chat.example"`` -> ``("camp-fire", "chat.example")``. Raises ``ValueError`` for anything else."""
    text = str(address or '').strip().lower()
    slug, sep, domain = text.partition('@')
    if not sep or not _SLUG.match(slug) or '--' in slug or not _DOMAIN.match(domain):
        raise ValueError('Not a server address (slug@domain): ' + str(address))
    return slug, domain


def format_address(slug, domain):
    """``slug@domain``, checked."""
    return '@'.join(parse_address(f'{slug}@{domain}'))


def invite_link(url_base, slug, code):
    """An invite link: discovery ``invites.url_base`` (``https://<domain>/i/``) + slug + ``/`` + code. ``url_base`` may
    also be a discovery document or a homeserver origin."""
    if isinstance(url_base, dict):
        url_base = ((url_base.get('invites') or {}).get('url_base')
                    or 'https://' + ((url_base.get('homeserver') or {}).get('domain') or '') + '/i/')
    base = str(url_base)
    if not base.endswith('/i/'):
        base = base.rstrip('/') + ('/' if base.rstrip('/').endswith('/i') else '/i/')
    if not _SLUG.match(str(slug)) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', str(code)):
        raise ValueError('Bad slug or invite code')
    return base + slug + '/' + code


def parse_invite_link(url):
    """Every invite link form there is -> ``{origin, slug, code, address, instance}`` (missing parts None), else None.

    - ``https://chat.example/i/<slug>/<code>`` (protocol v2; ``/i/<slug>`` alone for a listed server)
    - ``web+ember:invite?address=<slug@domain>&code=<code>``
    - ``https://nookara.cc/chat#/i/<address>/<code>`` (an Ember client link; address may be slug@domain)
    - ``https://nookara.cc/chat#/i/<instance origin>/invite/<code>`` and ``<instance>/invite/<code>`` (protocol 1)
    """
    text = str(url or '').strip()
    if text.startswith('web+ember:'):
        q = parse_qs(text.partition('?')[2])
        address, code = (q.get('address') or [None])[0], (q.get('code') or [None])[0]
        try:
            slug, domain = parse_address(address)
        except ValueError:
            return None
        return dict(origin=None, slug=slug, code=code, address=f'{slug}@{domain}', instance=None)
    try:
        p = urlsplit(text)
    except ValueError:
        return None
    if p.scheme not in ('https', 'http') or not p.hostname:
        return None
    origin = f'{p.scheme}://{p.netloc}'.lower()
    if p.fragment.startswith('/i/'):
        rest = p.fragment[3:].split('?')[0]
        m = re.fullmatch(r'(.+)/invite/([A-Za-z0-9_-]{1,64})', rest)
        if m:
            inst = unquote(m[1])
            return dict(origin=None, slug=None, code=m[2], address=None, instance=inst if '://' in inst else 'https://' + inst)
        address, _, code = rest.rpartition('/')
        try:
            slug, domain = parse_address(unquote(address))
        except ValueError:
            return None
        return dict(origin=None, slug=slug, code=code or None, address=f'{slug}@{domain}', instance=None)
    m = re.fullmatch(r'/i/([a-z0-9-]{3,32})(?:/([A-Za-z0-9_-]{1,64}))?/?', p.path)
    if m:
        return dict(origin=origin, slug=m[1], code=m[2], address=f'{m[1]}@{p.hostname}', instance=None)
    m = re.fullmatch(r'/invite/([A-Za-z0-9_-]{1,64})/?', p.path)
    if m:
        return dict(origin=None, slug=None, code=m[1], address=None, instance=origin)
    return None


def pkce_pair():
    """``(code_verifier, code_challenge)`` for OAuth with PKCE S256."""
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b'=').decode()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
    return verifier, challenge


def discover_homeserver(domain_or_url, *, allow_insecure=False, timeout=30):
    """``(origin, discovery)`` for a domain (``chat.example``) or a URL. A ``homeserver`` that is a string is a
    delegation (``nookara.cc`` names its homeserver this way): that origin's ``/.well-known/ember`` is fetched instead,
    one step only. Falls back to ``/.well-known/bonfire`` for a server that predates the rename."""
    text = str(domain_or_url).strip()
    url = text if '://' in text else 'https://' + text
    origin = normalize_origin(url, allow_insecure=allow_insecure)
    doc = _well_known(origin, allow_insecure, timeout)
    target = doc.get('homeserver') if isinstance(doc, dict) else None
    if isinstance(target, str):
        origin = normalize_origin(target, allow_insecure=allow_insecure)
        doc = _well_known(origin, allow_insecure, timeout)
    return origin, doc


def _well_known(origin, allow_insecure, timeout):
    c = Client(base_url=origin, allow_insecure=allow_insecure, timeout=timeout)
    try:
        return c.request('GET', '/.well-known/ember', auth=False)
    except APIError as exc:
        if exc.status != 404:
            raise
        return c.request('GET', '/.well-known/bonfire', auth=False)


class HomeserverLogin:
    """One OAuth sign-in in progress: open ``url`` in a browser, then pass the callback URL to ``finish_login``."""

    def __init__(self, url, state, verifier, redirect_uri):
        self.url, self.state, self.verifier, self.redirect_uri = url, state, verifier, redirect_uri

    def __repr__(self):
        return f'HomeserverLogin(url={self.url!r})'

    def code_from(self, callback_url):
        """The ``code`` of a callback URL (query or ``#/auth/callback?...`` fragment), after checking ``state``.
        Raises ``APIError`` with the provider's ``error`` (``access_denied`` when the person cancelled)."""
        p = urlsplit(str(callback_url))
        query = p.query or (p.fragment.partition('?')[2] if '?' in p.fragment else '')
        q = {k: v[0] for k, v in parse_qs(query).items()}
        if q.get('state') != self.state:
            raise ValueError('The callback belongs to another sign-in (state does not match)')
        if q.get('error'):
            raise APIError(400, {'error': q['error'], 'error_description': q.get('error_description')})
        if not q.get('code'):
            raise ValueError('No code in the callback URL')
        return q['code']


class DeviceLogin:
    """One sign-in by code in progress (``Homeserver.start_device_login``): show ``url`` (or ``page`` and ``code``) to the
    person, then ``wait_device_login`` or ``poll_device_login``."""

    def __init__(self, answer):
        self.device_code, self.code = answer['device_code'], answer['user_code']
        self.page = answer['verification_uri']
        self.url = answer.get('verification_uri_complete') or self.page
        self.interval = max(1, int(answer.get('interval') or 5))
        self.expires_at = time.time() + int(answer.get('expires_in') or 900)

    def __repr__(self):
        return f'DeviceLogin(url={self.url!r}, code={self.code!r})'


class Homeserver(SocialAPI, Instance):
    """A protocol v2 homeserver, signed in with an access token (and a refresh token to keep it going).

    ``access_token`` works as an instance session on every route. With ``refresh_token`` a request answered
    ``401`` is retried once after a refresh; refresh tokens rotate (each refresh spends the old one), so store the new
    pair from ``on_tokens(tokens)`` or ``hs.tokens``.
    """

    def __init__(self, url, access_token=None, *, refresh_token=None, client_id='ember', on_tokens=None,
                 timeout=30, allow_insecure=False, nookara_url='https://nookara.cc', bot_token=None, session=None):
        super().__init__(url, session=access_token or session, bot_token=bot_token, timeout=timeout,
                         allow_insecure=allow_insecure, nookara_url=nookara_url)
        self.refresh_token = refresh_token
        self.client_id = client_id
        self.on_tokens = on_tokens
        self.account = None
        self.expires_at = None

    def __repr__(self):
        return f'Homeserver(url={self.url!r}, authenticated={bool(self._http.token)})'

    @classmethod
    def from_domain(cls, domain, **kwargs):
        """The homeserver of a domain (``chat.example``), following one delegation (``nookara.cc`` -> its homeserver)."""
        origin, doc = discover_homeserver(domain, allow_insecure=kwargs.get('allow_insecure', False),
                                          timeout=kwargs.get('timeout', 30))
        hs = cls(origin, **kwargs)
        hs.info = doc
        if doc.get('community'):
            hs._community = doc['community']['sid']
        return hs

    # ── discovery ──
    @property
    def protocol_version(self):
        """2 on a homeserver that hosts many servers; 1 (or missing) on an older instance."""
        info = self._discovered()
        return int(info.get('protocol_version') or info.get('protocol') or 1)

    @property
    def domain(self):
        """The part after ``@`` in this homeserver's addresses."""
        hs = self._discovered().get('homeserver')
        return (hs.get('domain') if isinstance(hs, dict) else None) or urlsplit(self.url).hostname

    @property
    def homeserver_info(self):
        """Discovery ``homeserver``: domain, name, description, icon_url, banner_url, logo_url, accent and the resolved
        ``theme`` (``theme.colors.dark`` / ``.light`` to tint a chip)."""
        hs = self._discovered().get('homeserver')
        return hs if isinstance(hs, dict) else {}

    @property
    def listed_servers(self):
        """Discovery ``communities``: the listed servers, each ``{sid, slug, address, name, icon_url, member_count, join_policy}``."""
        return list(self._discovered().get('communities') or [])

    @property
    def login_info(self):
        """Discovery ``login`` (only when the homeserver hosts accounts): authorize_url, token_url, revoke_url, account_url, methods."""
        return self._discovered().get('login') or {}

    def address(self, slug):
        return format_address(slug, self.domain)

    def invite_link(self, slug, code):
        return invite_link(self._discovered(), slug, code)

    # ── sign-in (PROTOCOL 4a) ──
    def start_login(self, redirect_uri, *, login_hint=None, prompt=None, state=None):
        """Begin an OAuth sign-in with PKCE. ``redirect_uri`` must be on one of the homeserver's ``ember_clients``
        origins (or ``http://localhost``) and end in ``/auth/callback.html`` or the fragment ``#/auth/callback``."""
        verifier, challenge = pkce_pair()
        state = state or secrets.token_urlsafe(24)
        authorize = self.login_info.get('authorize_url') or self.url + '/login'
        params = _body(response_type='code', client_id=self.client_id, redirect_uri=redirect_uri, state=state,
                       code_challenge=challenge, code_challenge_method='S256', login_hint=login_hint, prompt=prompt)
        return HomeserverLogin(authorize + ('&' if '?' in authorize else '?') + urlencode(params), state, verifier, redirect_uri)

    def finish_login(self, login, callback_url=None, *, code=None):
        """Swap the code for tokens: pass the callback URL the browser came back to (or ``code=``)."""
        code = code or login.code_from(callback_url)
        return self.exchange_code(code, login.verifier, login.redirect_uri)

    def exchange_code(self, code, code_verifier, redirect_uri):
        """``POST /api/v2/auth/token`` (authorization_code) -> ``{access_token, refresh_token, expires_in, account}``."""
        return self._take(self.post_api_v2_auth_token(json={'grant_type': 'authorization_code', 'client_id': self.client_id,
                                                            'code': code, 'code_verifier': code_verifier,
                                                            'redirect_uri': redirect_uri}))

    def refresh(self):
        """Use the refresh token: a new access token and a new refresh token (the old one is spent). Reusing a spent
        one after 30 seconds ends the whole sign-in (``invalid_grant``)."""
        if not self.refresh_token:
            raise ValueError('No refresh token')
        if self.client_id == DEVICE_CLIENT:
            return self._take(self.post_api_v2_auth_device_token(json={'grant_type': 'refresh_token',
                                                                       'refresh_token': self.refresh_token}))
        return self._take(self.post_api_v2_auth_token(json={'grant_type': 'refresh_token', 'client_id': self.client_id,
                                                            'refresh_token': self.refresh_token}))

    def revoke(self, token=None):
        """End this sign-in (its refresh family) on the homeserver."""
        token = token or self.refresh_token or self.session
        try:
            return self.post_api_v2_auth_revoke(json={'token': token})
        finally:
            if token in (self.refresh_token, self.session):
                self._http.token = self.refresh_token = None

    # sign-in by code, for scripts, games and bots without a redirect address (0.11.0, PROTOCOL 4a.1)
    @property
    def supports_device_login(self):
        """True when this homeserver hosts accounts and has sign-in by code."""
        return bool(self.login_info.get('device_authorization_url'))

    def start_device_login(self, client_name=None):
        """Begin a sign-in by code: a ``DeviceLogin`` whose ``url`` the person opens, signs in and says yes. Your program
        needs no redirect address and never sees the password. ``client_name`` is what the page calls your program.
        The session can chat, join servers and edit profile fields, but not change the account, its keys or the homeserver."""
        if not self.supports_device_login:
            raise ValueError(self.url + ' has no sign-in by code; use start_login()')
        return DeviceLogin(self.post_api_v2_auth_device(json=_body(client_name=client_name)))

    def poll_device_login(self, login):
        """Ask once: the tokens when the person said yes, None while they have not. Ask every ``login.interval`` seconds (it
        grows when the homeserver says ``slow_down``). Raises ``APIError`` ``access_denied`` or ``expired_token``."""
        try:
            tokens = self.post_api_v2_auth_device_token(json={'grant_type': DEVICE_GRANT, 'device_code': login.device_code})
        except APIError as exc:
            if exc.error == 'slow_down':
                login.interval += 5
            elif exc.error != 'authorization_pending':
                raise
            return None
        self.client_id = DEVICE_CLIENT
        return self._take(tokens)

    def wait_device_login(self, login):
        """Wait until the person said yes (up to 15 minutes) -> the tokens. To use them in a later run, make the
        ``Homeserver`` with ``refresh_token=`` and ``client_id="device"``."""
        while True:
            time.sleep(login.interval)
            tokens = self.poll_device_login(login)
            if tokens:
                return tokens
            if time.time() > login.expires_at:
                raise APIError(400, {'error': 'expired_token', 'error_description': 'This sign-in took too long. Start again.'})

    def remote_token(self, audience):
        """On your home: a cross-homeserver token for ``audience`` (another homeserver's origin), good for one exchange."""
        return self.post_api_v2_auth_remote_token(json={'audience': normalize_origin(audience, allow_insecure=self.allow_insecure)})

    def login_remote(self, home):
        """Sign in here as an account of another homeserver. ``home`` is a signed-in ``Homeserver`` (or Nookara
        ``Client``, for a Nookara account) whose ``remote_token(self.url)`` is exchanged at ``/api/v2/auth/remote``."""
        if isinstance(home, Client):
            token = home.post_api_v2_auth_remote_token(json={'audience': self.url})['token']
        else:
            token = home.remote_token(self.url)['token']
        return self._take(self.post_api_v2_auth_remote(json={'token': token}))

    @property
    def accepts_remote(self):
        """True when accounts of other homeservers may sign in here (discovery ``accounts.remote_accounts.mode`` or
        ``federation.accepts_remote`` is not ``none``)."""
        info = self._discovered()
        mode = ((info.get('accounts') or {}).get('remote_accounts') or {}).get('mode') or (info.get('federation') or {}).get('accepts_remote')
        return mode not in (None, 'none')

    def sign_in_from(self, home, *, sign=False):
        """Sign in here with whatever ``home`` can prove: a Nookara ``Client`` uses a Nookara ticket where Nookara
        accounts sign in, otherwise (a homeserver that hosts only its own accounts) the cross-homeserver sign-in;
        a signed-in ``Homeserver`` always uses the cross-homeserver sign-in. Raises ``ValueError`` when neither works
        here (the homeserver lets no other homeserver's accounts in)."""
        if isinstance(home, Client) and self.uses_nookara_accounts:
            return self.login_with_nookara(home, sign=sign)
        if not self.accepts_remote:
            raise ValueError(self.url + ' uses its own accounts and lets no other homeserver in; sign in with start_login()')
        return self.login_remote(home)

    def login(self, username, password):
        """Password sign-in through ``/api/v1/auth/login`` (a 30-day session, no refresh token)."""
        result = super().login(username, password)
        self.account = None
        return result

    def _take(self, tokens):
        if not isinstance(tokens, dict) or not tokens.get('access_token'):
            raise ValueError('Unexpected token response')
        self._http.token, self._http.auth_scheme = tokens['access_token'], 'Bearer'
        self.refresh_token = tokens.get('refresh_token') or self.refresh_token
        self.account = tokens.get('account') or self.account
        self.expires_at = time.time() + float(tokens.get('expires_in') or 3600)
        self._scopes = None
        if self.on_tokens:
            self.on_tokens(dict(tokens))
        return tokens

    @property
    def tokens(self):
        """``{access_token, refresh_token, expires_at}`` to store (keep them secret)."""
        return {'access_token': self.session, 'refresh_token': self.refresh_token, 'expires_at': self.expires_at}

    def request(self, method, path, **kwargs):
        try:
            return super().request(method, path, **kwargs)
        except APIError as exc:
            if (exc.status != 401 or not self.refresh_token or path.startswith('/api/v2/auth/')
                    or kwargs.get('auth') is False):
                raise
        self.refresh()
        return super().request(method, path, **kwargs)

    # ── servers and addresses ──
    def resolve(self, address):
        """``slug@domain`` (or a bare slug) -> ``{sid, slug, address}``. ``404 wrong_homeserver`` for another domain."""
        return self.get_api_v1_servers_resolve(query={'address': address})

    def invite(self, slug, code=None):
        """What an invite link shows (no sign-in): ``{server, code, url}``."""
        if code is None:
            return self.get_i_by_slug(slug=slug)
        return self.get_i_by_slug_by_code(slug=slug, code=code)

    def join_address(self, address, *, code=None):
        """Join a server here by its address (with an invite ``code`` it always admits you)."""
        sid = self.resolve(address)['sid']
        return self.join_invite(code) if code else self.join(sid)

    def server_limits(self, sid=None):
        """``{limits, usage (voice_minutes this month included), tier, until, overridden, tiers, tiers_available}``."""
        return self.get_api_v1_servers_by_sid_limits(sid=sid or self.community_id())

    def tier(self, sid=None):
        """The server's paid tier (owner): ``{tier, until, status, pay_request, tiers_available}``."""
        return self.get_api_v2_servers_by_sid_tier(sid=sid or self.community_id())

    def buy_tier(self, tier, sid=None):
        """Owner: ask for a pay request for ``tier`` -> ``{status: "pending", pay_request: {approve_url, ...}}``.
        ``402 nookara_link_required {link_url}``: link a Nookara account for payments first (``link_payments``)."""
        return self.post_api_v2_servers_by_sid_tier(sid=sid or self.community_id(), json={'tier': tier})

    def set_server_tag(self, tag, sid=None):
        """Manage server: the server's tag, 1 to 6 letters or digits (shown in capitals, at least one letter); ``None``
        or ``''`` removes it. It needs a server icon. Members with a Nookara account can show it on their profile. Raises
        ``APIError`` with ``invalid_tag``, ``tag_needs_icon`` or ``tag_revoked`` (Nookara's staff took the server's tags
        away). Returns the server, with ``tag`` and ``tag_active``."""
        return self.request('PATCH', '/api/v1/servers/' + quote(str(sid or self.community_id()), safe=''), json={'tag': tag or None})

    def wear_server_tag(self, sid=None):
        """Show this server's tag on your Nookara profile (you must be a member, with a Nookara account). The homeserver
        checks that and tells Nookara: ``{server_tag: {id, sid, home, home_url, tag, icon_url}}``. Leaving the server takes it
        off. ``Client.clear_server_tag()`` takes it off yourself."""
        return self.request('POST', '/api/v1/servers/' + quote(str(sid or self.community_id()), safe='') + '/tag/wear', json={})

    def server_requests(self):
        """Your server requests (creation mode ``request``): ``{requests, request_url}``."""
        return self.get_api_v2_server_requests()

    def request_server(self, name, *, slug=None, description=None, note=None):
        return self.post_api_v2_server_requests(json=_body(name=name, slug=slug, description=description, note=note))

    def cancel_server_request(self, request_id):
        return self.delete_api_v2_server_requests_by_id(id=request_id)

    # ── the account ──
    def logins(self):
        """``{logins: [{id, kind, name, enabled, linked, email?}]}``."""
        return self.get_api_v2_account_logins()

    def link_login(self, method_id, *, return_to=None):
        """``{url}``: open it in a browser to link that sign-in method to this account."""
        return self.request('POST', '/login/link/' + _q(method_id), json=_body(return_to=return_to))

    def unlink_login(self, method_id):
        return self.delete_api_v2_account_logins_by_id(id=method_id)

    def set_password(self, new_password, *, current_password=None):
        """Set or change the password (``403 fresh_sign_in_required`` for an account without one that signed in over
        10 minutes ago). Ends every other session."""
        return self.post_api_v2_account_password(json=_body(new_password=new_password, current_password=current_password))

    def remove_password(self, *, current_password=None):
        """Only while another sign-in method is linked (``409 last_login_method``)."""
        return self.delete_api_v2_account_password(json=_body(current_password=current_password))

    def payments(self):
        """``{own_nookara_account, linked, nookara_id, linked_at, available}``."""
        return self.get_api_v2_account_payments()

    def link_payments(self, *, return_to=None):
        """``{url}``: open it to link a Nookara account for payments only (PROTOCOL 19.0c)."""
        return self.post_api_v2_account_payments_link(json=_body(return_to=return_to))

    def unlink_payments(self):
        return self.delete_api_v2_account_payments_link()

    def pushers(self):
        return self.get_api_v2_pushers()

    def add_pusher(self, app_id, pushkey, *, gateway_url=None, device_name=None, show_preview=None):
        """Register for push (PROTOCOL 20); the gateway defaults to Nookara's. Remove it when signing out."""
        return self.post_api_v2_pushers(json=_body(app_id=app_id, pushkey=pushkey, gateway_url=gateway_url,
                                                   device_name=device_name, show_preview=show_preview))

    def remove_pusher(self, pushkey):
        return self.delete_api_v2_pushers_by_pushkey(pushkey=pushkey)

    # ── admin (instance admins) ──
    def admin_accounts(self):
        """Account settings: hosts_accounts, registration, remote_accounts, login_methods, ember_clients..."""
        return self.get_api_v2_homeserver_accounts()

    def update_admin_accounts(self, **changes):
        return self.patch_api_v2_homeserver_accounts(json=changes)

    def registration(self):
        """``{registration, invites, pending}``."""
        return self.get_api_v2_homeserver_registration()

    def create_registration_invite(self, *, max_uses=None, expires_in_hours=None, note=None):
        return self.post_api_v2_homeserver_registration_invites(json=_body(max_uses=max_uses, expires_in_hours=expires_in_hours, note=note))

    def delete_registration_invite(self, code):
        return self.delete_api_v2_homeserver_registration_invites_by_code(code=code)

    def approve_account(self, account_id):
        return self.post_api_v2_homeserver_registration_pending_by_id_approve(id=account_id)

    def reject_account(self, account_id):
        return self.post_api_v2_homeserver_registration_pending_by_id_reject(id=account_id)

    def admin_server_requests(self, status=None):
        return self.get_api_v2_homeserver_server_requests(query=_body(status=status))

    def approve_server_request(self, request_id, *, name=None):
        return self.post_api_v2_homeserver_server_requests_by_id_approve(id=request_id, json=_body(name=name))

    def reject_server_request(self, request_id, *, reason=None):
        return self.post_api_v2_homeserver_server_requests_by_id_reject(id=request_id, json=_body(reason=reason))

    def federation(self):
        """``{federation, accepts_remote, keys, denylists, held, throttled, homeservers, remote_accounts}``."""
        return self.get_api_v2_homeserver_federation()

    def update_federation(self, **changes):
        """Any of rate_limits, min_age_floor_days, denylists, deny, release=[domain], refresh=True."""
        return self.patch_api_v2_homeserver_federation(json=changes)

    def lift_hold(self, domain):
        """Lift a federation hold on a homeserver (``404 not_held``)."""
        return self.delete_api_v2_homeserver_federation_holds_by_domain(domain=domain)

    def rotate_signing_key(self):
        """Owner: a new federation signing key (the old one stays published for 7 days)."""
        return self.post_api_v2_homeserver_federation_rotate_key()

    def reports(self, status=None, *, before=None, limit=None):
        """DM reports on this homeserver's accounts: open one with its ``revealed_key`` in your client."""
        return self.get_api_v2_homeserver_reports(query=_body(status=status, before=before, limit=limit))

    def update_report(self, report_id, *, status=None, note=None):
        return self.patch_api_v2_homeserver_reports_by_id(id=report_id, json=_body(status=status, note=note))

    def branding(self):
        """``{branding, homeserver, fonts, limits}`` (the homeserver's own pages only, never the apps)."""
        return self.get_api_v2_homeserver_branding()

    def update_branding(self, **changes):
        """Merge into the saved branding (``theme`` and its ``dark`` / ``light`` too); ``None`` resets a key."""
        return self.patch_api_v2_homeserver_branding(json=changes)

    def reset_branding(self):
        return self.delete_api_v2_homeserver_branding()

    def upload_branding(self, kind, file):
        """``kind``: icon, banner, logo, background or font. Returns ``{kind, url, size, type}``."""
        return self.post_api_v2_homeserver_branding_upload(query={'kind': kind}, files={'file': file})

    def preview_branding(self, branding, *, page=None):
        """A 10-minute preview ``{url, expires_at, homeserver}`` of unsaved branding."""
        return self.post_api_v2_homeserver_branding_preview(json=_body(branding=branding, page=page))

    def homeserver_limits(self):
        return self.get_api_v2_homeserver_limits()

    def update_homeserver_limits(self, *, defaults=None, tiers=None):
        return self.patch_api_v2_homeserver_limits(json=_body(defaults=defaults, tiers=tiers))

    def all_servers(self, *, limit=None, before=None):
        """Every server here, newest first: ``{servers, has_more}``."""
        return self.get_api_v2_homeserver_servers(query=_body(limit=limit, before=before))

    def admin_server_limits(self, sid):
        return self.get_api_v2_homeserver_servers_by_sid_limits(sid=sid)

    def set_admin_server_limits(self, sid, *, overrides=None, note=None):
        """``overrides`` replaces the stored one; ``{}`` removes it."""
        return self.patch_api_v2_homeserver_servers_by_sid_limits(sid=sid, json=_body(overrides=overrides, note=note))
