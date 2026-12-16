# Nookara for Node

```sh
npm install nookara
```

Needs Node 18 or newer. No dependencies.

```js
import { Client, scope_mask } from 'nookara';      // or: const { Client } = require('nookara');

const nookara = new Client(process.env.NOOKARA_TOKEN);
const me = await nookara.get_account_me();
```

Every route is one method, with the same name as the Python SDK. Path parameters go in the same object as `query`, `json`, `data` and `files`:

```js
await nookara.get_products_by_id({ id: 'prod_123' });
await nookara.post_friends_request({ json: { username: 'someone' } });
```

Bots use `new Client(token, { authScheme: 'Bot' })`. A registered App's token only works from its authorized web addresses, so pass `{ origin: 'https://your.app' }` when calling from a server.

## Taking payments

```js
// send someone to checkout. No credits permission needed
const { checkout_url } = await nookara.add_to_cart('prod_123');

// or, if they gave your App Transfer Credits: up to 100 credits a day per App per person
const { total } = await nookara.quote_directly([{ product_id: 'prod_123' }]);
await nookara.pay_directly([{ product_id: 'prod_123' }], total);
```

## Who can call what

Some routes only work for a website sign-in or one of Nookara's own apps, and the server refuses anything else. The comment on each method says so, and `ROUTES` has the details.

| In the comment | Who can call it |
|---|---|
| (nothing) | Follows the route's own auth and scopes, the normal case for your App |
| `[any]` | Any signed-in token: `add_to_cart`, `product_access` |
| `[app]` | An App with Transfer Credits: `quote_directly`, `pay_directly` |
| `[website]` | Website sign-in only: your Products, sales, purchases, reading the cart, paying at checkout, reports and claims, managing Apps |
| `[drive]` | Nookara Drive's own app only, or Nookara for Windows |
| `[forums]` | Nookara Forums' own app only, for anything that changes something. Reading needs no token |
| `[devices]` | Nookara for Windows or a website sign-in |

## Errors

`APIError` has `status`, `error`, `payload` and `retry_after`. `ScopeError` means the person didn't allow a permission, so ask them to sign in again. `TransportError` means the network failed, and a failed write may already have reached the server. Nothing is retried for you, and redirects are refused so a token can't follow one somewhere else.

## Homeservers

Ember runs on **homeservers**: a server with a domain, its own accounts (`alice@chat.example`) and many servers, each with an address `slug@domain` (`garden@nookara.cc`). Its discovery document (`/.well-known/ember`) says `protocol_version: 2`. Nookara accounts live on the nookara.cc homeserver.

```js
import { Homeserver, Client, parse_invite_link } from 'nookara';

const hs = await Homeserver.fromDomain('b.example');      // follows a delegating /.well-known/ember once

// sign in on the homeserver's own page: OAuth 2.0 authorization code + PKCE (S256)
const login = await hs.start_login('http://localhost:8765/auth/callback.html');
console.log('Open', login.url);
await hs.finish_login(login, callbackUrl);                  // the URL the browser came back to
save(hs.tokens);                                            // access token (1 hour) + refresh token (60 days)

const again = new Homeserver('https://b.example', { accessToken, refreshToken, onTokens: save });
// a 401 refreshes once. Refresh tokens rotate: each refresh spends the old one, so keep the new pair from onTokens
const { sid } = await again.resolve('cabin@b.example');
await again.join(sid);
```

- **Another homeserver's account:** `other.login_remote(hs)` gets a token from your home made for `other` and exchanges it there (a Nookara `Client` works as the home for a Nookara account). Wait `retry_after` after `429 homeserver_rate_limited`.
- **Whichever works:** `hs.sign_in_from(home)` uses a Nookara ticket where Nookara accounts sign in, else the cross-homeserver sign-in (b.test-style homeservers that host only their own accounts), and throws `error: 'local_accounts'` when neither is allowed.
- **Nookara accounts:** `hs.login_with_nookara(nookaraClient)` (needs Chat) uses `/api/v1/auth/nookara`, and the old `/api/v1/auth/velora` on older servers.
- **Addresses and invites:** `parse_address`, `format_address`, `invite_link(discovery, slug, code)` (`https://<domain>/i/<slug>/<code>`), `hs.invite(slug, code)` (what the link shows) and `parse_invite_link(url)` for every link form, old ones included.
- **Renamed fields:** user objects carry `nookara_id` next to `velora_id`, and a Nookara account's `kind` is `"velora"` or `"nookara"`: use `nookara_id(user)` and `is_nookara_account(user)`.
- **Account:** `logins()`, `link_login(id)`, `set_password()`, `remove_password()`, `payments()`, `link_payments()` (a Nookara account for payments only; buying a tier without one answers `402 nookara_link_required`), `tier(sid)`, `buy_tier(sid, tier)`, `server_limits(sid)` (with this month's voice minutes), `pushers()`, `add_pusher()`, `remove_pusher()`, `request_server()` where creating needs approval.
- **Admin:** `registration()`, `create_registration_invite()`, `approve_account()` / `reject_account()`, `admin_accounts()`, `admin_server_requests()`, `approve_server_request()`, `federation()` (`held` / `throttled`), `lift_hold(domain)`, `reports()`, `branding()`, `update_branding()`, `upload_branding()`, `preview_branding()`, `homeserver_limits()`, `all_servers()`, `set_admin_server_limits()`.

### Sign-in by code

For scripts, games and anything else with no redirect address. The person opens a page on their own homeserver, signs in there and says yes.

```js
const login = await hs.start_device_login('My game');
console.log('Open', login.url, '- it should show the code', login.code);
await hs.wait_device_login(login);                          // or poll_device_login(login) from your own loop
// a later run: new Homeserver('https://b.example', { refreshToken, clientId: 'device', onTokens: save })
```

Such a session chats, joins servers and edits profile fields, but cannot change the account, its keys or the homeserver (`403 own_clients_only`). `await hs.supports_device_login()` says whether a homeserver has it.

### Custom profile fields

Any key and value on your profile, kept by your homeserver. They work on a `Homeserver` and on Nookara's `Client` (changing them with a Nookara token needs Chat).

```js
await hs.set_profile_field('net.example.pet', { kind: 'fox', name: 'Mochi' }); // anything JSON can hold
await hs.profile_fields();                                  // yours: { key: value }
await hs.profile_fields('l:5@b.example');                   // someone's, also on another homeserver
await hs.profile_field('net.example.pet');                  // undefined when it is not there
await hs.delete_profile_field('net.example.pet');
```

Keys start with a small letter and hold small letters, digits, `_`, `.` and `-`. A profile holds 100 fields and 32 KiB together. Anyone who can see the profile can read them, so keep secrets out of them.

### Channel permission overwrites

Like Discord's: `{ type: 'role' | 'member', id, allow, deny }` on a channel or a category, `allow` / `deny` as a number or names (`send_messages`, `add_reactions`, `connect`, `manage_permissions`, ...).

```js
await hs.set_channel_overwrite(sid, cid, 'role', 'everyone', { deny: ['add_reactions'] });
await hs.set_channel_overwrite(sid, cid, 'member', 'l:5@b.example', { allow: ['add_reactions'] });
const { overwrites, perms_synced } = await hs.channel_overwrites(sid, cid);
await hs.effective_permissions(sid, cid, 'l:5@b.example');      // { view, post, allow, names, ... }
await hs.set_role_permissions(sid, rid, ['kick_members', 'send_messages']);
// work it out locally, in the server's order
effective_channel_permissions(server.roles, channel.permission_overwrites, { role_ids: member.roles, member_id: member.id });
```

Also `remove_channel_overwrite`, `replace_channel_overwrites`, `sync_channel_overwrites`, the `category_*` versions, `permission_table()`, `channel_permission_names`, `role_permission_names`, `permission_bits`, `base_permissions`, `channel_permissions`, `can_view_channel`, `CHANNEL_PERMISSION_NAMES` and `ROLE_PERMISSION_NAMES`. `EMBER_PERMISSIONS` has the new bits (`ADD_REACTIONS` ... `USE_SOUNDBOARD`).

`rename_category(sid, name, newName)` and `set_layout(sid, categories, { renames })` rename a category, which keeps its overwrites. Moving a channel to another category no longer syncs it (it keeps its own overwrites until `sync_channel_overwrites`). Events are typed (`EmberPermissionEvent`: `chat_perms_changed`, `chat_message_pinned`, `chat_rtc_tracks_closed`, `chat_rtc_left` with `reason: 'not_allowed'`); a reply `{ id, earlier: true }` (see `is_earlier_reply`) answers a message from before you could read the history. Error codes: `EMBER_PERMISSION_ERRORS` (`cannot_grant`, `no_voice_permission`, `track_kind_mismatch`, `missing_access`, `category_taken`, ...).

### Friends and end-to-end encrypted DMs

The same `social_*` methods work on a `Homeserver` and on Nookara's `Client` (`https://nookara.cc/api/v2`, for Nookara accounts): `social_friends()`, `social_add_friend('carol@b.example')`, `social_accept_friend(id)`, `social_remove_friend(id)`, `social_block(id)`, `social_profile(id)`, `social_keys(id)`, `social_dms()`, `social_start_dm(handles, { name, group })`, `social_add_dm_members(id, handles)`, `social_remove_dm_member()`, `social_rename_dm()`, `social_leave_dm()`, `social_read_dm()`, `social_rewrap()`, `social_report()`.

**DMs are end-to-end encrypted** (`nke1`): their messages are sealed envelopes your client makes and posts as `enc` on the DM's host, which refuses plain text. This package manages DMs and serves the key documents, but does not seal or open DM messages. A DM hosted elsewhere (`hosted_here: false`) is opened with `new Homeserver(dm.host_origin).login_remote(home)`.

`test/live-homeservers.mjs` runs these against a local devstack.

## Plugins and dynamic channels

A `dynamic` channel is drawn by a plugin: a program of yours that connects to the homeserver and says what the channel looks like, as plain data (never HTML). The same channel can be a page with inputs and buttons one moment and a chat the next, and nobody has to reload.

```js
import { EmberPlugin } from 'nookara'; // Node 22, or pass { WebSocket } from the ws package

const votes = { pizza: 0, soup: 0 };
const page = () => ({ mode: 'ui', body: [
  { type: 'heading', text: 'What do we eat?' },
  ...Object.entries(votes).map(([k, n]) => ({ type: 'button', id: `vote.${k}`, label: `${k}: ${n}` })),
] });
const plugin = new EmberPlugin('https://chat.example.com', {
  app: { id: 'lunch', name: 'Lunch', icon: 'coffee' }, name: 'Lunch votes', keyFile: 'lunch.pem', // keep the key file: a new key is a new plugin
  onChannel: ch => plugin.show(ch.cid, page()),
  async onAction(a) { votes[a.id.slice(5)]++; await plugin.show(a.channel.cid, page()); return { toast: 'Thanks!' }; },
});
await plugin.connect();
console.log('The code next to it in Ember:', plugin.tag);
```

In Ember, make a Dynamic channel and pick the plugin there (or give it a link code: `plugin.link(code)`).

- A chat: `show(cid, { mode: 'chat' })`, then `say(cid, 'hi', { name, avatar, color, badges })`, `say(cid, 'joined', { name, style: 'event', icon: 'log-in' })`, `edit_message`, `delete_message`. `onMessage` hears what people write.
- A page for one person: `show(cid, view, { user: a.user.id })`, or `{ view }` in the answer to an action. `{ errors: { input_id: 'text' } }` shows next to the inputs.
- `remember(cid, state)` keeps 8 KB with the channel (`channel.state`). `log('console', 'a line')` adds to a `log` part.
- A mistake in a view is a `PluginError` whose `path` says where (`view.body[2].id`).

Every part, input and limit: https://nookara.cc/guides/velora-api#plugins. The other side, on `Homeserver`: `dynamic_channel`, `press`, `press_message`, `plugins`, `connected_plugins`, `link_plugin`, `plugin_code`, `unlink_plugin`, `set_channel_plugin`, `plugin_audit`.

Bots can put the same parts under any message:

```js
const bot = new Homeserver('https://chat.example.com', { botToken });
await bot.bot_send(channelId, 'Pizza night!', { ui: [
  { type: 'radio', id: 'size', label: 'Size', required: true, options: ['small', 'large'] },
  { type: 'button', id: 'order', label: 'Order', style: 'primary' }] });
// the bot gateway sends INTERACTION_CREATE with data.ui = { id, value, values }. Answer within 3 seconds:
await bot.bot_answer(interaction, 6, { toast: 'Ordered!', reset: true });
```

## Polls and forums

```js
const { message } = await hs.send_poll(cid, 'What do we eat?', ['Pizza', 'Soup'], { multiple: false, anonymous: false, minutes: 1440 });
await hs.vote(message.id, [1]); // [] takes it back
await hs.poll_voters(message.id); await hs.end_poll(message.id);

const post = await hs.create_post(forumCid, 'The map stays grey', 'Since the update.'); // a post is a channel of its own
await hs.send_message(post.cid, 'Same here');
const { posts, more } = await hs.forum_posts(forumCid, { q: 'map' });
```

## Your status, with controls

An app can put buttons, sliders and the other dynamic UI parts under the status it sets. Only you see them, in Ember's panel at the bottom left, and presses come back to the app. The status lasts as long as the socket, so a dropped socket reconnects and puts it back.

```js
import { ActivitySocket } from 'nookara';

let paused = false;
const controls = () => [
  { type: 'button', id: 'toggle', label: paused ? 'Play' : 'Pause', icon: paused ? 'play' : 'pause', submit: false },
  { type: 'button', id: 'next', label: 'Skip', icon: 'skip-forward', submit: false },
];
const status = new ActivitySocket(token, { origin: 'https://my-app.example', onPress: ({ id }) => {
  if (id === 'toggle') { paused = !paused; show(); return paused ? 'Paused' : 'Playing'; }
  if (id === 'next') return { toast: 'Skipped' };
} });
const show = () => status.set({ name: 'Chime', type: 'listening', details: 'Song', state: 'Artist', paused, ui: controls() });
await status.connect();
show();
```

`onPress` gets `{ id, value, values }` and returns nothing, a toast, or `{ ok, toast, errors, reset }`. A status takes at most 40 parts and 16 KB, and no logs. Parts with a mistake come back through `on('problem')` as an `APIError` with `error: 'bad_view'` and a `path`. Setting a status needs the Show Activity or Chat permission. An app's token needs one of its authorized URLs as `origin`. Node before 22 passes `{ WebSocket }` from the ws package.

Over HTTP (`post_chat_presence_activity`) nobody hears presses, so there `ui` only takes buttons with a `url` or `copy`.

## Not in this package yet

The Python SDK also has sign-in helpers, the full user websocket and the bot gateway, message signing, encrypted DMs (Nookara's own) and the full Ember instance client. Here you bring a token you already have (or sign in to a homeserver with `start_login`), and apart from `EmberPlugin` and `ActivitySocket` this package covers REST only. Staff routes are left out.

Guide: https://nookara.cc/guides/node-sdk. Every route: https://nookara.cc/guides/velora-api

## Changes in 0.10.0

- `deviceSignIn({ appId, deviceName, onCode })` signs in a program that has no browser (a command line on a server) with a short code. It asks for a code, calls `onCode({ user_code, verification_uri, verification_uri_complete, expires_in, interval })` (without `onCode` it prints one), then polls until the person types the code at `https://nookara.cc/device` and approves. They see your App's normal permission screen with `deviceName` on it. It returns `{ token, scopes }`, and rejects with an `APIError` whose `error` is `access_denied` (they pressed Deny), `expired_token` (10 minutes) or `invalid_client` (not an App). The token works with no Origin, so `new Client(token)` is enough. Routes: `POST /auth/device/code`, `POST /auth/device/token`.

```js
import { deviceSignIn, Client } from 'nookara';

const { token } = await deviceSignIn({
  appId: 'app_...', deviceName: 'my-vps (Linux)',
  onCode: c => console.log(`Open ${c.verification_uri} and enter ${c.user_code}`),
});
const me = new Client(token);
```

## Changes in 0.9.0

- Ember server tags: `Homeserver.set_server_tag(sid, tag)` (Manage server, 1-6 letters / digits, needs a server icon, `null` removes it) and `Homeserver.wear_server_tag(sid)` (a member with a Nookara account shows it on their profile; leaving takes it off). Profiles, authors and `user_update` carry `server_tag: { id, sid, home, home_url, tag, icon_url }`. `Client.my_server_tag()`, `Client.clear_server_tag()`, `Client.server_tag_info(id)` (no sign-in): the card a tag opens, with `invite_url` only when anyone may join.

## Changes in 0.8.0

- Nookara Pro gifts: `buy_gift(weeks)` buys a gift of 1 to 520 weeks with credits (50 a week) and gives `{ gift, cost }`; send `gift.link` (`https://nookara.cc/gift/<code>`) to anyone. `my_gifts()` is your inventory (`status`: `active`, `redeemed`, `revoked`, `refunded`, and who redeemed it), `gift_info(code)` is what a link shows, `redeem_gift(code)` redeems one for yourself, adding the weeks on top of the Pro you have. `gift_price()` needs no sign-in. `gift_code(link)` pulls the code out of a link. Buying and redeeming only work with tokens from the website or Nookara's own apps (`own_clients_only` otherwise). Paying with money is coming later.

## Changes in 0.7.0

- Name looks: a username font (`name_font: { name, file }`, 24 to pick from) and a hover animation (`name_effect`) for everyone; a gradient accent (`color_gradient: { angle, stops }`, `color` stays its first colour) and a video background (`video_bg: { url, poster }`) with Nookara Pro. Without Pro the gradient and video aren't sent to anyone; `my_cosmetics()` still has them with `locked: true`.
- `cosmetics_catalog()`, `my_cosmetics()`, `set_cosmetics(changes)`, `set_name_font(name)`, `set_name_effect(effect)`, `set_color_gradient(stops, angle?)`, `upload_video_bg(file)`, `remove_video_bg()`.

## Changes in 0.6.0

- Evolving badges: account age, Pro streak and credits are one badge each whose level, name and icon change over time. Badge payloads keep `name`, `description` and `icon_url` and add `slug`; the evolving ones add `family`, `level`, `max_level` and `progress` (`{ current, next, unit, next_name }`, `null` at the top level). `badges_of(username)` reads someone's badges and `badge_levels()` lists every badge with the levels of the evolving ones. The old `years_*` and four credit badges are gone.
- What's new: `whats_new()` gives the changelog entries this account hasn't seen yet (newest first) and the badges that evolved since it last looked; `mark_whats_new_seen(ids?)` marks them seen on every device.

## Changes in 0.4.0

- `EmberPlugin`: draw dynamic channels on a homeserver.
- Bots: `bot_send`, `bot_edit`, `bot_answer`, with parts of dynamic UI under a message.
- Polls (`send_poll`, `vote`, `poll_voters`, `end_poll`), forums (`forum_posts`, `create_post`, `update_post`, `delete_post`) and using dynamic channels (`dynamic_channel`, `press`, ...).
- `ActivitySocket`: your status with controls only you see, and presses come back to `onPress`. New route `post_chat_presence_activity_action`.

## Changes in 0.3.0

- Custom profile fields on `Homeserver` and `Client`: `profile_fields`, `profile_field`, `set_profile_field`, `delete_profile_field`.
- Sign-in by code on `Homeserver`: `supports_device_login`, `start_device_login`, `poll_device_login`, `wait_device_login`.
- Games played outside Hyperfocus on `Client` (needs Chat): `played_games()`, `hide_played_game(id, hidden)`, `forget_played_game(id)`, `forget_played_games()`, `save_played_games(on)`. `games_of(username)` reads the ones someone shows and needs no sign-in.

## Changes in 0.2.0

Homeservers (Ember protocol v2). Nothing was removed.

- `Homeserver`: discovery (`fromDomain` follows a delegation; `/.well-known/bonfire` fallback), OAuth with PKCE (`start_login`, `finish_login`, `exchange_code`), `refresh()` with rotating refresh tokens and one automatic refresh on a 401, `revoke()`, password `login()`, `login_with_nookara()`, cross-homeserver sign-in (`remote_token`, `login_remote`, `sign_in_from`), servers by address (`resolve`, `join_address`, `invite`), account, payments, tiers, push, server requests and the admin API.
- `social_*` on `Homeserver` and `Client`: friends across homeservers, profiles, nke1 key documents, DMs (start, groups, add / remove members, rename, leave, read, rewrap) and DM reports.
- `Client`: `ember_discovery()`, `remote_token()`, `ember_payment_links()`, `remove_ember_payment_link()`, and route methods for Nookara's `/api/v2` social API, `/.well-known/ember`, the deny list, payment links and Sign in with Nookara (`post_oauth_token`, ...).
- Helpers: `parse_address`, `format_address`, `invite_link`, `parse_invite_link`, `nookara_id`, `is_nookara_account`, `pkce_pair`, `discover_homeserver`.
- Channel permission overwrites: channel and category overwrite methods, `sync_channel_overwrites`, `effective_permissions`, `permission_table`, `set_role_permissions`, and local resolution (`effective_channel_permissions`, `channel_permissions`, `base_permissions`, `can_view_channel`, `permission_bits`, `channel_permission_names`, `role_permission_names`); the permission table gains the new bits.

## Changes in 0.1.8

Mentions are Discord's format now, same as Python 0.9.12: `<@id>` pings a person, `<#cid>` is a channel, `<@&rid>` a role, `<:name:eid>` a custom emoji. A plain `@name` is only text and pings nobody. Ids: a Nookara account number (`<@42>`), or on an Ember server the member's id there (`<@v:42>`, `<@l:3>`, `<@b:7>`).

```js
import { mention, channel_mention, parse_mentions, plain_text, message_link, parse_message_link } from 'nookara';

`hi ${mention(member)} see ${channel_mention(rules)}`;     // '<@v:42> ... <#c0123456789>'
parse_mentions(body).users;                                 // who it pings
plain_text(body, { users: { 'v:42': 'nat' } });             // '@nat' instead of '<@v:42>'
message_link(sid, cid, messageId);                          // https://ember.nookara.cc/#/s/<sid>/<cid>/<id>, shown as a pill in Ember
await nookara.link_info(sid, cid);                          // { server, channel | null, joined }
```

## Changes in 0.1.7

Ember server permission numbers to names and back, same as Python 0.9.11. Unknown bits come out as `BIT_<n>`; a number past 2^53 comes back as a BigInt. Calculator and the full list: https://nookara.cc/docs/ember-permissions

```js
import { ember_permission_names, ember_permission_mask, has_ember_permission } from 'nookara';

ember_permission_names(257);                // ['SEND', 'ATTACH']
ember_permission_mask('SEND', 'ATTACH');    // 257
has_ember_permission(server.perms, 'KICK'); // ADMIN counts as everything
```

## Changes in 0.1.6

Clone locks. `lock_my_emojis(true)` turns on Lock my emojis and stickers (the chat setting `lock_emojis`): nobody else can clone your personal emojis and stickers to a server or add them to their own. Ember servers have the matching setting `emojis.allow_cloning`. An exact copy of a locked one is refused with `clone_locked` or `cloning_disabled` (403). Pass where a copied picture came from with `{ source }`, and ask first with `clone_check` (bytes or a SHA-256, no sign-in needed). Personal emojis are here too now, the same as Python.

```js
await me.lock_my_emojis(true);
console.log(await me.clone_check(fs.readFileSync('wave.png'))); // { locked: false }
await me.add_personal_emoji(['wave.png', bytes, 'image/png'], 'wave', { source: 'https://camp.example/uploads/emojis/e1.png' });
const { emojis } = await me.personal_emojis();
```

## Changes in 0.1.5

Personal stickers: stickers that belong to your Nookara account and can be sent anywhere (Ember servers, DMs, group chats). 10 for free accounts, 50 with Pro. A sticker is sent as a normal message whose whole text is its `send` link; Ember shows it as a sticker, other apps as a picture.

```js
import fs from 'node:fs';
import { Client, personal_sticker_text, parse_personal_sticker } from 'nookara';
const me = new Client(token);
const s = await me.add_personal_sticker(['wave.png', fs.readFileSync('wave.png'), 'image/png'], 'wave'); // too_many_stickers, file_too_large, invalid_sticker ...
const { stickers, max } = await me.personal_stickers();
const text = personal_sticker_text(s);   // https://nookara.cc/uploads/stickers/s....png#wave: send this as the whole message
console.log(parse_personal_sticker(text)); // { sid, name: 'wave', url, animated: false }
console.log(await me.personal_sticker_info(s.sid)); // { sticker, owner: { username, pfp } }
await me.rename_personal_sticker(s.sid, 'hi');
await me.delete_personal_sticker(s.sid);
```

The route list also caught up with the Python SDK 0.9.8 + 0.9.9 (bot DM routes and the personal sticker routes), so those are callable as route methods too.

## Changes in 0.1.4

Display names: people can pick a name shown instead of their username (mentions and links keep the username). Profiles, `/account/me`'s `account` and Ember members carry `display_name` (null on Nookara when unset).

```js
import { Client, shown_name } from 'nookara';
const me = new Client(token);
await me.set_display_name('Nat');   // null or '' clears it; refusals: APIError .error display_name_too_long, _bad_characters, _at, _reserved, _impersonation
console.log(await me.display_name()); // 'Nat'
console.log(shown_name(await me.get_account_lookup_by_username({ username: 'someone' })));
await me.clear_display_name();
```

## Changes in 0.1.3

- `startAppLinkLogin(appId, link)` signs in a desktop App through its app link (My Account > Apps > Desktop app links), with PKCE. Open `.url` in the browser; when the system opens your app with `myapp://signed-in?nookara_code=...&nookara_grant=...&state=...`, call `.finish(thatLink)` (or `.finish(null, { grant })` with the sign-in code the person pasted) for `{ token, scopes }`. The token works with no Origin from your program, so `new Client(token)` is enough.

## Changes in 0.1.2

- Three new App scopes in `SCOPES`: `NOTIFY_SEND` (262144), `NOTIFY_READ` (524288), `BLOCKS_READ` (1048576) and `BLOCKS_MANAGE` (2097152).
- `post_account_notifications_send` (`POST /account/notifications/send`, App tokens with Send Notifications). Notification and block routes list the scope an App token needs.

## Changes in 0.1.1

- Route descriptions say Ember instead of the old Bonfire name. Method names are unchanged: they follow the URL, so routes under `/bonfire/...` keep names like `get_bonfire_instances`.
- The README links the new Node guide.
