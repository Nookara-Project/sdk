# Nookara for Python

```sh
pip install nookara
pip install "nookara[realtime]"   # websockets
pip install "nookara[signing]"    # cryptography, for signed messages and encrypted DMs
```

```python
from nookara import Client, Ember, Instance, login_app
```

0.9.0 removed the old Velora and Bonfire names: code that says `import velora_api`, `Bonfire` or `login_with_velora` needs the new names in Changes in 0.9.0.

**What's in it:** sign-in, profiles, friends, DMs, group chats, notifications, storage, credits, Ember chat and bots, bot payments and carts, Products, cart and direct pay, claims and reports, Nookara Drive, Forums, Devices and Apps, as one named method per route.

**Who can call what.** Some routes only work for a website sign-in or one of Nookara's own apps, and the server refuses anything else. Each method's entry in `catalogue.json` has a `surface`:

| surface | Who can call it |
|---|---|
| (none) | Follows the route's own auth and scopes, the normal case for your App |
| `any` | Any signed-in token: `add_to_cart`, `product_access` |
| `app` | An App with Transfer Credits: `quote_directly`, `pay_directly`. Up to 100 credits a day per App per person |
| `website` | Website sign-in only: your Products, sales, purchases, reading the cart, paying at checkout, reports and claims, managing Apps. Listed so the reference is complete, your App can't call them |
| `drive` | Nookara Drive's own app only, or Nookara for Windows |
| `forums` | Nookara Forums' own app only, for anything that changes something. Reading needs no token |
| `devices` | Nookara for Windows or a website sign-in |

To charge someone from your App, send them to checkout with `add_to_cart`, or use `pay_directly` if they gave you Transfer Credits.

## About this client

Nookara is the identity and platform API: accounts, direct messages, groups, friends,
credits, instance tickets and signing keys. **Ember** is the chat system. Ember runs on
**homeservers**: a server process at its own web address with a domain, its own accounts
(`alice@chat.example`) and any number of servers, each with an address `slug@domain`
(`garden@nookara.cc`). Nookara accounts live on the `nookara.cc` homeserver; anyone can
run another. Older Ember servers (protocol 1) hold one community each and still work the
same way. This package talks to Nookara, homeservers and older instances.

It supports Python 3.10+ and exposes every documented REST operation as a named
method, plus a generic request method. REST needs only the Python standard
library. The optional `realtime` extra installs `websockets`; the optional
`signing` extra installs `cryptography` for message signing and verification.

## Install

Use the commands at the top of this page. From a source checkout, run `python -m pip install ".[realtime]"`
inside the folder containing `pyproject.toml`. `requirements.txt` installs the
optional websocket dependency only, not the Nookara package itself.

## Sign in, and what scopes mean now

Create an app in [My Account > Apps](https://nookara.cc/me#apps) with `http://localhost` as an
authorized URL (no port: it covers any port) and the scopes you need, then sign in with its ID:

```python
from nookara import Client, login_app

token, origin = login_app("app_0123456789abcdef0123")
nookara = Client(token, origin=origin)   # an app's token only works from its authorized URLs
print(nookara.scope_names())           # what the person actually allowed
print(nookara.ember_instances())       # the Ember servers saved on this account
```

The browser shows a consent screen. **Scopes are requested, never required**: the person
can untick any of them (the risky ones start unticked), so a token can come back with
fewer scopes than you asked for. Ask only for what you use, then check:

```python
nookara.has_scope("MEDIA_UPLOAD")     # True / False  (names, labels such as "Upload Media", or bits)
nookara.granted_scopes()              # the usable mask (approved and not switched off by an admin)
nookara.require_scope("CHAT")         # raises ScopeError with a clear message
```

A call without the scope raises `ScopeError` (a subclass of `APIError`) with `scope`,
`label` and `disabled_by_admin`, so you can show "log in again to use this" instead of
crashing. `login_app()` never asks for a password. To print the URL yourself use
`login_app(..., on_url=print)`. `login(project_name=..., scopes=...)` is the legacy login with a
permissions integer: it and the tokens it made stop working on 3 December 2026.
Do not print the returned token. For an existing token use `Client(os.environ["NOOKARA_TOKEN"])`.

| Scope | Bit | Default on the consent screen | Ember instance scope |
|---|---|---|---|
| View Basic Profile | 1 | on | |
| View Sensitive Info | 2 | off | |
| Project Auth | 4 | on | |
| Modify Settings | 8 | off | |
| Read Storage / Write Storage | 16 / 32 | on / off | |
| Read Instant Messages / Send Instant Messages | 64 / 128 | on | |
| View Friends / Manage Friends | 256 / 512 | on / off | |
| Spend Credits | 1024 | off | |
| Chat Messaging | 2048 | on | `chat` (needed to sign in to an instance) |
| Upload Media | 4096 | on | `media` (uploads) |
| View Subscriptions | 8192 | on | |
| Nookara Voice | 16384 | on | `voice` |
| Sign Messages | 32768 | off | `sign` (signed messages) |

`nookara.SCOPES`, `SCOPE_LABELS`, `DEFAULT_OFF`, `INSTANCE_SCOPES`,
`scope_mask()`, `scope_names()` and `has_scope()` give you the same table in code.

## Homeservers (0.10.0)

A homeserver says `protocol_version: 2` in its discovery document (`/.well-known/ember`).
`Homeserver` is an `Instance` (every `/api/v1` route and helper works with its tokens) plus
the v2 API. Nothing about a homeserver needs Nookara except Nookara accounts.

```python
from nookara import Homeserver, Client, parse_invite_link

hs = Homeserver.from_domain("b.example")           # /.well-known/ember; a delegating domain is followed once
print(hs.domain, hs.protocol_version, [s["address"] for s in hs.listed_servers])

# sign in on the homeserver's own page: OAuth 2.0 authorization code + PKCE (S256)
login = hs.start_login("http://localhost:8765/auth/callback.html")
print("Open", login.url)                           # the person signs in there, never in your app
hs.finish_login(login, callback_url)               # the URL the browser came back to (?code=&state=)
store(hs.tokens)                                   # access token (1 hour) + refresh token (60 days)

hs = Homeserver("https://b.example", saved["access_token"], refresh_token=saved["refresh_token"],
                on_tokens=store)                   # a 401 refreshes once; refresh tokens rotate, keep the new one
sid = hs.resolve("cabin@b.example")["sid"]
hs.send_message(hs.channel_id("#general"), "hi")   # Instance helpers take sid= on a homeserver with many servers
```

- **Refresh rotation.** Every refresh spends the refresh token and returns a new pair
  (`on_tokens` gets it). A spent token used again within 30 seconds gets the same answer
  (two tabs at once); after that it ends the whole sign-in (`invalid_grant`).
- **Password sign-in** still works where the password method is on: `hs.login(user, password)`
  (a 30-day session, no refresh token).
- **Nookara accounts:** `nookara.ember_homeserver()` gives you the nookara.cc homeserver
  signed in with a Nookara ticket (needs Chat). `login_with_nookara` now uses
  `/api/v1/auth/nookara` and falls back to the old `/api/v1/auth/velora`.
- **Another homeserver's account** (cross-homeserver sign-in): `other.login_remote(hs)` asks
  your home for a token made for `other` and exchanges it there (`Client` works as the home
  for a Nookara account). Wait `retry_after` after `429 homeserver_rate_limited`.
- **Addresses and invites:** `parse_address("cabin@b.example")`, `format_address()`,
  `hs.resolve(address)`, `hs.join_address(address, code=None)`, `hs.invite_link(slug, code)`
  (`https://<domain>/i/<slug>/<code>`, from discovery `invites.url_base`), `hs.invite(slug, code)`
  (what the link shows, no sign-in) and `parse_invite_link(url)`, which reads every form
  (`/i/<slug>/<code>`, `web+ember:invite?address=&code=`, the old `#/i/<origin>/invite/<code>`).
- **Renamed fields:** user objects carry `nookara_id` next to the old `velora_id`, and a Nookara
  account's `kind` may be `"velora"` or `"nookara"`: use `nookara_id(user)` and
  `is_nookara_account(user)`. Discovery says `software: "ember-server"`; `Instance.discover()`
  reads `/.well-known/ember` and falls back to `/.well-known/bonfire`.

### Friends and end-to-end encrypted DMs (v2 social API)

The same `social_*` methods work on a `Homeserver` (its own accounts) and on Nookara's
`Client` (Nookara accounts, at `https://nookara.cc/api/v2`):

```python
hs.social_add_friend("carol@b.example")            # another homeserver works too
for f in hs.social_friends()["friends"]:
    print(f["handle"], (f.get("presence") or {}).get("status"))
dm = hs.social_start_dm(["carol@b.example", "dave@b.example"], name="Trio")["dm"]   # a group
hs.social_add_dm_members(dm["id"], ["erin@b.example"])                              # owner only
keys = hs.social_keys("l:5@b.example")              # nke1 key document: check owner, kids, clients_sig yourself
```

**DMs are end-to-end encrypted.** Every DM's messages are sealed `nke1` envelopes
(`{v: 2, ct, iv, commit, sig, signer, wraps}`, PROTOCOL 4d) posted as `enc` to
`/api/v1/channels/<dm channel>/messages` on the DM's host. A host with
`dms.require_encryption` in its discovery document refuses plain text (`400 e2ee_required`).
Elsewhere plain text works while someone in the DM has no keys, or with `unencrypted: true`
where the host says `dms.choose_unencrypted`. This package lists, starts and manages DMs and serves the key
routes (`social_keys`, `social_e2ee_me`, `social_rewrap*`), but does not seal or open v2
DM messages for you. A DM hosted on another homeserver (`hosted_here: False`) is opened
there: `Homeserver(dm["host_origin"]).login_remote(hs)`. Reports go to the sender's homeserver
with the one revealed key: `social_report(message, revealed_key, reason)`.

### Sign-in by code (0.11.0)

For scripts, games and anything else with no redirect address to come back to. The person opens
a page on their own homeserver, signs in there and says yes; your program never sees a password.

```python
hs = Homeserver.from_domain("b.example")
login = hs.start_device_login("My game")
print("Open", login.url, "- it should show the code", login.code)
hs.wait_device_login(login)                        # or poll_device_login(login) from your own loop
print(hs.account["handle"])

hs = Homeserver("https://b.example", refresh_token=saved, client_id="device", on_tokens=store)   # a later run
```

`login.page` and `login.code` are there for typing the code on another device. Such a session
chats, joins servers and edits profile fields, but cannot change the account, its keys or the homeserver
(`403 own_clients_only`). `hs.supports_device_login` says whether a homeserver has it, and
`other.login_remote(hs)` still works to visit other homeservers.

### Custom profile fields (0.11.0)

Any key and value on your profile, kept by your homeserver. The same methods work on a
`Homeserver` and on Nookara's `Client`. Changing fields with a Nookara token needs Chat.

```python
hs.set_profile_field("net.example.pet", {"kind": "fox", "name": "Mochi"})   # anything JSON can hold
hs.profile_fields()                                # yours: {key: value}
hs.profile_fields("l:5@b.example")                 # someone's, also on another homeserver
hs.profile_field("net.example.pet", default=None)
hs.delete_profile_field("net.example.pet")
```

Keys start with a small letter and hold small letters, digits, `_`, `.` and `-`. A profile holds 100 fields and
32 KiB together. Fields are public to anyone who can see the profile, so keep secrets out of them.

### Channel permission overwrites

Like Discord's (PROTOCOL 6.5): an overwrite is `{type: "role" | "member", id, allow, deny}` on a channel or a category,
`id` a rid (`"everyone"` works) or a member's principal (`l:5@b.example` too). `allow` / `deny` take a number or names:
`view_channel`, `send_messages`, `attach_files`, `embed_links`, `add_reactions`, `mention_everyone`, `manage_messages`,
`pin_messages`, `read_message_history`, `use_external_emojis`, `connect`, `speak`, `video`, `stream`, `use_soundboard`,
`manage_channel`, `manage_permissions`.

```python
hs.set_channel_overwrite(cid, "role", "everyone", deny=["add_reactions"], sid=sid)
hs.set_channel_overwrite(cid, "member", "l:5@b.example", allow=["add_reactions"], sid=sid)
print(hs.channel_overwrites(cid, sid=sid)["overwrites"])      # with allow_names / deny_names
hs.sync_channel_overwrites(cid, sid=sid)                       # follow the category again
hs.set_category_overwrite("Voice Rooms", "role", rid, allow=["speak", "stream"], sid=sid)
hs.effective_permissions(cid, "l:5@b.example", sid=sid)        # {view, post, allow, names, ...}
hs.set_role_permissions(rid, ["kick_members", "send_messages"], sid=sid)   # the whole field, by name

from nookara import effective_channel_permissions, channel_permission_names, permission_bits
server = hs.server(sid)
channel = next(c for c in server["channels"] if c["cid"] == cid)
effective_channel_permissions(server["roles"], channel["permission_overwrites"], role_ids=member["roles"], member_id=member["id"])
```

`effective_channel_permissions` (and the lower-level `base_permissions`, `channel_permissions`, `can_view_channel`) resolve
in the server's order: server permissions, the @everyone overwrite, the member's roles' overwrites (denies OR'd, then
allows OR'd), the member's own; the owner and Administrator skip it, and server-level Manage channels always sees.
Also `replace_channel_overwrites`, `remove_channel_overwrite`, the category versions, `permission_table()`
(`GET /api/v1/permissions`), and `CHANNEL_PERMISSION_NAMES` / `ROLE_PERMISSION_NAMES`. `EMBER_PERMISSIONS` has the new bits
(`ADD_REACTIONS` 1<<16 ... `USE_SOUNDBOARD` 1<<25, and `CHANGE_NICKNAME`, `MANAGE_NICKNAMES`, `CUSTOMIZE_PROFILE`).
Roles carry `permission_names`; messages may carry `suppress_embeds`; channels carry `permission_overwrites` and
`perms_synced`; the gateway sends `chat_perms_changed`.
Renaming a category keeps its overwrites (`rename_category(name, new_name)`, or `set_layout(..., renames={"old": "new"})`).
Moving a channel to another category no longer syncs it: it keeps its overwrites as its own until `sync_channel_overwrites`.
Events: `chat_perms_changed`, `chat_message_pinned {server, channel, id, pinned}` (a pin for members without Read message
history, whose replies come as `reply: {id, earlier: True}`, see `is_earlier_reply`), `chat_rtc_tracks_closed {room, tracks,
reason}` and `chat_rtc_left {room, reason: "not_allowed"}` when a voice permission is taken away mid-call. Errors
(`EMBER_PERMISSION_ERRORS`) include `cannot_grant`, `would_lock_you_out`, `no_voice_permission`, `track_kind_mismatch`,
`missing_access` (bots) and `category_taken`.

### Account, payments, push and server requests

`logins()`, `link_login(method_id)` -> `{url}`, `unlink_login()`, `set_password(new, current_password=)`,
`remove_password()`; `payments()`, `link_payments()` -> `{url}` (link a Nookara account for payments only,
needed to buy a tier when you are not a Nookara account: `402 nookara_link_required`),
`unlink_payments()`; `tier(sid)`, `buy_tier(tier, sid=)`, `server_limits(sid)` (with this month's
`usage.voice_minutes`); `pushers()`, `add_pusher(app_id, pushkey, gateway_url=)`, `remove_pusher()`;
`request_server(name, slug=)` / `server_requests()` / `cancel_server_request()` where creating needs
approval (`403 creation_requires_approval`). Nookara's side: `Client.ember_payment_links()` and
`remove_ember_payment_link(id)`.

### Homeserver admin

`registration()` (invites and accounts waiting for approval), `create_registration_invite()`,
`delete_registration_invite()`, `approve_account()` / `reject_account()`; `admin_accounts()` /
`update_admin_accounts(...)` (registration mode, login methods, remote accounts);
`admin_server_requests()`, `approve_server_request()`, `reject_server_request()`; `federation()`
(`held` and `throttled` homeservers), `update_federation(...)`, `lift_hold(domain)`,
`rotate_signing_key()`; `reports()` / `update_report()` (DM reports, opened with their revealed key);
`branding()`, `update_branding(...)`, `upload_branding(kind, file)`, `preview_branding(...)`,
`reset_branding()` (the homeserver's own pages only); `homeserver_limits()`, `all_servers()`,
`admin_server_limits(sid)`, `set_admin_server_limits(sid, overrides=)`. Every route also has its
generated name (`get_api_v2_homeserver_federation`, ...).

`tests/live_homeservers.py` runs these against a local devstack (`NOOKARA_DEVSTACK=1`).

## Ember servers (instances)

```python
from nookara import Client, Instance

nookara = Client(token)                              # needs Chat (2048)
chat = Instance("https://chat.ikelene.net")
info = chat.discover()                              # /.well-known/ember (or /.well-known/bonfire), no login
print(info["name"], info["accounts_mode"], info["build"]["version"], info["read_only"])
chat.login_with_nookara(nookara, sign="auto")         # Nookara-login instances
# chat.login("name", "password")                    # local-account instances
# chat.register("name", "password")

print(chat.scopes)                                  # instance scopes of this session: chat, voice, media, sign
channel = chat.channel_id("#general")
for message in chat.messages(channel, limit=20)["messages"]:
    print(message["author"]["username"], message["body"])
chat.send_message(channel, "Hello from Python!")
```

`login_with_nookara` asks Nookara for a short ticket made for that one instance and
trades it at `POST /api/v1/auth/nookara` (the old `/api/v1/auth/velora` on older servers). Your Nookara token never leaves Nookara. The
ticket carries the instance scopes the person allowed (`chat`, `voice`, `media`, `sign`);
`sign="auto"` signs only when Sign Messages was allowed, `sign=True` raises `ScopeError`
if not. The instance session lasts 30 days from last use.

Discovery helpers: `accounts_mode`, `features`, `build` (version, commit, build_id),
`read_only`, `instance_info()` (`GET /api/v1/instance/info`, admins also get runtime, stats
and `update`) and `update_available()`. `Client.server_latest()` returns the official
build instances compare with.

Useful methods: `servers()` / `joined_communities()`, `channels()`, `members()`,
`send_message()`, `edit_message()`, `delete_message()`, `react()`, `pin()`, `search()`,
`join()`, `invites()`, `create_invite(expires_in=, max_uses=)`, `delete_invite()`,
`join_invite(code)`, `invite_info(code)`, `join_requests()`, `accept_join_request(uid)`,
`create_channel()`, `set_channel_permissions()`, `kick()`, `webhooks()`,
`create_webhook()`, `bots()`, `create_bot()`, `backups()`, `create_backup()`, `settings()`,
`identities(ids)`, `set_notify()`. Every route also has a named method
(`get_api_v1_servers_by_sid`) and `instance.call(...)`. IDs are strings; users look like
`v:123`, `l:7`, `b:3`.

### Your servers as one object

```python
from nookara import Ember

ember = Ember(nookara, sign="auto")
ember.join_default()                              # the official server, once per account
for item in ember.communities():                  # one entry per saved server
    print(item["instance"], (item["community"] or {}).get("name"), item["error"])
ember.add("https://chat.example")                # saved on the account, follows the person between devices
```

A homeserver that hosts only its own accounts (one that lets other homeservers in) gets the cross-homeserver
sign-in instead of a Nookara ticket: as the Nookara account, or as `Ember(nookara, home=hs)`'s homeserver account
(`Homeserver.sign_in_from(home)` does the same for one server). Each item also has `communities`, every server you are in there (a homeserver hosts many);
`community` is the first of them. A server that is down, banned, in local-account mode, or where Chat was declined is
reported in `error` (`unreachable`, `local_accounts`, `chat_scope_missing`, an API code);
it never stops the others.

### Uploads and media import

```python
uploaded = chat.upload("picture.png", cid=channel)                 # needs the media scope
saved = chat.import_media("https://example.com/cat.png", cid=channel)   # the instance fetches an https URL
chat.send_message(channel, "A picture", attachments=[uploaded, saved])
```

A session without the `media` scope raises `ScopeError` before anything is sent.
Uploads also need the community's `allow_uploads` and the channel's Attach permission.

### Signing and verifying

```python
chat.login_with_nookara(nookara, sign=True)           # account key from Nookara, kept in memory
sent = chat.send_message(channel, "Signed")
ok, reason = chat.verify_message(sent["message"])   # you check it, not the instance's `verified` flag
```

Signing is optional on every Nookara-login instance and never required. It needs the
Sign Messages scope and the `signing` extra. Signatures follow protocol section 8, including
`url:` entries for link-only GIFs. `verify_message` reads the public key from Nookara and
checks owner, revocation time and the Ed25519 signature.

### Webhooks need no login

```python
from nookara import execute_webhook
execute_webhook("https://chat.ikelene.net/api/v1/webhooks/ID/TOKEN", "Build finished")
```

### Bots

An **instance bot** is created on one instance (`chat.create_bot("pingbot")` returns the
token once) and uses a bot token. REST is Discord-style at `/bot/v1` with numeric ids, the
bot gateway is `/bot/gateway`:

```python
bot = Instance("https://chat.ikelene.net", bot_token=os.environ["EMBER_BOT_TOKEN"])
async with bot.bot_gateway() as gateway:
    async for event in gateway:                    # {"type": "MESSAGE_CREATE", "data": {...}}
        ...
bot.bot_send("NUMERIC_CHANNEL_ID", "pong")
```

A **Nookara developer bot** lives on your Nookara account and can be listed in the bot
gallery (Discovery > Bots) so others add it to their servers. Each instance makes its own
bot account for it, but the token is the same. A bot program serves all of them:

```python
from nookara import BotProgram

async with BotProgram(os.environ["NOOKARA_BOT_TOKEN"]) as bot:   # GET /bonfire/bots/self/installs
    async for event in bot:                                      # {"instance", "type", "data", "seq"}
        if event["type"] == "MESSAGE_CREATE" and event["data"]["content"] == "!ping":
            await bot.send(event["instance"], event["data"]["channel_id"], "pong")
```

It opens one gateway per install, re-reads the install list every 5 minutes, and keeps
going when one instance fails. Gallery owner calls: `list_gallery()`, `save_gallery_listing()`,
`submit_to_gallery()`, `gallery_status()`, `withdraw_from_gallery()`, `gallery_ticket()` and
`Instance.add_gallery_bot(ticket)`.

### User gateway

```python
chat.login_with_nookara(nookara)
async with chat.gateway() as gateway:
    async for event in gateway:
        if event["type"] == "chat_message":
            print(event["message"]["body"])
    # or: @gateway.on("chat_message") ... then: await gateway.run()
await_ack = await gateway.send_message(channel, "hi")   # waits for chat_ack
```

It reconnects with capped backoff and jitter (1s to 30s), pings every 25 s, and stops on
close codes 4001 and 4003. There is no replay: after `gateway_ready` follows a drop,
refetch history over REST and dedupe by id.

### Other Nookara-side Ember helpers

`Client`: `instance_token(url)`, `signing_key()`, `ember_instances()`,
`set_ember_instances(urls)`, `sync_ember_instances(urls)`, `ember_default_instance()`,
`ember_default_joined()`, `ember_instance_prefs()`, `ember_directory(q)`,
`ember_profiles(ids)`, `ember_key(kid)`, `ember_jwks()`, `ember_scopes()`,
`ember_import_platforms()` / `start_ember_import()` (Discord and Fluxer bundles),
`ember_discovery()` (`/.well-known/ember` for nookara.cc), `ember_homeserver()`, `remote_token(audience)`,
`ember_payment_links()`. Nookara hosting is retired: hosted servers were moved to the nookara.cc homeserver
with their addresses kept, and `hosting_plans()`, `create_hosting_server()`, `buy_hosting_weeks()` and
`set_hosting_plan()` now warn (`DeprecationWarning`); the backup helpers still work while the old servers' backups
exist. Examples are in `examples/ember_*.py` and `examples/homeserver.py`.

## Nookara REST methods

Nookara-hosted chat servers (`/chat/servers`, `/chat/channels` and so on) are
legacy and read-only now (writes answer `server_read_only` with `moved_to`). Direct
messages, groups, friends, storage, credits and presence are unchanged.

```python
nookara.send_dm("someone", "Hello from Python!")
nookara.set_activity("My game", state="In the menu", ttl=600)
nookara.clear_activity()
```

The old `servers()`, `server()`, `messages()` and `send_message()` helpers on `Client`
still call the legacy routes (they now emit a `DeprecationWarning`); use `Instance` for
new work.

Group chats have reactions, edits and pins, and DMs have pins (0.6.3):

```python
nookara.patch_groups_by_room_messages_by_id(room="grp_x", id="a1b2c3", json={"message": "fixed"})  # your own message
nookara.delete_groups_by_room_messages_by_id(room="grp_x", id="a1b2c3")                             # your own message
nookara.put_groups_by_room_messages_by_id_reactions_by_emoji(room="grp_x", id="a1b2c3", emoji="\N{THUMBS UP SIGN}")
nookara.delete_groups_by_room_messages_by_id_reactions_by_emoji(room="grp_x", id="a1b2c3", emoji="\N{THUMBS UP SIGN}")
nookara.put_groups_by_room_messages_by_id_pin(room="grp_x", id="a1b2c3")    # any member, 50 per group
nookara.get_groups_by_room_pins(room="grp_x")["messages"]
nookara.put_im_by_id_pin(id=123)                                            # either person, 50 per conversation
nookara.get_im_with_by_username_pins(username="someone")["messages"]
```

The realtime client gets `room_message_edited`, `room_message_reactions`, `room_message_deleted`, `room_pins_update`,
`im_deleted` and `im_pins_update`.

`send_dm(username, message)` requires Send Instant Messages (128). Storage uses Read (16) /
Write (32); its values are strings. Use `json.dumps()` / `json.loads()` for structured data.

Every operation in the downloadable catalogues (Nookara on `Client`, instances on `Instance`)
has a named method. For example:

```python
chat.post_api_v1_servers_by_sid_roles(
    sid="YOUR_SERVER_SID", json={"name": "Member", "permissions": 257}
)
chat.call("get_api_v1_servers_by_sid", sid="YOUR_SERVER_SID")
nookara.call("get_bonfire_hosting_plans")
nookara.request("GET", "/bonfire/instances")
```

Use `query={...}` for queries, `json={...}` for JSON, or `data={...}, files={...}` for
multipart. Path parameters are URL encoded; optional parameters may be omitted. The API
checks token scopes, server/channel roles, rank and privacy separately. File values can
also be `(filename, bytes_or_file_object, mime_type)`. This client buffers multipart data
with a 64 MiB limit; server limits can be smaller.

## Errors

```python
from nookara import APIError, ScopeError, TransportError

try:
    chat.upload("picture.png")
except ScopeError as exc:
    print("Log in again and keep this permission ticked:", exc.label or exc.error)
except APIError as exc:
    print(exc.status, exc.error, exc.retry_after, exc.moved_to)
except TransportError:
    print("Network error. Check whether a write completed before retrying.")
```

The library does not retry requests automatically. Handle 429 using Retry-After or
`retry_after` when present, with backoff. Error payloads are available as `exc.payload`.
Some endpoints return empty 204, text or binary responses; use `raw=True` for bytes.
Redirects are rejected so credentials are never forwarded.

## Realtime user client (Nookara)

```python
import asyncio
import os
from nookara import RealtimeClient

async def main():
    async with RealtimeClient(os.environ["NOOKARA_TOKEN"]) as socket:
        await socket.set_activity("My Python app", state="Connected")
        async for event in socket:
            if event.get("type") in ("im_received", "presence_update"):
                print(event)

asyncio.run(main())
```

This is Nookara's own socket: presence, direct messages, groups, calls. Entering the context
waits for `auth_success`, checks `tos_required`, starts the reader and sends `chat_hello`
when the Chat scope is granted. Its `chat_*` frames only concern legacy Nookara-hosted
servers; Ember chat uses the instance gateway above. `rpc()` is only for frames with nonce
replies. On disconnect, reconnect, authenticate, refetch REST state and rebuild presence.
There is no durable websocket replay.

### Your status, with controls

An app can put buttons, sliders and the other dynamic UI parts under the status it sets. Only you see them, in
Ember's panel at the bottom left, and presses come back to this socket. The status lasts as long as the socket.

```python
paused = False

def controls():
    return [
        {"type": "button", "id": "toggle", "label": "Play" if paused else "Pause",
         "icon": "play" if paused else "pause", "submit": False},
        {"type": "button", "id": "next", "label": "Skip", "icon": "skip-forward", "submit": False},
    ]

async def on_press(press):  # {"id", "value", "values"}
    global paused
    if press["id"] == "toggle":
        paused = not paused
        await socket.set_activity("Chime", type="listening", paused=paused, ui=controls())
        return "Paused" if paused else "Playing"
    return {"toast": "Skipped"}

async with RealtimeClient(os.environ["NOOKARA_TOKEN"]) as socket:
    await socket.set_activity("Chime", type="listening", details="Song", state="Artist", ui=controls(), on_press=on_press)
    async for event in socket:
        ...
```

`on_press` may be async, and returns None, a toast string, or `{"ok", "toast", "errors", "reset"}`. Keep reading
events, since presses arrive through the same reader. A status takes at most 40 parts and 16 KB, and no logs. Parts
with a mistake come back as a `chat_error` event with `error="bad_view"` and the `path`. Over HTTP
(`Client.set_activity`) nobody hears presses, so there `ui` only takes buttons with a `url` or `copy`.

This package transports voice signaling but does not implement WebRTC, audio
capture/playback or a desktop UI. See the voice guide for a WebRTC implementation,
including two peer connections and subscription snapshots.

## Legacy Nookara bots and webhooks

These Nookara-hosted routes are read-only now; use the instance bots and webhooks above.

```python
bot = Client(os.environ["NOOKARA_BOT_TOKEN"], auth_scheme="Bot")
me = bot.get_chat_api_v1_users_me()
```

## Plugins and dynamic channels (0.12.0)

A `dynamic` channel is drawn by a plugin: a program of yours that connects to the homeserver and says what the channel looks
like, as plain data. Never HTML, so every client (web, desktop, terminal) draws it in its own style. The same channel can be a
page with inputs and buttons one moment and a chat the next, and nobody has to reload. Minecraft servers (Ember Link) are one
of these plugins.

```python
import asyncio
from nookara import EmberPlugin                                 # pip install nookara[all]

plugin = EmberPlugin("https://chat.example.com", app={"id": "lunch", "name": "Lunch", "icon": "coffee"},
                     name="Lunch votes", key_file="lunch.pem")   # keep the key file: a new key is a new plugin
votes = {"pizza": 0, "soup": 0}

def page():
    return {"mode": "ui", "body": [
        {"type": "heading", "text": "What do we eat?"},
        *({"type": "progress", "label": k, "value": n, "max": max(1, sum(votes.values()))} for k, n in votes.items()),
        {"type": "form", "id": "f", "children": [
            {"type": "radio", "id": "what", "label": "Your pick", "required": True, "options": list(votes)},
            {"type": "button", "id": "vote", "label": "Vote", "style": "primary"}]}]}

@plugin.on_channel                                               # at the start, and when someone picks this plugin
async def draw(channel):
    await plugin.show(channel["cid"], page())

@plugin.on_action                                                # someone pressed a button
async def pressed(action):
    votes[action["values"]["what"]] += 1
    await plugin.show(action["channel"]["cid"], page())
    return {"toast": "Thanks!", "reset": True}                   # or {"errors": {"what": "Not that one."}}

print("The code next to it in Ember:", plugin.tag)
asyncio.run(plugin.run())
```

In Ember, make a Dynamic channel and pick the plugin there (or give it a link code: `await plugin.link(code)`).

- A chat: `show(cid, {"mode": "chat", "header": [...]})`, then `say(cid, "hi", name="Steve", avatar=..., color="#55ff55",
  badges=[{"text": "ADMIN", "tone": "danger"}])`, `say(cid, "joined the game", name="Steve", style="event", icon="log-in")`,
  `edit_message`, `delete_message`. `@plugin.on_message` hears what people write there.
- A page for one person only: `show(cid, view, user=action["user"]["id"])`, or `{"view": view}` in the answer to an action.
- `remember(cid, {...})` keeps 8 KB with the channel (`channel["state"]`), so a plugin needs no storage of its own.
- `log("console", "a line", {"text": "Careful", "label": "WARN", "tone": "warning"})` adds to a `log` part.
- A mistake in a view is a `PluginError` whose `path` says where (`view.body[2].id`), and the last good view stays.

Every part, input and limit: PROTOCOL 18 in ember-server, or https://nookara.cc/guides/velora-api#plugins.

For the people on the other side (`Instance` and `Homeserver`): `dynamic_channel(cid)`, `press(cid, "vote", values={"what":
"soup"})`, `press_message(message_id, ...)`, `plugins()`, `connected_plugins(tag="ABC-123")`, `link_plugin(iid, cid=...)`,
`plugin_code()`, `unlink_plugin(iid)`, `set_channel_plugin(cid, iid)`, `plugin_audit()`.

### The same parts under a bot's message

```python
bot = Instance("https://chat.example.com", bot_token=TOKEN)
bot.bot_send(channel_id, "Pizza night!", ui=[
    {"type": "radio", "id": "size", "label": "Size", "required": True, "options": ["small", "large"]},
    {"type": "button", "id": "order", "label": "Order", "style": "primary"}])

async with bot.bot_gateway() as gateway:
    async for event in gateway:
        press = event.get("data") or {}
        if event["type"] == "INTERACTION_CREATE" and "ui" in press.get("data", {}):
            bot.bot_answer(press, toast=f"One {press['data']['ui']['values']['size']} pizza!", reset=True)  # within 3 s
```

## Polls and forums (0.12.0)

```python
message = chat.send_poll(cid, "What do we eat?", ["Pizza", "Soup"], multiple=False, anonymous=False, minutes=1440)["message"]
poll = chat.vote(message["id"], 1)             # answer ids; vote(id) without any takes it back
chat.poll_voters(message["id"]); chat.end_poll(message["id"])

chat.forum_posts(forum_cid, q="map", tag=None)["posts"]
post = chat.create_post(forum_cid, "The map stays grey", "Since the update.", tags=[tag_id])
chat.send_message(post["cid"], "Same here")    # a post is a channel of its own
chat.update_post(post["cid"], locked=True)
```

## Game servers before dynamic channels

Ember servers without `features.dynamic_ui` still have the old game channels: `game_connected()`, `game_link()`,
`game_status()` and `game_exec()` are for those. `Client.game_*` are the legacy Nookara routes.

## Bot payments (0.5.0)

A bot can ask a Nookara user for credits. The bot authenticates with its **bot token**; the buyer
opens the returned `pay_url`, signs in with their normal login (no scopes, no app authorization)
and presses Pay. The credits go to the bot's owner. There is no webhook, so you poll.

```python
from nookara import BotClient, is_paid, OrderConflict, BuyerError, PaymentError

bot = BotClient(os.environ["BOT_TOKEN"])
request = bot.create_payment_request("alice", 20, "ord-1001", description="Premium pack",
                                     return_url="https://shop.example/done", expires_in=900)
print(request["pay_url"])                         # send the buyer here, do not log it publicly
final = bot.wait_for_payment(request["id"], timeout=900, poll=3)   # PaymentTimeout when still pending
if is_paid(final) and final["amount"] == 20:      # fulfil ONLY when paid; check amount and buyer id
    ...
```

`get_payment_request(id)`, `find_payment_request(order_id)` (None if unknown),
`list_payment_requests(status=None, limit=None)` and `cancel_payment_request(id)` complete the set.
Repeating `create_payment_request` with the same order id, buyer and amount returns the existing request
(`idempotent_replay` is true); a different buyer or amount raises `OrderConflict`. Errors are
`PaymentError` subclasses (still `APIError`): `InvalidBotToken`, `MerchantUnavailable`,
`InvalidPaymentRequest`, `BuyerError`, `OrderConflict`, `PaymentInProgress`, `NotCancellable`,
`PaymentNotFound` and `PaymentRateLimited`; `error.error` keeps the server code. Run this on a server:
**never put a bot token in a Scratch/PenguinMod project, web page or app** (the PenguinMod extension has no
payment blocks for that reason). See `examples/bot_payments.py` and the Bot payments section of the guide.

Bot presence: a bot is online in a community while it holds an authenticated `/bot/gateway` connection.
Member objects from `Instance.members(...)` carry `presence` (`"online"` or `"offline"` for bots, `null` for
people) and the instance websocket (`InstanceGateway`) delivers `chat_presence` events; the library passes these through unchanged.
`Client.bot_installs()` includes staff test installs with `test: true` (not counted as real installs; skip them).

## Notifications (0.5.7)

Friend requests, credits, store sales, badges, membership, hosting and messages from the Nookara team are
notifications (the bell on the site and in Ember). System DMs are gone: those messages are notifications now.

```python
page = nookara.notifications(unread=True, limit=20)      # {"notifications": [...], "next_cursor": ..., "unread": n}
for n in page["notifications"]:
    print(n["category"], n["title"], n["body"])          # plain text, **bold** is the only markup
nookara.mark_notifications_read([n["id"] for n in page["notifications"]])   # or mark_notifications_read(all=True)
print(nookara.unread_notifications())
for category in nookara.notification_settings():          # locked ones (system, moderation) are always on
    print(category["key"], category["list"], category["email"], category["locked"])
nookara.set_notification_settings({"friends": {"email": False}})
```

`mark_notifications_unread(ids)` and `delete_notification(id)` complete the set; the generated methods are
`get_account_notifications`, `get_account_notifications_unread_count`, `post_account_notifications_read`,
`post_account_notifications_unread`, `delete_account_notifications_by_id`, `get_account_notification_settings`
and `patch_account_notification_settings`. Live changes arrive on the user websocket:

```python
async with RealtimeClient(os.environ["NOOKARA_TOKEN"]) as socket:
    async for event in socket.notification_events():     # notification_new / notifications_updated
        print(event["type"], event["unread"])
```

`notification_new` carries `notification` (same shape as the list) and `unread`; `notifications_updated` carries
`unread` and one of `read` (ids or `"all"`), `unread_ids` or `deleted`. The older `/notifications` routes still
exist for the Scratch extension. Staff can send with `post_admin_notifications_send`.

## Bot aliases (0.5.8)

A bot can post a message under another name and avatar. The message still belongs to the bot (mentions,
moderation and reports use the real bot); clients show the alias with a mask icon and the tooltip
"Posted by BOT as ALIAS". Only bot tokens may set an alias; a user or session token gets `403 alias_bots_only` (`APIError`), also for `alias=None` and on the gateway `chat_send`.

```python
from nookara import Instance, make_alias

bot = Instance("https://chat.ikelene.net", bot_token=os.environ["BOT_TOKEN"])
sent = bot.bot_send("CHANNEL_ID", "Welcome in!", alias={"name": "Narrator", "avatar_url": "https://example.com/n.png"})
print(sent["alias"])                        # {"name": "Narrator", "avatar_url": "https://example.com/n.png"}
bot.bot_edit("CHANNEL_ID", sent["id"], alias=make_alias("Storyteller"))   # change it
bot.bot_edit("CHANNEL_ID", sent["id"], alias=None)                        # clear it
```

`name` is 1-32 characters with no line breaks and `avatar_url` is optional (`None` or `""` = no avatar), `https://` only, at most 500
characters, no `user:pass@`, no whitespace; leaving `alias` out of `bot_edit` keeps the current one; `make_alias` checks both before the request (`ValueError`). `alias=` is also accepted by
`BotProgram.send(...)` (through its fields), `Instance.send_message`, `Instance.edit_message` and
`InstanceGateway.send_message`. Messages are plain dicts in this library, so read `message["alias"]`, which is
`None` or `{"name", "avatar_url", "unmarked"}`; `message["author"]` is always the real bot.

Unmarked aliases: when an Ember server's owner turns on Server settings > Danger zone > Advanced > "Allow unmarked aliases"
(`advanced.unmarked_aliases`, owner only) and the bot has the "Use unmarked aliases" role permission (4096) or Administrator,
its aliases come back with `"unmarked": True` and, when the name matched exactly one member of that server, `"member_id"`
(a principal on the client API, a numeric id on the bot API). Clients then show the alias like a normal member message. Nothing
changes in this library: the fields are just more dict keys, and `message["author"]` is still the real bot.

## Complete reference

https://nookara.cc/guides/velora-api

The catalogue records the live API on 2026-10-19. Staff-only routes are left out. Not every
input has a strict JSON Schema and not every privileged operation is tested live. The
server remains authoritative. Internal bridge/payment integration credentials and
deployment callbacks are not public client APIs.

## Changes in 0.18.0

- `nookara.device_sign_in(app_id, device_name=..., on_code=...)` signs in a program that has no browser (a command line on a server) with a short code. It calls `on_code({"user_code": "ABCD-EFGH", "verification_uri": ..., ...})` (without it, it prints one) and polls until the person types the code at `https://nookara.cc/device` and approves; they see your App's normal permission screen with the device name on it. It returns `(token, scopes)` and raises `APIError` with `error` `access_denied`, `expired_token` or `invalid_client`, or `TimeoutError` if you pass `timeout=` seconds. The token works with no Origin. Routes: `POST /auth/device/code`, `POST /auth/device/token`.

```python
import nookara

token, scopes = nookara.device_sign_in("app_...", device_name="my-vps (Linux)",
                                       on_code=lambda c: print("Open", c["verification_uri"], "and enter", c["user_code"]))
me = nookara.Client(token)
```

## Changes in 0.17.0

- Ember server tags. A server can pick 1 to 6 letters or digits (`Homeserver.set_server_tag(tag, sid)`, Manage server, needs
  a server icon); its members with a Nookara account show it on their profile with `Homeserver.wear_server_tag(sid)` (the
  homeserver checks the membership; leaving takes it off). Profiles, message authors and `user_update` carry
  `server_tag: {id, sid, home, home_url, tag, icon_url}`. `Client.my_server_tag()`, `Client.clear_server_tag()`, and
  `Client.server_tag_info(id)` (no sign-in) for the card a tag opens: name, description, banner, member count, categories,
  and `invite_url` when anyone may join. Routes: `GET`/`DELETE /account/server-tag`, `GET /ember/server-tags/:id`,
  `PATCH /api/v1/servers/:sid {tag}`, `POST /api/v1/servers/:sid/tag/wear`.

## Changes in 0.16.0

- Nookara Pro gifts. `buy_gift(weeks)` buys a gift of 1 to 520 weeks with credits (50 a week) and returns
  `{gift, cost}`; send `gift['link']` (`https://nookara.cc/gift/<code>`) to anyone. `my_gifts()` is your inventory
  (`status`: `active`, `redeemed`, `revoked`, `refunded`, with who redeemed it and when), `gift_info(code)` is what a link
  shows, `redeem_gift(code)` redeems one for yourself (the weeks go on top of the Pro you have; Pro that never ends gives
  `lasting_pro`). `gift_price()` needs no sign-in, and `gift_code(link)` pulls the code out of a link. Buying and redeeming
  only work with tokens from the website or Nookara's own apps (`own_clients_only`). Paying with money comes later.
  Routes: `GET /gifts/price`, `GET /gifts/mine`, `POST /gifts`, `GET /gifts/:code`, `POST /gifts/:code/redeem`.

## Changes in 0.15.0

- Name looks. Everyone can pick a username font (24, `name_font: {name, file}`, the file on cdn.nookara.cc) and a hover
  animation (`name_effect`: `shimmer`, `wave`, `glow`, `bounce`, `slide`). Nookara Pro adds a gradient accent
  (`color_gradient: {angle, stops}`; `color` stays a plain colour, the gradient's first) and a video background
  (`video_bg: {url, poster}`, on full profiles). They come on profiles, message authors, members and `user_update`.
  Without Pro the gradient and video are not sent to anyone; `my_cosmetics()` still has them with `locked: True`.
- `cosmetics_catalog()`, `my_cosmetics()`, `set_cosmetics(**changes)`, `set_name_font(name)`, `set_name_effect(effect)`,
  `set_color_gradient(stops, angle=90)`, `upload_video_bg(file)`, `remove_video_bg()`. Routes:
  `GET /account/cosmetics/catalog`, `GET`/`PATCH /account/cosmetics`, `POST`/`DELETE /media/video-bg`.

## Changes in 0.14.0

- Evolving badges. Account age, Pro streak and credits are now one badge each whose level, name and icon change over
  time. Badge payloads keep `name`, `description` and `icon_url` and add `slug`, and the evolving ones add `family`,
  `level`, `max_level` and `progress` (`{current, next, unit, next_name}`, `None` at the top level). `badges_of(username)`
  reads someone's badges, `badge_levels()` lists every badge with the levels of the evolving ones. The old `years_1/2/5`,
  `credit_collector`, `credit_hoarder`, `credit_baron` and `economy_mogul` badges are gone.
- What's new: `whats_new()` gives the changelog entries this account hasn't seen yet (`{id, date, title, markdown}`,
  newest first) and the badges that evolved since it last looked. `mark_whats_new_seen(ids=None)` marks them seen on
  every device. Routes: `GET /account/whats-new`, `POST /account/whats-new/seen`.

## Changes in 0.12.0

- `EmberPlugin`: draw dynamic channels (pages with inputs and buttons, or a chat) on a homeserver.
- Bots: `bot_send(..., ui=[...])`, `bot_edit(..., ui=...)` and `bot_answer(interaction, ...)`.
- Polls: `send_poll`, `vote`, `poll_voters`, `end_poll`. Forums: `forum_posts`, `create_post`, `update_post`, `delete_post`.
- Using and managing dynamic channels: `dynamic_channel`, `press`, `press_message`, `plugins`, `link_plugin` and the rest.
- Your status with controls: `RealtimeClient.set_activity(name, ui=[...], on_press=...)`. Only you see them, and
  presses come back to `on_press`. New route `post_chat_presence_activity_action`.

## Changes in 0.11.0

- Custom profile fields on `Homeserver` and `Client`: `profile_fields`, `profile_field`, `set_profile_field`,
  `delete_profile_field`.
- Sign-in by code on `Homeserver`: `supports_device_login`, `start_device_login`, `poll_device_login`,
  `wait_device_login` and `DeviceLogin`.
- Games played outside Hyperfocus on `Client` (needs Chat): `played_games()`, `hide_played_game(id, hidden=True)`,
  `forget_played_game(id)`, `forget_played_games()`, `save_played_games(on=True)`. `games_of(username)` reads the ones
  someone shows and needs no sign-in.

## Changes in 0.10.0

Homeservers (Ember protocol v2). Nothing was removed; old names keep working.

- `Homeserver` (an `Instance`): discovery (`protocol_version`, `domain`, `homeserver_info` with the branding
  theme, `listed_servers`, `login_info`), `Homeserver.from_domain()` following a delegation, OAuth sign-in with
  PKCE (`start_login` / `finish_login` / `exchange_code`), `refresh()` with rotating refresh tokens and one
  automatic refresh on a 401, `revoke()`, cross-homeserver sign-in (`remote_token`, `login_remote`),
  `resolve(address)`, `join_address`, `invite(slug, code)`, `invite_link`, account (`logins`, `link_login`,
  `set_password`, `remove_password`), payments (`payments`, `link_payments`, `unlink_payments`, `tier`,
  `buy_tier`, `server_limits`), push (`pushers`, `add_pusher`, `remove_pusher`), server requests, and the
  admin API (registration invites and approval, account settings, server requests, federation and holds,
  DM reports, branding, limits, every server).
- `SocialAPI` on both `Homeserver` and `Client`: `social_friends`, `social_add_friend`, `social_accept_friend`,
  `social_remove_friend`, `social_block` / `social_unblock`, `social_profile`, `social_keys`, `social_dms`,
  `social_dm`, `social_start_dm`, `social_rename_dm`, `social_add_dm_members`, `social_remove_dm_member`,
  `social_leave_dm`, `social_read_dm`, `social_rewrap_list` / `social_rewrap`, `social_e2ee_me`,
  `social_report`, `social_lookup`. DMs are end-to-end encrypted; this package does not seal v2 messages.
- Helpers: `parse_address`, `format_address`, `invite_link`, `parse_invite_link`, `nookara_id`,
  `is_nookara_account`, `pkce_pair`, `discover_homeserver`.
- `Client`: `ember_discovery()`, `ember_homeserver()`, `remote_token()`, `ember_payment_links()`,
  `remove_ember_payment_link()`, and generated methods for Nookara's `/api/v2` social routes, `/.well-known/ember`,
  the deny list, payment links and Sign in with Nookara (`/oauth/*`, `/.well-known/openid-configuration`).
- `Instance`: `discover()` reads `/.well-known/ember` first and accepts `software: "ember-server"`;
  `login_with_nookara`, `register_with_nookara` and `import_from_nookara` use the new `nookara` routes and fall
  back to the old `velora` ones on a 404; `issuer()` reads discovery `nookara` (then `velora`); signing takes
  `nookara_id` (then `velora_id`); new `uses_nookara_accounts`. 130 more generated instance methods
  (the v2 routes plus server profiles, moderation, timeouts, commands, limits, wake and more that were missing).
- Channel permission overwrites (PROTOCOL 6.5): `channel_overwrites`, `set_channel_overwrite`, `remove_channel_overwrite`,
  `replace_channel_overwrites`, `sync_channel_overwrites`, the `category_*` versions, `effective_permissions`,
  `permission_table`, `set_role_permissions` on `Instance` / `Homeserver`; `channel_permission_names`, `role_permission_names`,
  `permission_bits`, `base_permissions`, `channel_permissions`, `can_view_channel`, `effective_channel_permissions`;
  the permission table gains the channel bits (`ADD_REACTIONS` ... `USE_SOUNDBOARD`) and the nickname / profile bits.
- `Ember.communities()` items gain `communities` (every server joined on that homeserver).
- `Ember` signs in to a homeserver that hosts only its own accounts with the cross-homeserver sign-in (as the Nookara
  account, or `home=` a signed-in `Homeserver`) before reporting `local_accounts`; `Homeserver.sign_in_from(home)`,
  `accepts_remote`.
- Deprecated: `hosting_plans`, `create_hosting_server`, `buy_hosting_weeks`, `set_hosting_plan` (Nookara hosting
  is retired; they warn and still call the old routes).

## Changes in 0.9.8

Bot DMs (Nookara 2026-11): people can DM bots and bots can DM people. A DM with a bot is **never encrypted** (bots cannot hold keys): plain text, from any client, no `EncryptedDMs` setup.

```python
from nookara import BotClient, Client, DMRefused, is_dm_event
import asyncio, os

# a person's client: plain text to a bot (a person still needs EncryptedDMs)
Client(os.environ["NOOKARA_TOKEN"]).send_dm("some_bot", "hello")

# a bot: open a DM, send, read, edit, delete, typing
bot = BotClient(os.environ["NOOKARA_BOT_TOKEN"])
try:
    dm = bot.open_dm(username="alice")                 # or open_dm(user_id=12)
except DMRefused as refused:
    print(refused.error, refused.detail)               # bot_no_shared_server, dm_privacy, bot_dms_off, cannot_dm_bot, user_blocked
else:
    sent = bot.send_dm_message(dm["id"], "Your order is ready.", reply_to=None)
    bot.dm_typing(dm["id"])
    bot.edit_dm_message(dm["id"], sent["id"], "Your order is ready!")
    print(bot.dm_history(dm["id"], limit=10))          # newest first
    bot.delete_dm_message(dm["id"], sent["id"])

# the bot gateway on Nookara (wss://nookara.cc/chat/gateway): DMs arrive as MESSAGE_CREATE / UPDATE / DELETE with no guild_id
async def main():
    async with bot.gateway() as gateway:
        async for event in gateway:
            if event["type"] == "MESSAGE_CREATE" and is_dm_event(event):     # same as event["dm"]
                data = event["data"]
                if data["author"]["id"] != gateway.user["id"]:               # your own messages come back too
                    bot.send_dm_message(data["channel_id"], "You said: " + data["content"])
asyncio.run(main())
```

`Client.send_dm(username, message, reply_to=None)` sends plain text to a bot (sending to a person still raises `RuntimeError`: use `EncryptedDMs`). `Client.bot_account(id)` is `GET /chat/bots/by-id/:id`. The DM channel id is `1000000000000` + the person's user id (`dm_channel_id(user_id)`, `dm_user_id(channel_id)`), so you can answer someone without `open_dm`.

Rules: a bot never DMs another bot, never when its owner is 13-15, may always answer someone who wrote to it first, and otherwise needs a shared Ember server plus the person's "who can DM me" set to everyone or servers. Blocks apply both ways. Limits: 30 DM messages a minute, 20 new conversations an hour, 100 a day (`APIError` 429 with `retry_after`). A refused DM is `DMRefused` (403 code 50007, `error` one of `DM_REFUSALS`, `detail` a sentence). No file attachments in bot DMs yet (`dm_attachments`). Sending an `enc` envelope to a bot is refused with `bot_no_e2ee`.

`BotGateway` takes an optional `path=` and its events carry a `dm` flag.

## Changes in 0.9.7

Display names (Nookara 2026-11): people can pick a name that shows instead of their username. The username stays their handle (mentions, links, sign-in). Profiles (`lookup`, `lookup_many`), `/account/me`'s `account`, live `user_update` events and Ember server members / authors carry `display_name` (None on Nookara when they have none; Ember servers repeat the username then).

```python
import nookara

me = nookara.Client(token)
me.set_display_name("Nat ✿")       # 1-32 characters; None / "" clears it
print(me.display_name())            # "Nat ✿"
p = me.lookup("ikelene")
print(nookara.shown_name(p))        # display name, else the username
me.clear_display_name()
```

Refusals come back as `APIError` with `display_name_too_long`, `display_name_bad_characters`, `display_name_at`, `display_name_reserved` (reads as Nookara, the system or staff) or `display_name_impersonation` (a staff member's name).
## Changes in 0.9.6

Desktop and phone apps can sign in through their own app link (Nookara 2026-11): add a link like `myapp://signed-in` under My Account > Apps > Desktop app links, register that scheme with the system, then:

```python
import webbrowser, nookara

pending = nookara.start_app_link_login("app_...", "myapp://signed-in")
webbrowser.open(pending.url)
# ...later, when the system opens your app with myapp://signed-in?nookara_code=...&nookara_grant=...&state=...
token, scopes = pending.finish(link_your_app_was_opened_with)
# or, if the link didn't open: pending.finish(grant=code_the_person_pasted)
```

It uses PKCE (`code_challenge` on `POST /auth/ext-code`, `code_verifier` on `POST /auth/ext-code/exchange`), so another program that catches the link gets nothing. `login_app()` now sends PKCE too, which makes its token a desktop one: it works from your program with no Origin header (from a web page, still only on the App's sites).

## Changes in 0.9.5

Three new App scopes (they sit above the old 16 bits, so only a registered App's token can hold them):

| Scope | Bit | What it opens |
|---|---|---|
| `NOTIFY_SEND` (Send Notifications) | 262144 | `send_notification(title, body=None, link=None)`, `POST /account/notifications/send` |
| `NOTIFY_READ` (Read Notifications) | 524288 | `notifications()`, `unread_notifications()`, `mark_notifications_read()`, `delete_notification()` and the older `/notifications` routes |
| `BLOCKS_READ` (View Blocked People) | 1048576 | `blocked_people()`, `GET /account/blocks` |
| `BLOCKS_MANAGE` (Block and Unblock, includes View) | 2097152 | `block(username)`, `unblock(username)` |

An App token now needs these for notifications and blocks; Friends no longer reaches blocks for Apps. `SCOPES` also lists `FILES_READ` and `FILES_WRITE`.

## Changes in 0.9.12

Mentions are Discord's format now. In Ember message text `<@id>` pings a person, `<#cid>` is a channel, `<@&rid>` a role and `<:name:eid>` a custom emoji. A plain `@name` is only text and pings nobody (messages from before 2026-11-17 used `@name`). Ids: a Nookara account number (`<@42>`), or on an Ember server the member's id there (`<@v:42>` for a Nookara account, `<@l:3>` local, `<@b:7>` a bot). Bots on `/bot/v1` keep Discord's numeric ids; the server turns `<@id>` / `<#id>` into Ember's tokens and back.

```python
from nookara import mention, channel_mention, parse_mentions, plain_text, message_link, parse_message_link

server.send_message(cid, f"hi {mention(member)} see {channel_mention(rules)}")  # server = an Instance; dicts or ids
parse_mentions(msg["body"])["users"]                                   # ['v:42'] - who it pings
plain_text(msg["body"], users={"v:42": "nat"})                          # '@nat' instead of '<@v:42>'
link = message_link(sid, cid, msg["id"], instance=server.url)          # Ember shows it as a server > #channel pill
nookara.link_info(sid, cid)    # {server: {sid, name, icon}, channel: {cid, name} | None, joined}; Instance.link_info(cid) too
```

`emoji_info(eid)` also answers `{emoji, server: None, external: {platform, server}}` for an emoji a Discord / Fluxer bridge brought in (Ember keeps a copy when the server doesn't have it).

## Changes in 0.9.11

Ember server permission numbers (a role's `permissions`, your `server.perms`, a channel's allow / deny) to names and back. The table is generated from ember-server, and unknown bits come out as `BIT_<n>` so nothing is lost. Calculator and the full list: https://nookara.cc/docs/ember-permissions

```python
from nookara import ember_permission_names, ember_permission_mask, has_ember_permission

ember_permission_names(257)                  # ['SEND', 'ATTACH']
ember_permission_mask("SEND", "ATTACH")      # 257 (also takes a list, "send messages" or "Attach files")
has_ember_permission(server["perms"], "BAN") # ADMIN counts as everything
```

## Changes in 0.9.4

Personal emojis (needs Chat): emojis that belong to your Nookara account and work on every Ember server, in DMs and in group chats (25 for free accounts, 100 with Pro). `personal_emojis()` is `GET /chat/personal-emojis` and answers `{emojis: [{eid, name, animated, url, created_at}], max, pro_max}`. `add_personal_emoji(file, name=None)` uploads a PNG, JPG, GIF or WebP up to 2 MB and returns the emoji; `rename_personal_emoji(eid, name)` and `delete_personal_emoji(eid)` do what they say. In a message they are the same `<:name:eid>` or `<a:name:eid>` as server emojis. `emoji_info(eid)` (`GET /chat/emojis/:eid/info`) now also answers for personal emojis with `{emoji, server: None, personal: {owner: {username, pfp}}}`. Errors: `too_many_emojis`, `file_too_large` (413), `invalid_emoji`, `name_required`, `not_found` (404), `upload_suspended` (403).

Personal stickers (needs Chat): stickers that belong to your Nookara account and can be sent anywhere: Ember servers, DMs and group chats (10 for free accounts, 50 with Pro). `personal_stickers()` is `GET /chat/personal-stickers` and answers `{stickers: [{sid, name, animated, url, send, created_at}], max, pro_max}`. `add_personal_sticker(file, name=None)` uploads a PNG, JPG, GIF or WebP up to 4 MB (shrunk to fit 320 px, animated ones stay animated) and returns the sticker; `rename_personal_sticker(sid, name)` and `delete_personal_sticker(sid)` do what they say, and `personal_sticker_info(sid)` answers `{sticker, owner: {username, pfp}}`. A personal sticker is sent as a normal message whose whole text is its `send` value (`https://nookara.cc/uploads/stickers/<sid>.png#<name>`): `Client.personal_sticker_text(sticker)` gives it and `Client.parse_personal_sticker(text)` reads one back. Ember shows that message as a sticker; other apps show the picture. Errors: `too_many_stickers`, `file_too_large` (413), `invalid_sticker`, `images_only`, `name_required`, `not_found` (404), `upload_suspended` (403).

Clone locks (0.9.10): `lock_my_emojis(True)` turns on Lock my emojis and stickers (the chat setting `lock_emojis`): nobody else can clone your personal emojis and stickers to a server or add them to their own. An Ember server has the matching server setting `emojis.allow_cloning` (on by default). A copy is recognised by the file's SHA-256, so uploading an exact copy of a locked one fails with `clone_locked` (403) or `cloning_disabled` (403). When you copy someone else's picture, pass where it came from: `add_personal_emoji(file, name, source=url)` / `add_personal_sticker(file, name, source=url)`. `clone_check(file_bytes_or_sha256)` asks Nookara first (no sign-in needed) and answers `{locked, reason?}`; `personal_sticker_info(sid)` and the emoji info carry `locked` too.

Server stickers on Ember servers: `Instance.stickers()` lists the server's stickers (`{stickers: [{tid, name, animated, url}], max: 30}`), `all_stickers()` lists them for every server you are in, and with Manage server `add_sticker(file, name=None)` (PNG, GIF, WebP or APNG up to 512 KB), `rename_sticker(tid, name)` and `delete_sticker(tid)`. Send one with `send_sticker(cid, tid)` or `send_message(cid, '', sticker=tid)` (the instance gateway's `send_message` takes `sticker=` too); a sticker only works in channels of its own server (`unknown_sticker` otherwise). Messages carry `sticker: {tid, name, url, animated}`, or `{tid, name: None, url: None, animated: False, deleted: True}` after the sticker was deleted, and the server sends `chat_stickers_update {server, stickers}` when they change. Errors: `too_many_stickers`, `file_too_large` (413), `images_only`, `no_file`, `name_required`, `unknown_sticker`.

## Changes in 0.9.3

Who can see a channel (needs Chat): `channel_viewers(cid)` is `GET /chat/channels/:cid/viewers` and answers `{"all": True}` when nothing limits who sees the channel, or `{"all": False, "ids": [...]}` with the user ids of the server members who can (you must be able to see the channel yourself, else 404).

## Changes in 0.9.2

Ember Beta status (needs Chat): `ember_beta()` is `GET /chat/beta` and answers `{beta, membership, product}`; `beta` is true only with a live active or trialing Ember Beta membership. `refresh_ember_beta()` is `POST /chat/beta/refresh`, the same answer without the 30 second cache.

## Changes in 0.9.1

New routes for Ember's Inbox, each with a `Client` helper and a one-method-per-route name (all need Chat unless noted):

| Helper | Route |
|---|---|
| `inbox_mentions(before=, limit=)` | `GET /chat/inbox/mentions`: the last 30 days of messages in your servers that mention you, newest first, with `channel_name`, `server_name`, `server_icon` and `unread` |
| `saved_messages(before=, limit=)` | `GET /chat/saved`: `{saved, has_more}`; entries can be `missing` (original gone) or `hidden` (a DM without Read Instant Messages) |
| `save_message(kind, message_id)` / `save_message("group", snapshot=...)` | `POST /chat/saved`: returns the saved id. `kind` is `channel`, `dm` (needs Read Instant Messages) or `group`. At most 500 (`too_many_saved`) |
| `unsave_message(saved_id)` | `DELETE /chat/saved/:id` |
| `saved_ids(kind, ids)` | `POST /chat/saved/check`: `{message id: saved id}` |
| `translate(text, to="en", source=None)` | `POST /chat/translate`: `{text, from, to}`; 3000 characters, 40 a minute |
| `cancel_friend_request(username)` | `DELETE /friends/request/:id` (Manage Friends) after finding the id in `outgoing` of `GET /friends/requests`; `True` when a pending request was taken back |

```python
for item in nookara.saved_messages()["saved"]:
    print(item["kind"], item.get("message") or "gone")
sid = nookara.save_message("channel", 123456)
nookara.unsave_message(sid)
print(nookara.translate("Bonjour!", "en")["text"])
```

## Changes in 0.9.0

**Breaking:** the Velora and Bonfire names are removed from the API. Rename them as below; there are no
aliases. Wire formats, routes and error codes don't change.

| Before | Now |
|---|---|
| `import velora_api` (and `velora_api.client` and the other modules) | `import nookara` |
| `Bonfire`, `velora_api.bonfire` | `Ember`, `nookara.ember` |
| `BONFIRE_APP_MASK`, `BONFIRE_APP_SCOPES` | `EMBER_APP_MASK`, `EMBER_APP_SCOPES` |
| `Instance.login_with_velora`, `register_with_velora`, `import_from_velora` | `login_with_nookara`, `register_with_nookara`, `import_from_nookara` |
| `Client.bonfire_instances`, `set_bonfire_instances`, `sync_bonfire_instances`, `bonfire_default_instance`, `bonfire_default_joined`, `bonfire_instance_prefs`, `bonfire_profiles`, `bonfire_key`, `bonfire_user_keys`, `bonfire_jwks`, `bonfire_payout`, `bonfire_import_platforms`, `bonfire_import_guilds`, `bonfire_import_job`, `bonfire_directory`, `bonfire_session`, `bonfire_scopes`, `start_bonfire_import` | the same with `ember` in place of `bonfire` |
| `velora_url=` (`Instance`, `BotProgram`) | `nookara_url=` |
| `velora_client=` / `velora=` keywords (`login_with_nookara`, `enable_signing`, `verify_message`, `Ember`) | pass the client as the first argument |
| `Instance.velora_origin`, `Ember.velora` | `nookara_origin`, `Ember.nookara` |

- Installing 0.9.0 over an older version removes the `velora_api` folder, so old imports fail with `ModuleNotFoundError`.
- The one-method-per-route names still follow the URL, so routes under `/bonfire/...` keep names like `get_bonfire_instances`.
- New: `RealtimeClient(token, origin=...)`. Nookara's socket only takes an app's token with one of the app's authorized URLs as the Origin, so pass the `origin` that `login_app` gave you.
- Examples use `NOOKARA_TOKEN` and `NOOKARA_BOT_TOKEN`, and sign in with `login_app`.

## Changes in 0.6.1

- Fix `bad_signature` when sending signed messages after the move to Nookara: `enable_signing()` now signs with the issuer the instance announces (`/.well-known/bonfire` `velora.issuer`, falling back to `https://velora.ikelene.net`) instead of the base URL you logged in through. `Instance.issuer()` returns it, and `verify_message()` accepts the announced issuer first, then the other known Nookara origins.

## Changes in 0.6.0

- Velora is now Nookara: the default base URL is `https://nookara.cc` (and `wss://nookara.cc/` for realtime). `velora.ikelene.net` keeps working for now; pass `base_url=` / `url=` to keep using it. The import name `velora_api` is unchanged, and a thin `nookara` package re-exports it (`import nookara`).

## Changes in 0.5.10

- DM files no longer go to catbox.moe. `upload_dm_file(path, destination="temp" | "account")` uploads to Nookara's
  temporary storage (`POST /chat/media/temp`, links at `https://nookara.cc/t/<id>/<name>`, the expiry resets
  on every load) or to your account storage (`POST /chat/media/account`). `upload_destinations()` /
  `get_chat_media_destinations()` says what's available and how much account space is left.
  `post_chat_media_external()` still works and now uploads to temporary storage too.

## Changes in 0.5.9

- Realtime: Nookara sends `user_update {user, changed, previous_username?, v}` on the user socket whenever someone you can see
  changes their profile (picture, banner, colour, pronouns, bio, website, country, username). It arrives through
  `async for event in socket` like any other frame; patch cached copies by `user["id"]`. No API change.

## Changes in 0.5.8

- Bot aliases: `alias=` on `Instance.bot_send`, `Instance.bot_edit` (`alias=None` clears), `Instance.send_message`,
  `Instance.edit_message` and `InstanceGateway.send_message`, plus `make_alias(name, avatar_url=None)` which checks
  the limits. `bot_edit` now takes `content` as optional so an alias can be changed alone. Nothing else changed.

## Changes in 0.5.7

- Notifications: new generated methods for `/account/notifications` (list, unread count, read, unread, delete),
  `/account/notification-settings` (GET, PATCH) and the staff `POST /admin/notifications/send`, helpers
  `notifications()`, `unread_notifications()`, `mark_notifications_read()`, `mark_notifications_unread()`,
  `delete_notification()`, `notification_settings()`, `set_notification_settings()`, and
  `RealtimeClient.notification_events()` with `NOTIFICATION_EVENT_TYPES` (`notification_new`, `notifications_updated`).
- System DMs (`from_system` messages) are no longer created; those messages are notifications now.

## Changes in 0.5.1

- New `get_chat_media_limits()`: the real upload limits (`server_mb` for files sent in a conversation, `saved_mb` for files kept
  on your Nookara account). `get_chat_unfurl()` can now return `payment` cards for Nookara payment links. Nothing else changed.

## Changes in 0.5.0

- New `BotClient` (bot token) with bot payment helpers: `create_payment_request`,
  `get_payment_request`, `find_payment_request`, `list_payment_requests`, `cancel_payment_request`,
  `wait_for_payment`, `is_paid`, plus the `PaymentError` family. The four `/bot/payment-requests`
  routes are also generated methods (`post_bot_payment_requests`, ...).
- Docs for bot presence and staff test installs (`test: true`). No behaviour changes elsewhere.

## Changes in 0.4.0

- Scopes are only requested: `login(scopes=...)` sends them as an optional request, the new
  `scopes` module and `Client.granted_scopes()/has_scope()/require_scope()` report what the
  person allowed, and calls without a scope raise `ScopeError` (an `APIError` subclass).
- Instance scopes (`chat`, `voice`, `media`, `sign`) from the ticket: `Instance.scopes`,
  `has_scope()`, `sign="auto"`, early `ScopeError` for uploads.
- New: `Bonfire` (your saved servers), `BotProgram` (a bot on every instance it is
  installed on), `verify_message`, invites, join requests, media import, channel and role
  helpers, game/bridge/admin helpers, instance info and build, Nookara helpers for profiles,
  keys, JWKS, scopes, import jobs, default server and push preferences.
- 458 Nookara and 169 instance operations as named methods.
- Legacy `Client.servers()/server()/messages()/send_message()` warn that Nookara-hosted chat is read-only.

## Encrypted direct messages

DMs with people are end-to-end encrypted, so `Client.send_dm` sends plain text only to bots (DMs with bots are never encrypted). A client makes its own keys and asks the person to approve it in Ember:

```python
from velora_api import EncryptedDMs

dms = EncryptedDMs(client, key_file="nookara-dms.json")  # pip install "nookara[signing]"
if not dms.linked():
    code = dms.request_link()
    print("In Ember: Settings > Privacy > Approve a device, and enter", code)
    dms.wait_for_approval(code)
dms.send("alice", "Hello!")
for m in dms.messages("alice"):
    print(m["from"], dms.open(m))
```

Before linking, the Direct Messages permission only gets locked messages and who/when. `key_file` holds your private keys: protect it like a password. People can unlink your client any time. Someone aged 13-15 can't give this permission to other people's Apps.
