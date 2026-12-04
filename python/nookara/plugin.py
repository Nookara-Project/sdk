"""Ember plugins: a program that draws dynamic channels on a homeserver (ember-server PROTOCOL 18).

A plugin opens one websocket to the homeserver (no open ports, no account) and says what its channels look like as plain
data: text, cards, lists, inputs, buttons. Every client draws that in its own style. The same channel can be a page one
moment and a chat the next, and everyone who has it open sees it change.

    plugin = EmberPlugin("https://chat.example.com", app={"id": "votes", "name": "Votes", "icon": "bar-chart"},
                         name="Lunch votes", key_file="votes.pem")
    votes = {"pizza": 0, "soup": 0}

    def view():
        return {"mode": "ui", "body": [{"type": "heading", "text": "Lunch?"}] + [
            {"type": "button", "id": f"vote.{k}", "label": f"{k}: {n}"} for k, n in votes.items()]}

    @plugin.on_channel
    async def draw(channel):
        await plugin.show(channel["cid"], view())

    @plugin.on_action
    async def pressed(action):
        votes[action["id"].split(".")[1]] += 1
        await plugin.show(action["channel"]["cid"], view())
        return {"toast": "Thanks!"}

    print("Code next to it in Ember:", plugin.tag)
    asyncio.run(plugin.run())

Needs ``pip install nookara[all]``. The key file is who the plugin is: keep it, a new key is a new plugin.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import inspect
import os
import sys
from contextlib import suppress
from types import SimpleNamespace

from ._origin import normalize_origin
from .client import APIError
from .instance_gateway import _Gateway

__all__ = ['EmberPlugin', 'PluginError', 'plugin_identity']

_CROCKFORD = '0123456789ABCDEFGHJKMNPQRSTVWXYZ'
_EVENTS = {'channel.attached': 'channel', 'channel.detached': 'channel_detached', 'message': 'message', 'message.edit': 'message_edit',
           'message.delete': 'message_delete', 'linked': 'linked', 'unlinked': 'unlinked', 'channel.updated': 'channel_updated'}


class PluginError(APIError):
    """The homeserver refused a frame. ``error`` is the code (``bad_view``, ``not_a_chat`` ...), ``path`` where in a view the
    mistake is (``view.body[2].id``)."""

    def __init__(self, d):
        super().__init__(400, {'error': d.get('code'), 'message': d.get('message')})
        self.path = d.get('path')
        self.message = d.get('message')

    def __str__(self):
        return self.message or str(self.error)


def plugin_identity(spki):
    """``(iid, pairing_tag)`` of a public key (SPKI DER bytes). The tag is what people compare in Ember's list."""
    digest = hashlib.sha256(spki).digest()
    n = int.from_bytes(digest[8:12], 'big') >> 2
    tag = ''.join(_CROCKFORD[(n >> (i * 5)) & 31] for i in range(5, -1, -1))
    return 'g' + digest.hex()[:16], tag[:3] + '-' + tag[3:]


def _load_key(key_file):
    try:
        from cryptography.hazmat.primitives import serialization as s
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    except ImportError:
        raise ImportError('Install nookara[all] to make a plugin') from None
    if key_file and os.path.exists(key_file):
        with open(key_file, 'rb') as f:
            key = s.load_pem_private_key(f.read(), None)
    else:
        key = Ed25519PrivateKey.generate()
        if key_file:
            pem = key.private_bytes(s.Encoding.PEM, s.PrivateFormat.PKCS8, s.NoEncryption())
            with os.fdopen(os.open(key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as f:
                f.write(pem)
    return key, key.public_key().public_bytes(s.Encoding.DER, s.PublicFormat.SubjectPublicKeyInfo)


class EmberPlugin(_Gateway):
    """One plugin on one homeserver. It reconnects by itself, like the other gateways.

    ``app``: the kind of plugin, ``{"id", "name", "icon", "version"}`` (``id`` is small letters, digits and ``-``).
    ``name`` and ``about``: this one. ``icon``: PNG bytes (48 KB at most). ``private=True`` keeps it out of the list of
    connected plugins unless someone types its code (``plugin.tag``).

    Handlers: ``on_channel(channel)`` draws a channel: at the start, after a reconnect and when one is picked.
    ``on_action(action)`` hears about every button; return ``{"toast", "errors", "reset", "view", "ok"}`` or nothing.
    ``on_message(message)`` hears what people write where the view is a chat. ``on("linked")`` and the other events come as
    ``{"type", "data"}``: ``gateway_ready``, ``channel_detached``, ``channel_updated``, ``message_edit``,
    ``message_delete``, ``linked``, ``unlinked``, ``problem``.
    """
    path = '/plugin-gateway?v=2'
    fatal_codes = {4003: 'bad_key', 4004: 'banned', 4006: 'replaced', 4007: 'unsupported_version', 4009: 'app_not_allowed'}

    def __init__(self, url, *, app, name, about=None, key_file=None, icon=None, private=False, allow_insecure=False, **kwargs):
        super().__init__(SimpleNamespace(url=normalize_origin(url, allow_insecure=allow_insecure)), **kwargs)
        self._key, self._spki = _load_key(key_file)
        self.iid, self.tag = plugin_identity(self._spki)
        self.app, self.name, self.about, self.icon, self.private = dict(app), name, about, icon, private
        self.channels, self.linked, self.limits = {}, None, {}
        self._next, self._running = 0, set()
        self._channel_fn = self._action_fn = self._message_fn = None

    def __repr__(self):
        return f'EmberPlugin(url={self.instance.url!r}, tag={self.tag!r})'

    # ---- handlers
    def on_channel(self, fn):
        self._channel_fn = fn
        return fn

    def on_action(self, fn):
        self._action_fn = fn
        return fn

    def on_message(self, fn):
        self._message_fn = fn
        return fn

    # ---- what a plugin says
    async def call(self, op, d):
        """Any frame that gets an answer; a refusal is a ``PluginError``."""
        if not self._socket or not self._ready.is_set():
            raise ConnectionError('The plugin is not connected')
        self._next += 1
        n = self._next
        future = self._pending[n] = asyncio.get_running_loop().create_future()
        try:
            await self._send(self._socket, {'op': op, 'd': {k: v for k, v in d.items() if v is not _SKIP}, 'id': n})
            return await asyncio.wait_for(future, self.timeout)
        finally:
            self._pending.pop(n, None)

    async def show(self, cid, view, *, user=None):
        """Draw a channel. ``user=<id from an action>`` draws it for that person alone; ``view=None`` takes that away."""
        return await self.call('view.set', {'channel': cid, 'view': view, 'user': _SKIP if user is None else user})

    async def remember(self, cid, state):
        """Keep an object (8 KB at most) with the channel: it comes back in ``channel["state"]``, also after a restart."""
        if cid in self.channels:
            self.channels[cid]['state'] = state
        return await self.call('channel.state', {'channel': cid, 'state': state})

    async def say(self, cid, text='', *, name=None, avatar=None, color=None, badges=None, **fields):
        """Write in a channel whose view is a chat, as anyone. ``fields``: ``reply_to``, ``style="event"`` (one quiet line),
        ``icon``, ``tone``, ``ui`` (parts under it). Gives ``{"id", "channel"}``."""
        author = {k: v for k, v in dict(name=name or self.name, avatar=avatar, color=color, badges=badges).items() if v is not None}
        return await self.call('message.send', {**fields, 'channel': cid, 'author': author, 'text': text})

    async def edit_message(self, message_id, **changes):
        """``text``, ``style``, ``icon``, ``tone``, ``color``, ``badges``, ``ui``: what isn't there stays, ``None`` takes it away."""
        return await self.call('message.edit', {**changes, 'id': message_id})

    async def delete_message(self, message_id):
        return await self.call('message.delete', {'id': message_id})

    async def log(self, log_id, *lines):
        """Add lines (text, or ``{"text", "label", "tone", "key", ...}``) to the ``log`` part with that id."""
        return await self.call('log.append', {'id': log_id, 'lines': [x if isinstance(x, dict) else {'text': str(x)} for x in lines]})

    async def clear_log(self, log_id):
        return await self.call('log.clear', {'id': log_id})

    async def link(self, code):
        """Link with a code somebody made in Ember: ``{"ok", "server_name", "error"}``."""
        return await self.call('link', {'code': code})

    async def unlink(self):
        return await self.call('unlink', {})

    async def close(self):
        if self._socket and self._ready is not None and self._ready.is_set():
            with suppress(Exception):
                await self._send(self._socket, {'op': 'offline', 'd': {}})
        for task in list(self._running):
            task.cancel()
        await super().close()

    # ---- the connection
    async def _session(self, sock):
        hello = await self._recv(sock)
        if hello.get('op') != 'hello':
            raise APIError(400, {'error': 'unexpected_hello'})
        d, every = hello['d'], hello['d']['heartbeat_ms'] / 1000
        signature = self._key.sign(f'bonfire-gw-v1|{d["nonce"]}|{self.iid}'.encode())
        who = {'v': 2, 'key': base64.b64encode(self._spki).decode(), 'sig': base64.b64encode(signature).decode(), 'app': self.app,
               'name': self.name, 'about': self.about, 'listing': 'private' if self.private else None,
               'icon_sha256': hashlib.sha256(self.icon).hexdigest() if self.icon else None}
        await self._send(sock, {'op': 'identify', 'd': {k: v for k, v in who.items() if v is not None}})
        beat = asyncio.create_task(self._beat(sock, every))
        try:
            while True:
                await self._frame(sock, await self._recv(sock, timeout=every * 3))
        finally:
            beat.cancel()
            with suppress(asyncio.CancelledError):
                await beat

    async def _beat(self, sock, every):
        while True:
            await asyncio.sleep(every)
            await self._send(sock, {'op': 'heartbeat', 'd': {}})

    async def _frame(self, sock, frame):
        op, d, n = frame.get('op'), frame.get('d') or {}, frame.get('id')
        future = self._pending.get(n) if n is not None else None
        if future is not None:
            if not future.done():
                future.set_exception(PluginError(d)) if op == 'error' else future.set_result(d)
        elif op == 'ready':
            self._authenticated_once = True
            self.linked, self.limits = d.get('linked'), d.get('limits') or {}
            self.channels = {c['cid']: c for c in d.get('channels') or []}
            if d.get('icon_needed') and self.icon:
                await self._send(sock, {'op': 'icon', 'd': {'png': base64.b64encode(self.icon).decode()}})
            self._ready.set()
            self._emit({'type': 'gateway_ready', 'data': d})
            for channel in self.channels.values():
                self._emit({'type': 'channel', 'data': channel})
                self._run(self._channel_fn, channel)
        elif op == 'action':
            self._run(self._act, {**d, 'channel': self.channels.get(d.get('channel'), {'cid': d.get('channel')})})
        elif op == 'error':
            self._emit({'type': 'problem', 'data': d})
        elif op in _EVENTS:
            if op == 'channel.attached':
                self.channels[d['cid']] = d
                self._run(self._channel_fn, d)
            elif op == 'channel.updated':
                self.channels.get(d.get('cid'), {}).update({k: d[k] for k in ('name', 'topic') if k in d})
            elif op == 'channel.detached':
                self.channels.pop(d.get('channel'), None)
            elif op in ('linked', 'unlinked'):
                self.linked = d if op == 'linked' else None
            elif op == 'message':
                self._run(self._message_fn, d)
            self._emit({'type': _EVENTS[op], 'data': d})

    def _run(self, fn, arg):  # (each in a task of its own: a slow one doesn't hold the others up)
        if fn is None:
            return

        async def go():
            try:
                result = fn(arg)
                if inspect.isawaitable(result):
                    await result
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._problem(exc)
        task = asyncio.ensure_future(go())
        self._running.add(task)
        task.add_done_callback(self._running.discard)

    def _problem(self, exc):
        self._emit({'type': 'problem', 'data': {'code': type(exc).__name__, 'message': str(exc)}, 'exception': exc})
        if not self._handlers.get('problem'):
            print(f'Ember plugin: {type(exc).__name__}: {exc}', file=sys.stderr)

    async def _act(self, action):
        try:
            answer = self._action_fn(action) if self._action_fn else None
            if inspect.isawaitable(answer):
                answer = await answer
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._problem(exc)
            answer = {'ok': False, 'toast': 'Something went wrong in the plugin.'}
        answer = answer or {}
        if self._socket:
            await self._send(self._socket, {'op': 'action.result', 'd': {'ok': not answer.get('errors'), **answer, 'req': action['req']}})


_SKIP = object()
