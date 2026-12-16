const BASE_URL = 'https://nookara.cc';
const VERSION = '__VERSION__';

export class APIError extends Error {
  constructor(status, payload, headers) {
    const isObj = payload && typeof payload === 'object';
    const code = isObj ? (payload.error ?? payload.message ?? 'api_error') : 'http_error';
    super(`Nookara API ${status}: ${/^[a-zA-Z0-9_ :.-]{1,100}$/.test(String(code)) ? code : 'api_error'}`);
    this.name = 'APIError';
    this.status = status;
    this.payload = payload;
    this.error = code;
    this.required_scope = isObj ? payload.required_scope ?? null : null;
    this.disabled_by_admin = isObj ? !!payload.disabled_by_admin : false;
    this.moved_to = isObj ? payload.moved_to ?? null : null;
    this.reason = isObj ? payload.reason ?? null : null;
    const value = isObj && payload.retry_after != null ? payload.retry_after : headers?.get?.('retry-after');
    const n = value == null ? NaN : Number(value);
    this.retry_after = Number.isFinite(n) ? Math.max(0, n) : null;
  }
}

export class ScopeError extends APIError {
  constructor(status, payload, headers) {
    super(status, payload, headers);
    this.name = 'ScopeError';
    const bit = this.required_scope;
    this.scope = typeof bit === 'number' ? Object.keys(SCOPES).find(k => SCOPES[k] === bit) ?? null : null;
  }
}

export class TransportError extends Error {
  constructor() {
    super('Nookara request failed; check connectivity before retrying writes');
    this.name = 'TransportError';
  }
}

function safePart(value) {
  const s = String(value);
  if (!s || s === '.' || s === '..') throw new TypeError('Path parameters cannot be empty or dot segments');
  return encodeURIComponent(s);
}

function multipart(data, files) {
  const form = new FormData();
  for (const [name, value] of Object.entries(data || {})) {
    if (value == null) continue;
    form.append(name, typeof value === 'object' ? JSON.stringify(value) : String(value));
  }
  for (const [name, value] of Object.entries(files || {})) {
    if (Array.isArray(value)) {
      const [filename, content, mime] = value;
      form.append(name, new Blob([content], { type: mime || 'application/octet-stream' }), filename);
    } else form.append(name, value, value.name || name);
  }
  return form;
}

export class Client {
  constructor(token = null, { baseUrl = BASE_URL, authScheme = 'Bearer', timeout = 30000, allowInsecure = false, origin = null, fetch: fetchFn = null } = {}) {
    let u;
    try { u = new URL(baseUrl); } catch { throw new TypeError('baseUrl must be an HTTP(S) origin'); }
    if (!['https:', 'http:'].includes(u.protocol) || u.username || u.password || u.search || u.hash) throw new TypeError('baseUrl must be an HTTP(S) origin without credentials or query');
    if (u.protocol !== 'https:' && !allowInsecure) throw new TypeError('HTTPS required; allowInsecure is for local tests only');
    if (!['Bearer', 'Bot'].includes(authScheme)) throw new TypeError('authScheme must be Bearer or Bot');
    if (token && /[\r\n]/.test(token)) throw new TypeError('Invalid token');
    Object.defineProperty(this, 'token', { value: token, enumerable: false, writable: true });
    this.baseUrl = baseUrl.replace(/\/+$/, '');
    this.authScheme = authScheme;
    this.timeout = timeout;
    this.origin = origin;
    Object.defineProperty(this, '_fetch', { value: fetchFn || globalThis.fetch, enumerable: false });
  }

  async request(method, path, { query, json, data, files, auth = true, raw = false } = {}) {
    if (!path.startsWith('/') || path.startsWith('//') || path.includes('\\') || path.includes('#')) throw new TypeError('Use an origin-relative API path');
    if (json !== undefined && (data !== undefined || files !== undefined)) throw new TypeError('Use json OR form fields');
    const params = new URLSearchParams();
    for (const [k, v] of Object.entries(query || {})) {
      if (v == null) continue;
      if (Array.isArray(v)) v.forEach(x => params.append(k, String(x))); else params.append(k, String(v));
    }
    const qs = params.toString();
    const url = this.baseUrl + path + (qs ? (path.includes('?') ? '&' : '?') + qs : '');
    const headers = { Accept: 'application/json', 'User-Agent': `nookara-node/${VERSION}` };
    if (auth && this.token) headers.Authorization = `${this.authScheme} ${this.token}`;
    if (this.origin) headers.Origin = this.origin;
    let body;
    if (json !== undefined) { body = JSON.stringify(json); headers['Content-Type'] = 'application/json'; }
    else if (files !== undefined) body = multipart(data, files);
    else if (data !== undefined) { body = new URLSearchParams(data).toString(); headers['Content-Type'] = 'application/x-www-form-urlencoded'; }
    let res, bytes;
    try {
      res = await this._fetch(url, { method: method.toUpperCase(), headers, body, redirect: 'manual', signal: AbortSignal.timeout(this.timeout) });
      bytes = new Uint8Array(await res.arrayBuffer());
    } catch { throw new TransportError(); }
    const text = () => new TextDecoder().decode(bytes);
    if (res.status >= 300) {
      let payload;
      try { payload = JSON.parse(text()); } catch { payload = { error: 'http_error' }; }
      if (res.status === 403 && payload && ['insufficient_scope', 'scope_disabled'].includes(payload.error)) throw new ScopeError(res.status, payload, res.headers);
      throw new APIError(res.status, payload, res.headers);
    }
    if (raw) return bytes;
    if (!bytes.length) return null;
    const type = res.headers.get('content-type') || '';
    if (type.includes('json')) return JSON.parse(text());
    if (type.startsWith('text/')) return text();
    return bytes;
  }

  call(operationId, args = {}) {
    const route = ROUTES[operationId];
    if (!route) throw new TypeError(`Unknown operation: ${operationId}`);
    const [method, template, authKind, params] = route;
    const { query, json, data, files, raw, ...pathParams } = args;
    const names = new Set(params.map(p => p[0]));
    for (const k of Object.keys(pathParams)) if (!names.has(k)) throw new TypeError(`Unknown path parameter: ${k}`);
    let path = template;
    for (const [name, optional] of params) {
      const value = pathParams[name];
      if (value == null) {
        if (!optional) throw new TypeError(`Missing path parameter: ${name}`);
        path = path.replace(`/:${name}?`, '');
      } else path = path.replace(`:${name}${optional ? '?' : ''}`, safePart(value));
    }
    if (this.token && (authKind === 'bearer' || authKind === 'bot') && this.authScheme !== (authKind === 'bot' ? 'Bot' : 'Bearer')) throw new TypeError(`This route requires ${authKind} authentication`);
    return this.request(method, path, { query, json, data, files, raw, auth: authKind === 'bearer' || authKind === 'bot' });
  }

  // display names (0.1.4): shown instead of the username; null / '' clears it. Refusals: APIError .error display_name_*
  set_display_name(name) { return this.request('PATCH', '/account/update', { json: { display_name: name || null } }); }
  clear_display_name() { return this.set_display_name(null); }
  async display_name() { const d = await this.request('GET', '/account/me'); return d?.account?.display_name || null; }

  // personal stickers (0.1.5): yours, sent anywhere as a message whose whole text is the sticker's `send` link
  personal_stickers() { return this.request('GET', '/chat/personal-stickers'); }
  add_personal_sticker(file, name, { source } = {}) { return this.request('POST', '/chat/personal-stickers', { data: uploadFields(name, source), files: { file } }).then(d => d.sticker); }
  rename_personal_sticker(sid, name) { return this.request('PATCH', `/chat/personal-stickers/${encodeURIComponent(sid)}`, { json: { name } }); }
  delete_personal_sticker(sid) { return this.request('DELETE', `/chat/personal-stickers/${encodeURIComponent(sid)}`); }
  personal_sticker_info(sid) { return this.request('GET', `/chat/personal-stickers/${encodeURIComponent(sid)}/info`); }
  // personal emojis (0.1.6, same as Python): yours, usable anywhere as <:name:eid>
  personal_emojis() { return this.request('GET', '/chat/personal-emojis'); }
  add_personal_emoji(file, name, { source } = {}) { return this.request('POST', '/chat/personal-emojis', { data: uploadFields(name, source), files: { file } }).then(d => d.emoji); }
  rename_personal_emoji(eid, name) { return this.request('PATCH', `/chat/personal-emojis/${encodeURIComponent(eid)}`, { json: { name } }); }
  delete_personal_emoji(eid) { return this.request('DELETE', `/chat/personal-emojis/${encodeURIComponent(eid)}`); }
  // link pills (0.1.8): what a link to a channel / message on a Nookara server is called ({ server, channel | null, joined })
  link_info(sid, cid) { return this.request('GET', `/chat/link-info/${encodeURIComponent(sid)}/${encodeURIComponent(String(cid).split('|').pop())}`); }
  // games played outside Hyperfocus (0.3.0), as Ember saved them from your activity (needs Chat)
  played_games() { return this.request('GET', '/chat/games'); }
  hide_played_game(id, hidden = true) { return this.request('PATCH', `/chat/games/${encodeURIComponent(id)}`, { json: { hidden: !!hidden } }); }
  async forget_played_game(id) {
    if (id == null || id === '') throw new TypeError('Pass a game id (forget_played_games() deletes them all)');
    return this.request('DELETE', `/chat/games/${encodeURIComponent(id)}`);
  }
  forget_played_games() { return this.request('DELETE', '/chat/games'); }
  save_played_games(on = true) { return this.request('PATCH', '/chat/settings', { json: { save_games: !!on } }); }
  // What's new + evolving badges (0.6.0)
  /** { entries: [{ id, date, title, markdown }] newest first, evolutions: [{ slug, family, max_level, from, to }] } */
  whats_new() { return this.request('GET', '/account/whats-new'); }
  async mark_whats_new_seen(ids = null) {
    if (ids == null) ids = ((await this.whats_new())?.entries || []).map(e => e.id);
    return this.request('POST', '/account/whats-new/seen', { json: { ids: [...ids] } });
  }
  // Nookara Pro gifts (0.8.0)
  /** { price_per_week, max_weeks, pay: { credits: true, money: 'coming_soon' } }. No sign-in needed */
  gift_price() { return this.request('GET', '/gifts/price', { auth: false }); }
  /** your gift inventory, newest first (the website and Nookara's own apps only) */
  async my_gifts() { return (await this.request('GET', '/gifts/mine'))?.gifts || []; }
  /** buy a gift of `weeks` weeks (1 to 520) with credits: { gift, cost }. Paying with money is not there yet */
  buy_gift(weeks) { return this.request('POST', '/gifts', { json: { weeks: Number(weeks), pay: 'credits' } }); }
  /** what a gift link shows; the code or the whole link. Works signed out too */
  gift_info(code) { return this.request('GET', `/gifts/${gift_code(code)}`, { auth: !!this.token }); }
  /** redeem it for yourself: the weeks go on top of the Pro you have. { redeemed, weeks, length, applied_to, pro_until } */
  redeem_gift(code) { return this.request('POST', `/gifts/${gift_code(code)}/redeem`); }
  // Ember server tags (0.9.0)
  /** the server tag on your profile: { server_tag: { id, sid, home, home_url, tag, icon_url } | null, hidden? }. Picking one: Homeserver.wear_server_tag(sid) */
  my_server_tag() { return this.request('GET', '/account/server-tag'); }
  /** stop showing a server tag on your profile */
  clear_server_tag() { return this.request('DELETE', '/account/server-tag'); }
  /** the card a tag opens (id = server_tag.id): name, description, banner_url, member_count, categories, joinable, invite_url (only when joinable)... No sign-in */
  async server_tag_info(id) { return (await this.request('GET', `/ember/server-tags/${encodeURIComponent(String(id))}`, { auth: false }))?.server; }
  async badges_of(username) { return (await this.request('GET', `/badges/user/${encodeURIComponent(username)}`))?.badges || []; }
  async badge_levels() { return (await this.request('GET', '/badges/all', { auth: false }))?.badges || []; }
  // name looks + video backgrounds (0.7.0)
  /** fonts [{ id, name, file, scale, weight }], effects, gradient + video_bg limits. No sign-in needed */
  cosmetics_catalog() { return this.request('GET', '/account/cosmetics/catalog', { auth: false }); }
  /** yours: { name_font, name_effect, color_gradient, video_bg, pro }; without Pro the gradient / video carry locked: true */
  my_cosmetics() { return this.request('GET', '/account/cosmetics'); }
  set_cosmetics(changes = {}) {
    const bad = Object.keys(changes).filter(k => !['name_font', 'name_effect', 'color_gradient'].includes(k));
    if (bad.length) throw new TypeError(`unknown cosmetics: ${bad.join(', ')}`);
    return this.request('PATCH', '/account/cosmetics', { json: changes });
  }
  set_name_font(name) { return this.set_cosmetics({ name_font: name ?? null }); }
  set_name_effect(effect) { return this.set_cosmetics({ name_effect: effect ?? null }); }
  set_color_gradient(stops, angle = 90) { return this.set_cosmetics({ color_gradient: stops == null ? null : { angle, stops: [...stops] } }); }
  upload_video_bg(file) { return this.request('POST', '/media/video-bg', { files: { file } }); }
  remove_video_bg() { return this.request('DELETE', '/media/video-bg'); }
  async games_of(username) { return (await this.request('GET', `/hyperfocus/profile/${encodeURIComponent(username)}`, { auth: false })).other_games || []; }
  // clone locks (0.1.6): Lock my emojis and stickers, and may a picture be copied?
  lock_my_emojis(on = true) { return this.request('PATCH', '/chat/settings', { json: { lock_emojis: !!on } }); }
  async clone_check(picture, velora_id) {
    const sha256 = typeof picture === 'string' ? picture : await sha256Hex(picture);
    return this.request('GET', '/chat/clone-check', { auth: false, query: { sha256, ...(velora_id != null ? { velora_id: String(velora_id) } : {}) } });
  }

  product(productId) { return this.request('GET', `/products/${encodeURIComponent(productId)}`).then(d => d.product); }
  products_of(username) { return this.request('GET', '/products', { query: { seller: username } }).then(d => d.products); }
  add_to_cart(productId, { plan, quantity } = {}) { return this.request('POST', '/cart/items', { json: { product_id: productId, ...(plan != null ? { plan } : {}), ...(quantity != null ? { quantity } : {}) } }); }
  add_payment_to_cart(to, amount, { note } = {}) { return this.request('POST', '/cart/items', { json: { to, amount, ...(note != null ? { note } : {}) } }); }
  product_access(productId) { return this.request('GET', `/products/${encodeURIComponent(productId)}/access`); }
  quote_directly(items) { return this.request('POST', '/checkout/direct/quote', { json: { items } }); }
  async pay_directly(items, expectedTotal, { idempotency_key } = {}) {
    const key = idempotency_key || (await import('node:crypto')).randomUUID();
    return this.request('POST', '/checkout/direct', { json: { items, expected_total: expectedTotal, idempotency_key: key } });
  }
}

for (const id of Object.keys(ROUTES)) {
  if (!Client.prototype[id]) Client.prototype[id] = function (args) { return this.call(id, args); };
}

// ── desktop App sign-in (app links, PKCE): startAppLinkLogin -> open .url -> .finish(link) ──
const b64url = buf => Buffer.from(buf).toString('base64').replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
export async function startAppLinkLogin(appId, link, { baseUrl = BASE_URL, allowInsecure = false, fetch: fetchFn = null } = {}) {
  if (!/^app_[0-9a-f]{20}$/.test(String(appId))) throw new TypeError('Use the app ID from My Account > Apps');
  const { createHash, randomBytes } = await import('node:crypto');
  const verifier = b64url(randomBytes(48));
  const challenge = b64url(createHash('sha256').update(verifier).digest());
  const state = b64url(randomBytes(24));
  const client = new Client(null, { baseUrl, allowInsecure, fetch: fetchFn });
  const { code } = await client.request('POST', '/auth/ext-code', { auth: false, json: { app_id: appId, redirect_uri: link, code_challenge: challenge, code_challenge_method: 'S256', state } });
  const url = `${baseUrl.replace(/\/+$/, '')}/login?code=${encodeURIComponent(code)}`;
  const params = l => { try { return new URL(String(l)).searchParams; } catch { return new URLSearchParams(); } };
  return {
    appId, link, code, state, url,
    /** is this app link the answer to this sign-in? */
    matches: l => { const q = params(l); return q.get('nookara_code') === code && q.get('state') === state; },
    /** finish(link) with the link your app was opened with, or finish(null, { grant }) with the sign-in code the person pasted -> { token, scopes } */
    async finish(l, { grant } = {}) {
      if (l != null) {
        const q = params(l);
        if (q.get('nookara_code') !== code || q.get('state') !== state) throw new Error('That app link belongs to a different sign-in');
        grant = q.get('nookara_grant');
      }
      grant = String(grant ?? '').trim();
      if (!/^[A-Za-z0-9_-]{16,128}$/.test(grant)) throw new TypeError('Pass the app link your app was opened with, or the sign-in code');
      const r = await client.request('POST', '/auth/ext-code/exchange', { auth: false, json: { code, grant, code_verifier: verifier } });
      return { token: r.token, scopes: r.scopes };
    },
  };
}

// ── device code sign-in: a program with no browser shows a short code, the person approves it at nookara.cc/device ──
export async function deviceSignIn({ appId, deviceName = null, onCode = null, timeout = null, signal = null, baseUrl = BASE_URL, allowInsecure = false, fetch: fetchFn = null, sleep = ms => new Promise(r => setTimeout(r, ms)) } = {}) {
  if (!/^app_[0-9a-f]{20}$/.test(String(appId))) throw new TypeError('Use the app ID from My Account > Apps');
  const client = new Client(null, { baseUrl, allowInsecure, fetch: fetchFn });
  const start = await client.request('POST', '/auth/device/code', { auth: false, json: { app_id: appId, ...(deviceName ? { device_name: String(deviceName).slice(0, 60) } : {}) } });
  const { device_code, user_code, verification_uri, verification_uri_complete, expires_in, interval: first } = start;
  const shown = { user_code, verification_uri, verification_uri_complete, expires_in, interval: first };
  if (onCode) await onCode(shown); else console.log(`Open ${verification_uri} and enter the code ${user_code}`);
  let interval = Math.max(1, Number(first) || 5);
  const deadline = Date.now() + Math.min(timeout != null ? timeout * 1000 : Infinity, (Number(expires_in) || 600) * 1000);
  for (;;) {
    if (signal?.aborted) throw new Error('Device sign-in was cancelled');
    if (Date.now() >= deadline) throw new Error('Nookara device sign-in was not approved in time');
    await sleep(interval * 1000);
    try {
      const r = await client.request('POST', '/auth/device/token', { auth: false, json: { device_code } });
      return { token: r.token, scopes: r.scopes };
    } catch (e) {
      if (e instanceof APIError && e.error === 'authorization_pending') continue;
      if (e instanceof APIError && e.error === 'slow_down') { interval += 5; continue; }
      throw e;
    }
  }
}

/** the name to show for a person: display_name when they have one, else username (profiles, /account/me's account, Ember members) */
export const shown_name = user => String(user?.display_name || '').trim() || user?.username || '';
// the code of a Nookara Pro gift, from https://nookara.cc/gift/<code>, https://ember.nookara.cc/gift/<code>, .../#/gift/<code> or the bare code
const GIFT_RE = /^(?:https:\/\/(?:www\.|ember\.)?nookara\.cc\/(?:gift\/|(?:chat)?#\/gift\/))?([A-Za-z0-9]{16})\/?$/;
export const gift_code = linkOrCode => {
  const m = GIFT_RE.exec(String(linkOrCode ?? '').trim());
  if (!m) throw new TypeError('not a Nookara Pro gift link or code');
  return m[1];
};
// multipart fields for an emoji/sticker upload: name, and from (where a copied picture came from: its clone lock is checked)
const uploadFields = (name, source) => ({ ...(name ? { name } : {}), ...(source ? { from: source } : {}) });
// SHA-256 (hex) of bytes: a Uint8Array / ArrayBuffer / Buffer / Blob
async function sha256Hex(data) {
  const buf = typeof Blob !== 'undefined' && data instanceof Blob ? await data.arrayBuffer() : data;
  const d = await globalThis.crypto.subtle.digest('SHA-256', buf);
  return [...new Uint8Array(d)].map(b => b.toString(16).padStart(2, '0')).join('');
}
// a personal sticker message: its picture link on Nookara (Ember's stickerLink.js and Python's parse_personal_sticker use the same pattern)
const STICKER_LINK = /^https:\/\/(?:(?:cdn\.)?nookara\.cc|velora\.ikelene\.net)\/uploads\/stickers\/(s[0-9a-f]{10})\.(png|gif)(?:#(\w{1,32}))?$/;
/** the message text that sends a personal sticker (send it as the whole message) */
export const personal_sticker_text = sticker => sticker?.send || `${sticker.url}#${sticker.name}`;
/** { sid, name, url, animated } when a message's whole text is a personal sticker, else null */
export const parse_personal_sticker = text => {
  const t = String(text ?? '').trim();
  const m = STICKER_LINK.exec(t);
  return m ? { sid: m[1], name: m[3] || 'sticker', url: t.split('#')[0], animated: m[2] === 'gif' } : null;
};
// Ember server permission numbers (0.1.7, same as Python): a role's permissions, your server.perms, a channel's allow / deny.
// Calculator and the full list: https://nookara.cc/docs/ember-permissions. The table is generated from ember-server's src/perms.js.
// gen:start
const EMBER_PERMISSIONS = Object.freeze({"SEND":1,"MANAGE_CHANNELS":2,"MANAGE_SERVER":4,"MANAGE_ROLES":8,"KICK":16,"BAN":32,"MANAGE_MESSAGES":64,"MENTION_EVERYONE":128,"ATTACH":256,"ADMIN":512,"VIEW":1024,"MANAGE_USERS":2048,"UNMARKED_ALIASES":4096,"CHANGE_NICKNAME":8192,"MANAGE_NICKNAMES":16384,"CUSTOMIZE_PROFILE":32768,"ADD_REACTIONS":65536,"EMBED_LINKS":131072,"READ_HISTORY":262144,"USE_EXTERNAL_EMOJIS":524288,"PIN_MESSAGES":1048576,"CONNECT":2097152,"SPEAK":4194304,"VIDEO":8388608,"STREAM":16777216,"USE_SOUNDBOARD":33554432});
const EMBER_PERMISSION_LABELS = Object.freeze({"SEND":"Send messages","MANAGE_CHANNELS":"Manage channels","MANAGE_SERVER":"Manage server","MANAGE_ROLES":"Manage roles","KICK":"Kick members","BAN":"Ban members","MANAGE_MESSAGES":"Manage messages","MENTION_EVERYONE":"Mention @everyone, @here and all roles","ATTACH":"Attach files","ADMIN":"Administrator","VIEW":"View channel","MANAGE_USERS":"Manage users","UNMARKED_ALIASES":"Use unmarked aliases","CHANGE_NICKNAME":"Change nickname","MANAGE_NICKNAMES":"Manage nicknames","CUSTOMIZE_PROFILE":"Customize server profile","ADD_REACTIONS":"Add reactions","EMBED_LINKS":"Embed links","READ_HISTORY":"Read message history","USE_EXTERNAL_EMOJIS":"Use external emojis","PIN_MESSAGES":"Pin messages","CONNECT":"Connect","SPEAK":"Speak","VIDEO":"Video","STREAM":"Stream","USE_SOUNDBOARD":"Use soundboard"});
const EMBER_ALL_PERMISSIONS = 67107839;
const EMBER_CHANNEL_PERMISSIONS = 67044811;
const EMBER_EVERYONE_DEFAULT = 66003201;
const EMBER_MEMBER_DEFAULT = 65994752;
const CHANNEL_PERMISSION_NAMES = Object.freeze({"view_channel":1024,"send_messages":1,"attach_files":256,"embed_links":131072,"add_reactions":65536,"mention_everyone":128,"manage_messages":64,"pin_messages":1048576,"read_message_history":262144,"use_external_emojis":524288,"connect":2097152,"speak":4194304,"video":8388608,"stream":16777216,"use_soundboard":33554432,"manage_channel":2,"manage_permissions":8});
const ROLE_PERMISSION_NAMES = Object.freeze({"administrator":512,"manage_server":4,"manage_channels":2,"manage_roles":8,"kick_members":16,"ban_members":32,"manage_users":2048,"unmarked_aliases":4096,"change_nickname":8192,"manage_nicknames":16384,"customize_profile":32768,"view_channel":1024,"send_messages":1,"attach_files":256,"embed_links":131072,"add_reactions":65536,"mention_everyone":128,"manage_messages":64,"pin_messages":1048576,"read_message_history":262144,"use_external_emojis":524288,"connect":2097152,"speak":4194304,"video":8388608,"stream":16777216,"use_soundboard":33554432});
// gen:end
const EMBER_ALIASES = { SEND_MESSAGES: 'SEND', KICK_MEMBERS: 'KICK', BAN_MEMBERS: 'BAN', ATTACH_FILES: 'ATTACH', ADMINISTRATOR: 'ADMIN', VIEW_CHANNEL: 'VIEW', UNMARKED_ALIAS: 'UNMARKED_ALIASES', READ_MESSAGE_HISTORY: 'READ_HISTORY', MANAGE_CHANNEL: 'MANAGE_CHANNELS', MANAGE_PERMISSIONS: 'MANAGE_ROLES' };
const EMBER_KNOWN = Object.values(EMBER_PERMISSIONS).reduce((m, b) => m | BigInt(b), 0n);
const emberBig = value => {
  if (typeof value === 'bigint') { if (value < 0n) throw new RangeError("Permissions can't be negative"); return value; }
  if (typeof value === 'number') { if (!Number.isSafeInteger(value) || value < 0) throw new RangeError(`Permissions must be a whole number, like 257: ${value}`); return BigInt(value); }
  const text = String(value ?? '').trim().replace(/_/g, '');
  if (text === '') return 0n;
  if (!/^(\d+|0x[0-9a-f]+|0b[01]+)$/i.test(text)) throw new RangeError(`Permissions must be a whole number, like 257: ${value}`);
  return BigInt(text.toLowerCase());
};
const emberOut = n => (n <= BigInt(Number.MAX_SAFE_INTEGER) ? Number(n) : n);
const emberBit = permission => {
  if (typeof permission === 'number' || typeof permission === 'bigint') {
    const b = BigInt(permission);
    if (b <= 0n || (b & (b - 1n))) throw new RangeError(`Not a single permission bit: ${permission}`);
    return b;
  }
  const text = String(permission).trim();
  let key = text.toUpperCase().replace(/[\s-]+/g, '_');
  key = EMBER_ALIASES[key] || key;
  if (key in EMBER_PERMISSIONS) return BigInt(EMBER_PERMISSIONS[key]);
  const byLabel = Object.keys(EMBER_PERMISSION_LABELS).find(k => EMBER_PERMISSION_LABELS[k].toLowerCase() === text.toLowerCase());
  if (byLabel) return BigInt(EMBER_PERMISSIONS[byLabel]);
  const extra = /^BIT_(\d{1,4})$/.exec(key);
  if (extra) return 1n << BigInt(extra[1]);
  throw new TypeError(`Unknown Ember permission: ${permission} (see https://nookara.cc/docs/ember-permissions)`);
};
/** names (or bits) -> the number: ember_permission_mask('SEND', 'ATTACH') === 257. An array works too. A number past 2^53 comes back as a BigInt. */
export const ember_permission_mask = (...permissions) => emberOut((permissions.length === 1 && Array.isArray(permissions[0]) ? permissions[0] : permissions).reduce((m, p) => m | emberBit(p), 0n));
/** the number (number, BigInt, or a string like '257' / '0x101') -> names, lowest bit first. Unknown bits come out as BIT_<n>. */
export const ember_permission_names = value => {
  const n = emberBig(value);
  const names = Object.keys(EMBER_PERMISSIONS).filter(k => (n & BigInt(EMBER_PERMISSIONS[k])) !== 0n);
  let rest = n & ~EMBER_KNOWN;
  for (let bit = 0; rest > 0n; bit++, rest >>= 1n) if (rest & 1n) names.push(`BIT_${bit}`);
  return names;
};
/** does this number allow the permission? ADMIN counts as every permission, like the server does. */
export const has_ember_permission = (value, permission) => {
  const n = emberBig(value), b = emberBit(permission);
  if ((n & BigInt(EMBER_PERMISSIONS.ADMIN)) && (b & EMBER_KNOWN)) return true;
  return (n & b) === b;
};
// ── channel permission overwrites (PROTOCOL 6.5, same as Python): names <-> bits and the server's resolution ──
const namesIn = (bits, table) => { const n = Number(emberBig(bits)); return Object.keys(table).filter(k => (n & table[k]) === table[k]); };
/** bits -> the channel names the API uses (allow_names): ['send_messages', 'add_reactions'] */
export const channel_permission_names = bits => namesIn(bits, CHANNEL_PERMISSION_NAMES);
/** bits -> a role's names (permission_names on a role) */
export const role_permission_names = bits => namesIn(bits, ROLE_PERMISSION_NAMES);
/** a number, or names ('send_messages', 'manage_permissions', 'SEND', 'Attach files') -> the number; null and [] are 0 */
export const permission_bits = value => {
  if (value == null) return 0;
  if (typeof value === 'number' || (typeof value === 'string' && /^\d+$/.test(value.trim()))) return Number(emberBig(value));
  let b = 0;
  for (const name of [].concat(value)) {
    const k = String(name).trim();
    b |= CHANNEL_PERMISSION_NAMES[k] ?? ROLE_PERMISSION_NAMES[k] ?? Number(emberBit(k));
  }
  return b;
};
const roleKey = r => String(r && typeof r === 'object' ? (r.rid ?? r.id) : r);
/** a member's server permissions: @everyone OR their roles; owner and Administrator get EMBER_ALL_PERMISSIONS */
export const base_permissions = (roles, roleIds = [], { is_owner = false, is_member = true } = {}) => {
  if (!is_member) return 0;
  if (is_owner) return EMBER_ALL_PERMISSIONS;
  const held = new Set([...roleIds].map(String));
  let p = 0;
  for (const r of roles) if (r.is_default || held.has(roleKey(r))) p |= permission_bits(r.permissions);
  return (p & EMBER_PERMISSIONS.ADMIN) ? EMBER_ALL_PERMISSIONS : p;
};
const owMaps = overwrites => {
  const roles = new Map(), members = new Map();
  if (overwrites instanceof Map) { for (const [k, v] of overwrites) roles.set(String(k), v); return { roles, members }; }
  if (Array.isArray(overwrites)) for (const o of overwrites) (o.type === 'member' ? members : roles).set(String(o.id ?? o.rid), o);
  else if (overwrites) for (const [k, v] of Object.entries(overwrites)) roles.set(String(k), v);
  return { roles, members };
};
/** one channel, in the server's order: @everyone overwrite, then the roles' (denies OR'd, then allows OR'd), then the member's own.
 *  overwrites: a Map / object of role id -> { allow, deny }, or the API's [{ type, id, allow, deny }] ('everyone' works);
 *  member: { allow, deny }, or a principal to look up in that list */
export const channel_permissions = (base, overwrites = null, { everyone_id = null, role_ids = [], member = null } = {}) => {
  if (base === EMBER_ALL_PERMISSIONS) return EMBER_ALL_PERMISSIONS | EMBER_PERMISSIONS.VIEW;
  const { roles, members } = owMaps(overwrites);
  const ad = o => [permission_bits(o.allow), permission_bits(o.deny)];
  let p = base | EMBER_PERMISSIONS.VIEW;
  const e = (everyone_id != null && roles.get(String(everyone_id))) || roles.get('everyone');
  if (e) { const [a, d] = ad(e); p = (p & ~d) | a; }
  let allow = 0, deny = 0;
  for (const rid of role_ids) { if (String(rid) === String(everyone_id)) continue; const o = roles.get(String(rid)); if (o) { const [a, d] = ad(o); allow |= a; deny |= d; } }
  p = (p & ~deny) | allow;
  const m = typeof member === 'string' ? members.get(member) : member;
  if (m) { const [a, d] = ad(m); p = (p & ~d) | a; }
  return p;
};
/** Administrator, server-level Manage channels (so they can fix it) or View channel there */
export const can_view_channel = (base, bits) => base === EMBER_ALL_PERMISSIONS || (base & (EMBER_PERMISSIONS.ADMIN | EMBER_PERMISSIONS.MANAGE_CHANNELS)) !== 0 || (bits & EMBER_PERMISSIONS.VIEW) !== 0;
/** what a member may do in a channel from the API's shapes (server roles, the channel's permission_overwrites), like the server's
 *  effective-permissions route: { allow (channel bits, 0 when hidden), names, view, bits, server, server_names } */
export const effective_channel_permissions = (roles, overwrites, { role_ids = [], member_id = null, is_owner = false } = {}) => {
  const everyone = roles.find(r => r.is_default);
  const base = base_permissions(roles, role_ids, { is_owner });
  const bits = channel_permissions(base, overwrites, { everyone_id: everyone ? roleKey(everyone) : null, role_ids, member: member_id });
  const view = can_view_channel(base, bits);
  const allow = view ? bits & EMBER_CHANNEL_PERMISSIONS : 0;
  return { allow, names: channel_permission_names(allow), view, bits, server: base, server_names: role_permission_names(base) };
};
/** gateway events about channel permissions: chat_perms_changed, chat_message_pinned { server, channel, id, pinned },
 *  chat_rtc_tracks_closed { room, tracks, reason }, chat_rtc_left { room, reason: 'not_allowed' } */
export const EMBER_PERMISSION_EVENTS = Object.freeze(['chat_perms_changed', 'chat_message_pinned', 'chat_rtc_tracks_closed', 'chat_rtc_left']);
/** error codes of the permission checks (APIError.error) */
export const EMBER_PERMISSION_ERRORS = Object.freeze(['not_a_channel_permission', 'invalid_permissions', 'invalid_overwrite_type', 'cannot_grant', 'role_too_high', 'member_too_high', 'owner_not_affected', 'would_lock_you_out', 'role_not_found', 'member_not_found', 'category_not_found', 'category_taken', 'category_required', 'no_category', 'no_external_emojis', 'no_voice_permission', 'track_kind_mismatch', 'missing_access']);
/** reply: { id, earlier: true } = it answers a message from before you could read the history (no text to quote) */
export const is_earlier_reply = message => !!(message && message.reply && message.reply.earlier);
// Mentions, channels and message links in Ember text (0.1.8, same as Python 0.9.12). Discord's format: <@id> pings a
// person, <#cid> is a channel, <@&rid> a role, <:name:eid> a custom emoji; a plain "@name" is only text and pings nobody.
// Ids: a Nookara account number (<@42>), or on an Ember server the member's id there (<@v:42>, <@l:3>, <@b:7>).
const USER_TOKEN = /<@!?((?:[vlb]:)?\d{1,20})>/g, CHANNEL_TOKEN = /<#(c[0-9a-f]{10})>/g, ROLE_TOKEN = /<@&(r[0-9a-f]{10})>/g;
const EMOJI_TOKEN = /<(a?):([A-Za-z0-9_]{1,32}):(e[0-9a-f]{10})>/g;
const EMBER_HOME_HOSTS = ['ember.nookara.cc', 'nookara.cc', 'www.nookara.cc', 'velora.ikelene.net'];
const userIdOf = user => {
  const id = String((user && typeof user === 'object' ? user.id : user) ?? '').trim();
  if (!/^(?:[vlb]:)?\d{1,20}$/.test(id)) throw new TypeError(`Not a user id (a number, or v:/l:/b: and a number on an Ember server): ${user}`);
  return id;
};
const bareId = x => String((x && typeof x === 'object' ? x.cid : x) ?? '').split('|').pop().trim();
const uniq = a => [...new Set(a)];
/** the text that pings someone: mention(42) === '<@42>', mention({ id: 'v:42' }) === '<@v:42>' */
export const mention = user => `<@${userIdOf(user)}>`;
/** the text that links a channel: channel_mention('c0123456789') === '<#c0123456789>' (a channel object works too) */
export const channel_mention = channel => { const cid = bareId(channel); if (!/^c[0-9a-f]{10}$/.test(cid)) throw new TypeError(`Not a channel id: ${channel}`); return `<#${cid}>`; };
/** the text that pings a role: <@&rid> */
export const role_mention = role => { const rid = String((role && typeof role === 'object' ? role.rid : role) ?? '').trim(); if (!/^r[0-9a-f]{10}$/.test(rid)) throw new TypeError(`Not a role id: ${role}`); return `<@&${rid}>`; };
/** what a message's text points at: { users, channels, roles, emojis: [{ name, eid, animated }], everyone, here }. Only tokens count. */
export const parse_mentions = text => {
  const t = String(text ?? '');
  const seen = new Set(), emojis = [];
  for (const m of t.matchAll(EMOJI_TOKEN)) if (!seen.has(m[3])) { seen.add(m[3]); emojis.push({ name: m[2], eid: m[3], animated: m[1] === 'a' }); }
  return {
    users: uniq([...t.matchAll(USER_TOKEN)].map(m => m[1])), channels: uniq([...t.matchAll(CHANNEL_TOKEN)].map(m => m[1])),
    roles: uniq([...t.matchAll(ROLE_TOKEN)].map(m => m[1])), emojis, everyone: /(^|\s)@everyone\b/.test(t), here: /(^|\s)@here\b/.test(t),
  };
};
/** does this text ping that person (a <@id> token)? */
export const mentions_user = (text, user) => parse_mentions(text).users.includes(userIdOf(user));
const lookupName = (table, key, field) => {
  const v = typeof table === 'function' ? table(key) : table instanceof Map ? table.get(key) : table?.[key];
  return v && typeof v === 'object' ? (v.display_name || v[field]) : v;
};
/** tokens -> names for showing / logging: <@42> -> @name, <#cid> -> #channel, <@&rid> -> @role, <:name:eid> -> :name:.
 *  users / channels / roles: an object or Map of id -> name (or { display_name, username, name }), or a function. */
export const plain_text = (text, { users, channels, roles } = {}) => String(text ?? '')
  .replace(USER_TOKEN, (_, id) => `@${lookupName(users, id, 'username') || 'unknown-user'}`)
  .replace(CHANNEL_TOKEN, (_, cid) => `#${lookupName(channels, cid, 'name') || 'unknown'}`)
  .replace(ROLE_TOKEN, (_, rid) => `@${lookupName(roles, rid, 'name') || 'role'}`)
  .replace(EMOJI_TOKEN, (_, a, name) => `:${name}:`);
/** a link to a channel or one message that Ember opens in place (and shows as a pill when pasted). instance = an Ember server's address. */
export const message_link = (sid, cid, messageId = null, { instance = null, base = 'https://ember.nookara.cc' } = {}) => {
  const s = bareId(sid), c = bareId(cid);
  if (!/^s[0-9a-f]{10}$/.test(s) || !/^c[0-9a-f]{10}$/.test(c)) throw new TypeError('sid is s and 10 hex, cid is c and 10 hex');
  const at = instance ? `#/i/${encodeURIComponent(String(instance).replace(/\/$/, ''))}` : '#';
  return `${base.replace(/\/$/, '')}/${at}/s/${s}/${c}${messageId != null ? `/${BigInt(messageId)}` : ''}`;
};
/** { instance, sid, cid, message_id } for a link to an Ember channel / message (instance null on Nookara), else null */
export const parse_message_link = url => {
  let u;
  try { u = new URL(String(url ?? '').trim()); } catch { return null; }
  if (!/^https?:$/.test(u.protocol) || !EMBER_HOME_HOSTS.includes(u.hostname.toLowerCase()) || !['/', '/chat', '/chat/'].includes(u.pathname)) return null;
  let parts = u.hash.split('/');
  if (parts[0] !== '#') return null;
  parts = parts.slice(1);
  let instance = null;
  if (parts[0] === 'i') {
    try { instance = decodeURIComponent(parts[1] || ''); } catch { return null; }
    if (!/^https?:\/\/[^/|]+$/.test(instance)) return null;
    parts = parts.slice(2);
  }
  const [a, sid, cid, mid] = parts;
  if (a !== 's' || !/^s[0-9a-f]{10}$/.test(sid || '') || !/^c[0-9a-f]{10}$/.test(cid || '')) return null;
  if (mid && !/^\d{1,20}$/.test(mid)) return null;
  return { instance, sid, cid, message_id: mid || null };
};
// ── Ember homeservers (0.2.0, same as Python 0.10.0) ──
// A homeserver (protocol_version 2 in /.well-known/ember) has a domain, its own accounts (alice@chat.example) and many
// servers, each with an address slug@domain. Sign-in happens on its own page (OAuth + PKCE); refresh tokens rotate.
const SLUG = /^[a-z0-9](?:[a-z0-9-]{1,30}[a-z0-9])$/;
const DOMAIN = /^(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*(?::\d{1,5})?$/;
const compact = o => Object.fromEntries(Object.entries(o).filter(([, v]) => v != null));
const seg = v => safePart(v);
const originOf = (url, allowInsecure) => {
  let u;
  try { u = new URL(String(url).includes('://') ? String(url) : `https://${url}`); } catch { throw new TypeError(`Not an address: ${url}`); }
  if (!['https:', 'http:'].includes(u.protocol) || u.username || u.password) throw new TypeError('Use an HTTP(S) address without credentials');
  if (u.protocol !== 'https:' && !allowInsecure) throw new TypeError('HTTPS required; allowInsecure is for local tests only');
  return u.origin;
};
/** the Nookara account id of a user object (nookara_id, or the old velora_id), or null */
export const nookara_id = user => { const v = user?.nookara_id ?? user?.velora_id; return v == null ? null : String(v); };
/** a Nookara account on an Ember server: kind "nookara" or the stored old value "velora" */
export const is_nookara_account = user => ['nookara', 'velora'].includes(user?.kind);
/** 'camp-fire@chat.example' -> ['camp-fire', 'chat.example'] (throws for anything else) */
export const parse_address = address => {
  const [slug, domain, extra] = String(address ?? '').trim().toLowerCase().split('@');
  if (extra !== undefined || !SLUG.test(slug || '') || slug.includes('--') || !DOMAIN.test(domain || '')) throw new TypeError(`Not a server address (slug@domain): ${address}`);
  return [slug, domain];
};
export const format_address = (slug, domain) => parse_address(`${slug}@${domain}`).join('@');
/** url_base (discovery invites.url_base, a discovery document, or an origin) + slug + '/' + code */
export const invite_link = (urlBase, slug, code) => {
  let base = typeof urlBase === 'object' && urlBase ? (urlBase.invites?.url_base || `https://${urlBase.homeserver?.domain}/i/`) : String(urlBase);
  if (!base.endsWith('/i/')) base = base.replace(/\/+$/, '') + (base.replace(/\/+$/, '').endsWith('/i') ? '/' : '/i/');
  if (!SLUG.test(String(slug)) || !/^[A-Za-z0-9_-]{1,64}$/.test(String(code))) throw new TypeError('Bad slug or invite code');
  return `${base}${slug}/${code}`;
};
/** every invite link form -> { origin, slug, code, address, instance } (missing parts null), else null */
export const parse_invite_link = url => {
  const text = String(url ?? '').trim();
  const out = (o = {}) => ({ origin: null, slug: null, code: null, address: null, instance: null, ...o });
  if (text.startsWith('web+ember:')) {
    const q = new URLSearchParams(text.split('?')[1] || '');
    try { const [slug, domain] = parse_address(q.get('address')); return out({ slug, code: q.get('code'), address: `${slug}@${domain}` }); } catch { return null; }
  }
  let u;
  try { u = new URL(text); } catch { return null; }
  if (!['https:', 'http:'].includes(u.protocol)) return null;
  const frag = decodeURIComponent(u.hash.slice(1));
  if (frag.startsWith('/i/')) {
    const rest = u.hash.slice(4).split('?')[0];
    const old = /^(.+)\/invite\/([A-Za-z0-9_-]{1,64})$/.exec(rest);
    if (old) { const inst = decodeURIComponent(old[1]); return out({ code: old[2], instance: inst.includes('://') ? inst : `https://${inst}` }); }
    const i = rest.lastIndexOf('/');
    try { const [slug, domain] = parse_address(decodeURIComponent(rest.slice(0, i))); return out({ slug, code: rest.slice(i + 1) || null, address: `${slug}@${domain}` }); } catch { return null; }
  }
  let m = /^\/i\/([a-z0-9-]{3,32})(?:\/([A-Za-z0-9_-]{1,64}))?\/?$/.exec(u.pathname);
  if (m) return out({ origin: u.origin, slug: m[1], code: m[2] || null, address: `${m[1]}@${u.hostname}` });
  m = /^\/invite\/([A-Za-z0-9_-]{1,64})\/?$/.exec(u.pathname);
  return m ? out({ code: m[1], instance: u.origin }) : null;
};
/** { verifier, challenge } for OAuth with PKCE S256 */
export async function pkce_pair() {
  const { createHash, randomBytes } = await import('node:crypto');
  const verifier = b64url(randomBytes(48));
  return { verifier, challenge: b64url(createHash('sha256').update(verifier).digest()) };
}
const wellKnown = async (origin, opts) => {
  const c = new Client(null, { baseUrl: origin, allowInsecure: opts.allowInsecure, fetch: opts.fetch, timeout: opts.timeout });
  let doc = null;
  try { doc = await c.request('GET', '/.well-known/ember', { auth: false }); } catch (e) { if (!(e instanceof APIError) || e.status !== 404) throw e; }
  if (!doc || (doc.software && !['ember-server', 'bonfire-server'].includes(doc.software)) || (!doc.software && typeof doc.homeserver !== 'string')) doc = await c.request('GET', '/.well-known/bonfire', { auth: false });
  return doc;
};
/** { origin, discovery } of a domain or URL, following one delegation ("homeserver": "<origin>") */
export async function discover_homeserver(domainOrUrl, { allowInsecure = false, fetch: fetchFn = null, timeout = 30000 } = {}) {
  let origin = originOf(domainOrUrl, allowInsecure);
  let doc = await wellKnown(origin, { allowInsecure, fetch: fetchFn, timeout });
  if (typeof doc?.homeserver === 'string') { origin = originOf(doc.homeserver, allowInsecure); doc = await wellKnown(origin, { allowInsecure, fetch: fetchFn, timeout }); }
  return { origin, discovery: doc };
}

// friends, profiles, keys, end-to-end encrypted DMs and reports: the same on a Homeserver and on Nookara's Client (/api/v2)
const SOCIAL = {
  social_lookup(handle) { return this.request('GET', '/api/v2/users/lookup', { query: { handle }, auth: false }); },
  social_friends() { return this.request('GET', '/api/v2/social/friends'); },
  social_add_friend(handle, { id, message } = {}) {
    if (!handle && !id) throw new TypeError('Pass a handle or { id }');
    return this.request('POST', '/api/v2/social/friends', { json: compact({ handle, id, message }) });
  },
  social_accept_friend(id) { return this.request('POST', `/api/v2/social/friends/${seg(id)}/accept`); },
  social_remove_friend(id) { return this.request('DELETE', `/api/v2/social/friends/${seg(id)}`); },
  social_block(id) { return this.request('POST', `/api/v2/social/blocks/${seg(id)}`); },
  social_unblock(id) { return this.request('DELETE', `/api/v2/social/blocks/${seg(id)}`); },
  social_profile(id) { return this.request('GET', `/api/v2/social/profile/${seg(id)}`); },
  // custom profile fields (0.3.0): no id = your own
  async profile_fields(id = null, { fresh = false } = {}) {
    const d = id == null ? await this.request('GET', '/api/v2/profile/fields') : await this.request('GET', `/api/v2/social/profile/${seg(id)}/fields`, { query: fresh ? { fresh: 1 } : undefined });
    return d.fields;
  },
  async profile_field(key, id = null) {
    try {
      return (await this.request('GET', id == null ? `/api/v2/profile/fields/${seg(key)}` : `/api/v2/social/profile/${seg(id)}/fields/${seg(key)}`)).value;
    } catch (e) { if (e instanceof APIError && e.error === 'field_not_found') return undefined; throw e; }
  },
  set_profile_field(key, value) {
    if (value === undefined) return Promise.reject(new TypeError('Pass a value (delete_profile_field removes one)'));
    return this.request('PUT', `/api/v2/profile/fields/${seg(key)}`, { json: { value } });
  },
  delete_profile_field(key) { return this.request('DELETE', `/api/v2/profile/fields/${seg(key)}`); },
  social_keys(id, { fresh = false } = {}) { return this.request('GET', `/api/v2/social/keys/${seg(id)}`, { query: fresh ? { fresh: 1 } : undefined }); },
  social_dms() { return this.request('GET', '/api/v2/social/dms'); },
  social_dm(id) { return this.request('GET', `/api/v2/social/dms/${seg(id)}`); },
  social_start_dm(members, { member_ids, name, group } = {}) {
    return this.request('POST', '/api/v2/social/dms', { json: compact({ members: [].concat(members), member_ids, name, group }) });
  },
  social_rename_dm(id, name) { return this.request('PATCH', `/api/v2/social/dms/${seg(id)}`, { json: { name } }); },
  social_add_dm_members(id, members, { member_ids } = {}) { return this.request('POST', `/api/v2/social/dms/${seg(id)}/members`, { json: compact({ members: [].concat(members), member_ids }) }); },
  social_remove_dm_member(id, member) { return this.request('DELETE', `/api/v2/social/dms/${seg(id)}/members/${seg(member)}`); },
  social_leave_dm(id) { return this.request('POST', `/api/v2/social/dms/${seg(id)}/leave`); },
  social_read_dm(id) { return this.request('POST', `/api/v2/social/dms/${seg(id)}/read`); },
  social_rewrap_list(id, member, kid) { return this.request('GET', `/api/v2/social/dms/${seg(id)}/rewrap`, { query: { member, kid } }); },
  social_rewrap(id, member, kid, wraps) { return this.request('POST', `/api/v2/social/dms/${seg(id)}/rewrap`, { json: { member, kid, wraps } }); },
  social_e2ee_me() { return this.request('GET', '/api/v2/social/e2ee/me'); },
  social_report(message, revealedKey, reason, { details, context } = {}) {
    return this.request('POST', '/api/v2/social/reports', { json: compact({ message, revealed_key: revealedKey, reason, details, context }) });
  },
};
for (const [k, fn] of Object.entries(SOCIAL)) Client.prototype[k] = fn;
Object.assign(Client.prototype, {
  /** /.well-known/ember for the nookara.cc domain: { homeserver: <origin>, protocol: 2, push_gateway, denylist, jwks_uri, social } */
  ember_discovery() { return this.request('GET', '/.well-known/ember', { auth: false }); },
  /** a cross-homeserver token for one sign-in at audience (needs Chat) */
  remote_token(audience) { return this.request('POST', '/api/v2/auth/remote-token', { json: { audience: originOf(audience, this.baseUrl.startsWith('http:')) } }); },
  ember_payment_links() { return this.request('GET', '/ember/payment-links').then(d => d.links); },
  remove_ember_payment_link(id) { return this.request('DELETE', `/ember/payment-links/${seg(id)}`); },
});

export class Homeserver {
  /** url: the homeserver's origin. accessToken works on every /api/v1 and /api/v2 route; with refreshToken a 401 refreshes once. */
  constructor(url, { accessToken = null, refreshToken = null, botToken = null, clientId = 'ember', onTokens = null, allowInsecure = false, timeout = 30000, fetch: fetchFn = null, discovery = null } = {}) {
    this.url = originOf(url, allowInsecure);
    this.allowInsecure = allowInsecure;
    this.clientId = clientId;
    this.onTokens = onTokens;
    this.info = discovery;
    this.account = null;
    this.user = null;
    this.expiresAt = null;
    Object.defineProperty(this, 'refreshToken', { value: refreshToken, enumerable: false, writable: true });
    Object.defineProperty(this, 'http', { value: new Client(botToken || accessToken, { baseUrl: this.url, authScheme: botToken ? 'Bot' : 'Bearer', allowInsecure, timeout, fetch: fetchFn }), enumerable: false });
  }
  /** the homeserver of a domain, following a delegating /.well-known/ember once */
  static async fromDomain(domain, options = {}) {
    const { origin, discovery } = await discover_homeserver(domain, options);
    return new Homeserver(origin, { ...options, discovery });
  }
  get accessToken() { return this.http.authScheme === 'Bearer' ? this.http.token : null; }
  /** { access_token, refresh_token, expires_at } to store (keep them secret) */
  get tokens() { return { access_token: this.accessToken, refresh_token: this.refreshToken, expires_at: this.expiresAt }; }

  async request(method, path, options = {}) {
    try { return await this.http.request(method, path, options); } catch (e) {
      if (!(e instanceof APIError) || e.status !== 401 || !this.refreshToken || path.startsWith('/api/v2/auth/') || options.auth === false) throw e;
    }
    await this.refresh();
    return this.http.request(method, path, options);
  }
  /** /.well-known/ember (or /.well-known/bonfire): protocol_version, homeserver, communities, login, invites, social... */
  async discover() {
    let doc = null;
    try { doc = await this.http.request('GET', '/.well-known/ember', { auth: false }); } catch (e) { if (!(e instanceof APIError) || e.status !== 404) throw e; }
    if (!doc || !['ember-server', 'bonfire-server'].includes(doc.software)) doc = await this.http.request('GET', '/.well-known/bonfire', { auth: false });
    if (!['ember-server', 'bonfire-server'].includes(doc?.software)) throw new TypeError('Not an Ember server');
    this.info = doc;
    return doc;
  }
  async discovered() { return this.info || this.discover(); }
  async protocol_version() { const d = await this.discovered(); return Number(d.protocol_version || d.protocol || 1); }
  async domain() { const d = await this.discovered(); return d.homeserver?.domain || new URL(this.url).hostname; }
  async address(slug) { return format_address(slug, await this.domain()); }
  async invite_link(slug, code) { return invite_link(await this.discovered(), slug, code); }

  // ── sign-in (PROTOCOL 4a) ──
  /** -> { url, state, verifier, redirect_uri }: open url in a browser, then finish_login(login, callbackUrl) */
  async start_login(redirectUri, { login_hint, prompt, state } = {}) {
    const { verifier, challenge } = await pkce_pair();
    state = state || (await pkce_pair()).verifier.slice(0, 32);
    const d = await this.discovered();
    const authorize = d.login?.authorize_url || `${this.url}/login`;
    const q = new URLSearchParams(compact({ response_type: 'code', client_id: this.clientId, redirect_uri: redirectUri, state, code_challenge: challenge, code_challenge_method: 'S256', login_hint, prompt }));
    return { url: `${authorize}${authorize.includes('?') ? '&' : '?'}${q}`, state, verifier, redirect_uri: redirectUri };
  }
  /** swap the callback URL's code (query or #/auth/callback?...) for tokens, after checking state */
  async finish_login(login, callbackUrl, { code } = {}) {
    if (!code) {
      const u = new URL(String(callbackUrl));
      const q = new URLSearchParams(u.search || (u.hash.includes('?') ? u.hash.slice(u.hash.indexOf('?')) : ''));
      if (q.get('state') !== login.state) throw new Error('The callback belongs to another sign-in (state does not match)');
      if (q.get('error')) throw new APIError(400, { error: q.get('error'), error_description: q.get('error_description') });
      code = q.get('code');
      if (!code) throw new Error('No code in the callback URL');
    }
    return this.exchange_code(code, login.verifier, login.redirect_uri);
  }
  async exchange_code(code, codeVerifier, redirectUri) {
    return this._take(await this.http.request('POST', '/api/v2/auth/token', { auth: false, json: { grant_type: 'authorization_code', client_id: this.clientId, code, code_verifier: codeVerifier, redirect_uri: redirectUri } }));
  }
  /** a new access token and a new refresh token (the old one is spent: refresh tokens rotate) */
  async refresh() {
    if (!this.refreshToken) throw new TypeError('No refresh token');
    if (this.clientId === 'device') return this._take(await this.http.request('POST', '/api/v2/auth/device/token', { auth: false, json: { grant_type: 'refresh_token', refresh_token: this.refreshToken } }));
    return this._take(await this.http.request('POST', '/api/v2/auth/token', { auth: false, json: { grant_type: 'refresh_token', client_id: this.clientId, refresh_token: this.refreshToken } }));
  }
  // sign-in by code (0.3.0, PROTOCOL 4a.1), for scripts, games and bots without a redirect address
  async supports_device_login() { return !!(await this.discovered()).login?.device_authorization_url; }
  /** -> { url, page, code, device_code, interval, expires_at }: show url (or page and code), then wait_device_login(login) */
  async start_device_login(clientName) {
    if (!(await this.supports_device_login())) throw new TypeError(`${this.url} has no sign-in by code; use start_login()`);
    const d = await this.http.request('POST', '/api/v2/auth/device', { auth: false, json: compact({ client_name: clientName }) });
    return { url: d.verification_uri_complete || d.verification_uri, page: d.verification_uri, code: d.user_code, device_code: d.device_code, interval: Math.max(1, Number(d.interval) || 5), expires_at: Date.now() + 1000 * (Number(d.expires_in) || 900) };
  }
  /** ask once: the tokens, or null while the person has not answered. Throws access_denied or expired_token */
  async poll_device_login(login) {
    let t;
    try {
      t = await this.http.request('POST', '/api/v2/auth/device/token', { auth: false, json: { grant_type: 'urn:ietf:params:oauth:grant-type:device_code', device_code: login.device_code } });
    } catch (e) {
      if (!(e instanceof APIError) || !['authorization_pending', 'slow_down'].includes(e.error)) throw e;
      if (e.error === 'slow_down') login.interval += 5;
      return null;
    }
    this.clientId = 'device';
    return this._take(t);
  }
  /** wait until the person said yes (15 minutes at most). A later run: new Homeserver(url, { refreshToken, clientId: 'device' }) */
  async wait_device_login(login, { signal } = {}) {
    for (;;) {
      signal?.throwIfAborted();
      await new Promise(r => setTimeout(r, login.interval * 1000));
      signal?.throwIfAborted();
      const t = await this.poll_device_login(login);
      if (t) return t;
      if (Date.now() > login.expires_at) throw new APIError(400, { error: 'expired_token', error_description: 'This sign-in took too long. Start again.' });
    }
  }
  async revoke(token = null) {
    const t = token || this.refreshToken || this.accessToken;
    try { return await this.http.request('POST', '/api/v2/auth/revoke', { auth: false, json: { token: t } }); } finally { if (!token) { this.http.token = null; this.refreshToken = null; } }
  }
  /** password sign-in (/api/v1/auth/login): a 30-day session, no refresh token */
  async login(username, password) {
    const r = await this.http.request('POST', '/api/v1/auth/login', { auth: false, json: { username, password } });
    this.http.token = r.session; this.user = r.user;
    return r;
  }
  /** a Nookara account signs in with a ticket (needs Chat): /api/v1/auth/nookara, or the old /api/v1/auth/velora */
  async login_with_nookara(nookara) {
    const { token } = await nookara.request('POST', '/bonfire/instance-token', { json: { instance: this.url } });
    let r;
    try { r = await this.http.request('POST', '/api/v1/auth/nookara', { auth: false, json: { token } }); } catch (e) {
      if (!(e instanceof APIError) || e.status !== 404) throw e;
      r = await this.http.request('POST', '/api/v1/auth/velora', { auth: false, json: { token } });
    }
    this.http.token = r.session; this.user = r.user;
    return r;
  }
  /** on your home: a cross-homeserver token for audience, good for one exchange */
  remote_token(audience) { return this.request('POST', '/api/v2/auth/remote-token', { json: { audience: originOf(audience, this.allowInsecure) } }); }
  /** sign in here as an account of another homeserver: home is a signed-in Homeserver, or Nookara's Client */
  async login_remote(home) {
    const { token } = await home.remote_token(this.url);
    return this._take(await this.http.request('POST', '/api/v2/auth/remote', { auth: false, json: { token } }));
  }
  _take(t) {
    if (!t?.access_token) throw new TypeError('Unexpected token response');
    this.http.token = t.access_token; this.http.authScheme = 'Bearer';
    this.refreshToken = t.refresh_token || this.refreshToken;
    this.account = t.account || this.account;
    this.expiresAt = Date.now() + 1000 * Number(t.expires_in || 3600);
    if (this.onTokens) this.onTokens({ ...t });
    return t;
  }

  /** Nookara accounts sign in here with a ticket (accounts_mode nookara / velora, or accounts.nookara_identity) */
  async uses_nookara_accounts() { const d = await this.discovered(); return ['nookara', 'velora'].includes(d.accounts_mode) || !!d.accounts?.nookara_identity; }
  /** accounts of other homeservers may sign in here */
  async accepts_remote() { const d = await this.discovered(); const m = d.accounts?.remote_accounts?.mode || d.federation?.accepts_remote; return !!m && m !== 'none'; }
  /** sign in with whatever home can prove: Nookara's Client uses a ticket where Nookara accounts sign in, else (and for a
   *  signed-in Homeserver) the cross-homeserver sign-in. Throws (error 'local_accounts') when this homeserver lets neither in */
  async sign_in_from(home) {
    if (home instanceof Client && await this.uses_nookara_accounts()) return this.login_with_nookara(home);
    if (!(await this.accepts_remote())) { const e = new Error(`${this.url} uses its own accounts and lets no other homeserver in; sign in with start_login()`); e.error = 'local_accounts'; throw e; }
    return this.login_remote(home);
  }

  // ── channel permission overwrites (PROTOCOL 6.5). allow / deny: a number or names; kind 'role' | 'member'; target a rid
  //    ('everyone' for @everyone) or a principal ──
  channel_overwrites(sid, cid) { return this.request('GET', `/api/v1/servers/${seg(sid)}/channels/${seg(cid)}/overwrites`); }
  set_channel_overwrite(sid, cid, kind, target, { allow = 0, deny = 0 } = {}) { return this.request('PUT', `/api/v1/servers/${seg(sid)}/channels/${seg(cid)}/overwrites/${seg(kind)}/${seg(target)}`, { json: { allow, deny } }); }
  remove_channel_overwrite(sid, cid, kind, target) { return this.request('DELETE', `/api/v1/servers/${seg(sid)}/channels/${seg(cid)}/overwrites/${seg(kind)}/${seg(target)}`); }
  replace_channel_overwrites(sid, cid, overwrites) { return this.request('PUT', `/api/v1/servers/${seg(sid)}/channels/${seg(cid)}/overwrites`, { json: { overwrites } }); }
  /** follow the category's overwrites again (the channel's own go) */
  sync_channel_overwrites(sid, cid) { return this.request('POST', `/api/v1/servers/${seg(sid)}/channels/${seg(cid)}/overwrites/sync`); }
  category_overwrites(sid, category) { return this.request('GET', `/api/v1/servers/${seg(sid)}/categories/${seg(category)}/overwrites`); }
  set_category_overwrite(sid, category, kind, target, { allow = 0, deny = 0 } = {}) { return this.request('PUT', `/api/v1/servers/${seg(sid)}/categories/${seg(category)}/overwrites/${seg(kind)}/${seg(target)}`, { json: { allow, deny } }); }
  remove_category_overwrite(sid, category, kind, target) { return this.request('DELETE', `/api/v1/servers/${seg(sid)}/categories/${seg(category)}/overwrites/${seg(kind)}/${seg(target)}`); }
  replace_category_overwrites(sid, category, overwrites) { return this.request('PUT', `/api/v1/servers/${seg(sid)}/categories/${seg(category)}/overwrites`, { json: { overwrites } }); }
  /** what a member (default: you) may do in a channel: { member, channel, view, post, allow, names, server, server_names } */
  async effective_permissions(sid, cid, principal = null) {
    principal = principal || this.user?.id || this.account?.id || (await this.me()).user.id;
    return this.request('GET', `/api/v1/servers/${seg(sid)}/channels/${seg(cid)}/permissions/${seg(principal)}`);
  }
  /** rename a category (it keeps its overwrites; its channels keep following it): { categories, channels }.
   *  409 category_taken, 404 category_not_found, 400 category_required */
  rename_category(sid, category, newName) { return this.request('PUT', `/api/v1/servers/${seg(sid)}/categories/${seg(category)}`, { json: { name: newName } }); }
  /** order categories and place channels; renames: { old: new }. A moved channel keeps its own overwrites and stops following */
  set_layout(sid, categories, { channels, renames } = {}) { return this.request('PUT', `/api/v1/servers/${seg(sid)}/layout`, { json: compact({ categories, channels, renames }) }); }
  /** GET /api/v1/permissions (no sign-in): { channel, role, channel_bits, all } */
  permission_table() { return this.request('GET', '/api/v1/permissions', { auth: false }); }
  /** a role's whole permission field from names or a number (full_permissions: true) */
  set_role_permissions(sid, rid, permissions) { return this.request('PATCH', `/api/v1/servers/${seg(sid)}/roles/${seg(rid)}`, { json: { permissions, full_permissions: true } }); }
  server(sid) { return this.request('GET', `/api/v1/servers/${seg(sid)}`); }

  // ── servers ──
  me() { return this.request('GET', '/api/v1/me'); }
  servers() { return this.request('GET', '/api/v1/servers').then(d => d.servers); }
  /** slug@domain (or a bare slug) -> { sid, slug, address } */
  resolve(address) { return this.request('GET', '/api/v1/servers/resolve', { query: { address }, auth: false }); }
  /** what an invite link shows (no sign-in): { server, code, url } */
  invite(slug, code) { return this.request('GET', code == null ? `/i/${seg(slug)}` : `/i/${seg(slug)}/${seg(code)}`, { auth: false }); }
  join(sid) { return this.request('POST', `/api/v1/servers/${seg(sid)}/join`); }
  join_invite(code) { return this.request('POST', `/api/v1/join/${seg(code)}`); }
  async join_address(address, { code } = {}) { const { sid } = await this.resolve(address); return code ? this.join_invite(code) : this.join(sid); }
  messages(cid, { before, after, limit = 50 } = {}) { return this.request('GET', `/api/v1/channels/${seg(cid)}/messages`, { query: { before, after, limit } }); }
  /** a message in a server channel. DMs take sealed envelopes ({ enc }) instead: they are end-to-end encrypted */
  send_message(cid, message, { reply_to, attachments, poll } = {}) { return this.request('POST', `/api/v1/channels/${seg(cid)}/messages`, { json: { message, reply_to: reply_to ?? null, attachments: attachments || [], ...(poll ? { poll } : {}) } }); }
  // ── polls (features.polls) ──
  /** 2 to 10 answers, open for 5 to 44640 minutes (minutes: null = until someone ends it) */
  send_poll(cid, question, answers, { multiple = false, anonymous = false, minutes = 1440, reply_to } = {}) { return this.send_message(cid, question, { reply_to, poll: { answers, multiple, anonymous, duration: minutes } }); }
  /** pick answers by their id, all of them at once; [] takes the vote back. Gives the poll */
  vote(messageId, answers) { return this.request('PUT', `/api/v1/messages/${seg(messageId)}/poll/vote`, { json: { answers: [].concat(answers) } }).then(d => d.poll); }
  poll_voters(messageId) { return this.request('GET', `/api/v1/messages/${seg(messageId)}/poll/voters`).then(d => d.answers); }
  end_poll(messageId) { return this.request('POST', `/api/v1/messages/${seg(messageId)}/poll/end`).then(d => d.poll); }
  // ── captchas (features.captcha, PROTOCOL 6.10): a bot asks people to prove they are human ──
  /** hand in the token Cap's widget gave (features.captcha says where its calls go). Gives the captcha */
  solve_captcha(messageId, token) { return this.request('POST', `/api/v1/messages/${seg(messageId)}/captcha`, { json: { token } }).then(d => d.captcha); }
  end_captcha(messageId) { return this.request('POST', `/api/v1/messages/${seg(messageId)}/captcha/end`).then(d => d.captcha); }
  captcha_users(messageId) { return this.request('GET', `/api/v1/messages/${seg(messageId)}/captcha/users`).then(d => d.users); }
  // ── forums (features.forums): a post is a channel of its own, so messages() and send_message() take its cid ──
  forum_posts(cid, { before, q, tag } = {}) { return this.request('GET', `/api/v1/channels/${seg(cid)}/posts`, { query: { before, q, tag } }); }
  /** a post starts with its first message: { cid, channel, message } */
  create_post(cid, name, message = '', { tags, attachments, sticker } = {}) { return this.request('POST', `/api/v1/channels/${seg(cid)}/posts`, { json: compact({ name, message, tags, attachments, sticker }) }); }
  /** name, tags (its author or a moderator), pinned, locked (a moderator) */
  update_post(cid, changes) { return this.request('PATCH', `/api/v1/channels/${seg(cid)}`, { json: changes }); }
  delete_post(cid) { return this.request('DELETE', `/api/v1/channels/${seg(cid)}`); }
  // ── dynamic channels and the plugins that draw them (features.dynamic_ui). To make a plugin: EmberPlugin ──
  dynamic_channel(cid) { return this.request('GET', `/api/v1/dynamic/channels/${seg(cid)}`); }
  /** press a button (or an item of a list, with its value); values: the inputs by id */
  press(cid, buttonId, { value = null, values = {} } = {}) { return this.request('POST', `/api/v1/dynamic/channels/${seg(cid)}/action`, { json: { id: buttonId, value, values } }); }
  /** the same for the parts under a bot's or a plugin's message (message.app.ui) */
  press_message(messageId, buttonId, { value = null, values = {} } = {}) { return this.request('POST', `/api/v1/dynamic/messages/${seg(messageId)}/action`, { json: { id: buttonId, value, values } }); }
  close_personal_view(cid) { return this.request('DELETE', `/api/v1/dynamic/channels/${seg(cid)}/personal`); }
  plugin_log(cid, logId, { before } = {}) { return this.request('GET', `/api/v1/dynamic/channels/${seg(cid)}/logs/${seg(logId)}`, { query: { before } }); }
  plugins(sid) { return this.request('GET', `/api/v1/plugins/servers/${seg(sid)}`).then(d => d.plugins); }
  /** connected plugins that belong to nobody yet: { plugins, total, pages, tag_match }. tag: the code in their console (the answer is tag_match) */
  connected_plugins(sid, { q, tag, page } = {}) { return this.request('GET', '/api/v1/plugins/connected', { query: { sid, q, tag, page } }); }
  link_plugin(sid, iid, { cid } = {}) { return this.request('POST', `/api/v1/plugins/connected/${seg(iid)}/link`, { json: compact({ sid, cid }) }); }
  /** a code for the plugin's own link(): { code, command, expires_at } */
  plugin_code(sid, { cid } = {}) { return this.request('POST', '/api/v1/plugins/claims', { json: compact({ sid, cid }) }); }
  unlink_plugin(sid, iid) { return this.request('DELETE', `/api/v1/plugins/servers/${seg(sid)}/${seg(iid)}`); }
  plugin_audit(sid, { before } = {}) { return this.request('GET', `/api/v1/plugins/servers/${seg(sid)}/audit`, { query: { before } }); }
  /** which plugin draws a dynamic channel (null: none) */
  set_channel_plugin(cid, iid) { return this.request('PATCH', `/api/v1/channels/${seg(cid)}`, { json: { config: { plugin: iid } } }); }
  // ── with a bot token ({ botToken }) ──
  /** fields: embeds, components, ui (parts of dynamic UI under it), poll (Discord's format), message_reference... */
  bot_send(channelId, content, fields = {}) { return this.request('POST', `/bot/v1/channels/${seg(channelId)}/messages`, { json: { content, ...fields } }); }
  /** a message with the captcha widget under it. user (a numeric id): only they can solve it, for 5 minutes unless minutes says
   *  (minutes: null = until bot_end_captcha). Solves come on the gateway as CAPTCHA_SOLVE, one that runs out as CAPTCHA_EXPIRE */
  bot_send_captcha(channelId, content = '', { user, minutes, ...fields } = {}) { return this.bot_send(channelId, content, { ...fields, captcha: { ...(user != null ? { user: String(user) } : {}), ...(minutes !== undefined ? { duration: minutes } : {}) } }); }
  bot_end_captcha(channelId, messageId) { return this.request('POST', `/bot/v1/channels/${seg(channelId)}/captchas/${seg(messageId)}/end`); }
  bot_captcha_users(channelId, messageId) { return this.request('GET', `/bot/v1/channels/${seg(channelId)}/captchas/${seg(messageId)}/users`).then(d => d.users); }
  /** ui: null takes the parts away */
  bot_edit(channelId, messageId, changes) { return this.request('PATCH', `/bot/v1/channels/${seg(channelId)}/messages/${seg(messageId)}`, { json: changes }); }
  /** answer an INTERACTION_CREATE within 3 seconds. kind: 4 writes a message, 6 nothing, 7 changes the message. For a button of dynamic UI data may
   *  also have toast, errors: { inputId: text }, ok: false and reset: true */
  bot_answer(interaction, kind = 6, data = {}) { return this.request('POST', `/bot/v1/interactions/${seg(interaction.id)}/${seg(interaction.token)}/callback`, { json: { type: kind, data }, auth: false }); }
  server_limits(sid) { return this.request('GET', `/api/v1/servers/${seg(sid)}/limits`); }
  /** Manage server: the server's tag, 1-6 letters / digits (capitals, at least one letter), null removes it. Needs a server icon. invalid_tag / tag_needs_icon / tag_revoked */
  set_server_tag(sid, tag) { return this.request('PATCH', `/api/v1/servers/${seg(sid)}`, { json: { tag: tag || null } }); }
  /** show this server's tag on your Nookara profile (a member with a Nookara account): { server_tag }. Leaving takes it off */
  wear_server_tag(sid) { return this.request('POST', `/api/v1/servers/${seg(sid)}/tag/wear`, { json: {} }); }
  tier(sid) { return this.request('GET', `/api/v2/servers/${seg(sid)}/tier`); }
  /** owner: { status: 'pending', pay_request }. 402 nookara_link_required { link_url }: link_payments() first */
  buy_tier(sid, tier) { return this.request('POST', `/api/v2/servers/${seg(sid)}/tier`, { json: { tier } }); }
  server_requests() { return this.request('GET', '/api/v2/server-requests'); }
  request_server(name, { slug, description, note } = {}) { return this.request('POST', '/api/v2/server-requests', { json: compact({ name, slug, description, note }) }); }
  cancel_server_request(id) { return this.request('DELETE', `/api/v2/server-requests/${seg(id)}`); }

  // ── the account ──
  logins() { return this.request('GET', '/api/v2/account/logins'); }
  link_login(methodId, { return_to } = {}) { return this.request('POST', `/login/link/${seg(methodId)}`, { json: compact({ return_to }) }); }
  unlink_login(methodId) { return this.request('DELETE', `/api/v2/account/logins/${seg(methodId)}`); }
  set_password(newPassword, { current_password } = {}) { return this.request('POST', '/api/v2/account/password', { json: compact({ new_password: newPassword, current_password }) }); }
  remove_password({ current_password } = {}) { return this.request('DELETE', '/api/v2/account/password', { json: compact({ current_password }) }); }
  payments() { return this.request('GET', '/api/v2/account/payments'); }
  link_payments({ return_to } = {}) { return this.request('POST', '/api/v2/account/payments/link', { json: compact({ return_to }) }); }
  unlink_payments() { return this.request('DELETE', '/api/v2/account/payments/link'); }
  pushers() { return this.request('GET', '/api/v2/pushers'); }
  add_pusher(appId, pushkey, { gateway_url, device_name, show_preview } = {}) { return this.request('POST', '/api/v2/pushers', { json: compact({ app_id: appId, pushkey, gateway_url, device_name, show_preview }) }); }
  remove_pusher(pushkey) { return this.request('DELETE', `/api/v2/pushers/${seg(pushkey)}`); }

  // ── admin (instance admins) ──
  admin_accounts() { return this.request('GET', '/api/v2/homeserver/accounts'); }
  update_admin_accounts(changes) { return this.request('PATCH', '/api/v2/homeserver/accounts', { json: changes }); }
  registration() { return this.request('GET', '/api/v2/homeserver/registration'); }
  create_registration_invite({ max_uses, expires_in_hours, note } = {}) { return this.request('POST', '/api/v2/homeserver/registration/invites', { json: compact({ max_uses, expires_in_hours, note }) }); }
  delete_registration_invite(code) { return this.request('DELETE', `/api/v2/homeserver/registration/invites/${seg(code)}`); }
  approve_account(id) { return this.request('POST', `/api/v2/homeserver/registration/pending/${seg(id)}/approve`); }
  reject_account(id) { return this.request('POST', `/api/v2/homeserver/registration/pending/${seg(id)}/reject`); }
  admin_server_requests(status) { return this.request('GET', '/api/v2/homeserver/server-requests', { query: compact({ status }) }); }
  approve_server_request(id, { name } = {}) { return this.request('POST', `/api/v2/homeserver/server-requests/${seg(id)}/approve`, { json: compact({ name }) }); }
  reject_server_request(id, { reason } = {}) { return this.request('POST', `/api/v2/homeserver/server-requests/${seg(id)}/reject`, { json: compact({ reason }) }); }
  federation() { return this.request('GET', '/api/v2/homeserver/federation'); }
  update_federation(changes) { return this.request('PATCH', '/api/v2/homeserver/federation', { json: changes }); }
  lift_hold(domain) { return this.request('DELETE', `/api/v2/homeserver/federation/holds/${seg(domain)}`); }
  rotate_signing_key() { return this.request('POST', '/api/v2/homeserver/federation/rotate-key'); }
  reports({ status, before, limit } = {}) { return this.request('GET', '/api/v2/homeserver/reports', { query: compact({ status, before, limit }) }); }
  update_report(id, { status, note } = {}) { return this.request('PATCH', `/api/v2/homeserver/reports/${seg(id)}`, { json: compact({ status, note }) }); }
  branding() { return this.request('GET', '/api/v2/homeserver/branding'); }
  update_branding(changes) { return this.request('PATCH', '/api/v2/homeserver/branding', { json: changes }); }
  reset_branding() { return this.request('DELETE', '/api/v2/homeserver/branding'); }
  upload_branding(kind, file) { return this.request('POST', '/api/v2/homeserver/branding/upload', { query: { kind }, files: { file } }); }
  preview_branding(branding, { page } = {}) { return this.request('POST', '/api/v2/homeserver/branding/preview', { json: compact({ branding, page }) }); }
  homeserver_limits() { return this.request('GET', '/api/v2/homeserver/limits'); }
  update_homeserver_limits({ defaults, tiers } = {}) { return this.request('PATCH', '/api/v2/homeserver/limits', { json: compact({ defaults, tiers }) }); }
  all_servers({ limit, before } = {}) { return this.request('GET', '/api/v2/homeserver/servers', { query: compact({ limit, before }) }); }
  admin_server_limits(sid) { return this.request('GET', `/api/v2/homeserver/servers/${seg(sid)}/limits`); }
  set_admin_server_limits(sid, { overrides, note } = {}) { return this.request('PATCH', `/api/v2/homeserver/servers/${seg(sid)}/limits`, { json: compact({ overrides, note }) }); }
}
for (const [k, fn] of Object.entries(SOCIAL)) Homeserver.prototype[k] = fn;
// ── Ember plugins (PROTOCOL 18) ──
export class PluginError extends Error {
  constructor(d) { super(d.message || d.code); this.name = 'PluginError'; this.code = d.code; this.path = d.path || null; }
}
const PLUGIN_FATAL = [4003, 4004, 4006, 4007, 4009]; // bad key, banned, replaced, version, app: trying again changes nothing
const PLUGIN_EVENTS = { message: 'message', 'message.edit': 'message_edit', 'message.delete': 'message_delete' };
/** a program that draws dynamic channels on a homeserver: one websocket, no open ports, no account. See the README */
export class EmberPlugin {
  constructor(url, { app, name, about, keyFile, icon, private: hidden = false, onChannel, onAction, onMessage, reconnect = true, allowInsecure = false, WebSocket: Socket } = {}) {
    this.url = originOf(url, allowInsecure);
    Object.assign(this, { app, name, about, icon, hidden, keyFile, reconnect, onChannel, onAction, onMessage, channels: new Map(), linked: null, iid: null, tag: null });
    for (const [k, value] of Object.entries({ Socket, key: null, spki: null, sock: null, calls: new Map(), fns: new Map(), n: 0, wait: 1000, stopped: false, ready: false, beat: null })) Object.defineProperty(this, k, { value, writable: true, enumerable: false });
  }
  on(event, fn) { this.fns.set(event, [...(this.fns.get(event) || []), fn]); return this; }
  emit(event, d) { for (const fn of this.fns.get(event) || []) this.run(fn, d); return this; }
  // a handler that fails is told about, and never ends the connection
  run(fn, d) { if (fn) new Promise(r => r(fn(d))).catch(e => this.problem(e)); }
  problem(e) { if (!this.fns.has('problem')) console.error('Ember plugin:', e.message); else for (const fn of this.fns.get('problem')) try { fn(e); } catch { /* its own problem */ } }
  async loadKey() {
    if (this.key) return;
    const crypto = await import('node:crypto'), fs = await import('node:fs');
    let pem = null;
    if (this.keyFile) try { pem = fs.readFileSync(this.keyFile); } catch (e) { if (e.code !== 'ENOENT') throw e; }
    this.key = pem ? crypto.createPrivateKey(pem) : crypto.generateKeyPairSync('ed25519').privateKey;
    if (!pem && this.keyFile) fs.writeFileSync(this.keyFile, this.key.export({ format: 'pem', type: 'pkcs8' }), { mode: 0o600, flag: 'wx' });
    this.spki = crypto.createPublicKey(this.key).export({ format: 'der', type: 'spki' });
    const h = crypto.createHash('sha256').update(this.spki).digest(), n = h.readUInt32BE(8) >>> 2;
    const t = [5, 4, 3, 2, 1, 0].map(i => '0123456789ABCDEFGHJKMNPQRSTVWXYZ'[(n >>> (i * 5)) & 31]).join('');
    this.iid = 'g' + h.toString('hex').slice(0, 16);
    this.tag = `${t.slice(0, 3)}-${t.slice(3)}`;
    this.sign = text => crypto.sign(null, Buffer.from(text), this.key).toString('base64');
    this.sha = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
  }
  /** resolves when the homeserver let it in; later drops reconnect by themselves */
  async connect() {
    await this.loadKey();
    const Socket = this.Socket || globalThis.WebSocket;
    if (!Socket) throw new TypeError('This Node has no WebSocket: use Node 22 or pass { WebSocket } from the ws package');
    this.stopped = false;
    return new Promise((resolve, reject) => {
      const sock = this.sock = new Socket(`${this.url.replace(/^http/, 'ws')}/plugin-gateway?v=2`);
      sock.onmessage = ev => { try { this.frame(JSON.parse(ev.data), resolve); } catch (e) { this.problem(e); } };
      sock.onerror = () => {};
      sock.onclose = ev => {
        clearInterval(this.beat);
        this.ready = false;
        for (const c of this.calls.values()) c.reject(new Error('The plugin is not connected'));
        this.calls.clear();
        this.emit('closed', { code: ev.code, reason: ev.reason });
        reject(Object.assign(new Error(`The homeserver closed the connection (${ev.code}${ev.reason ? ` ${ev.reason}` : ''})`), { code: ev.code }));
        if (!this.reconnect || this.stopped || PLUGIN_FATAL.includes(ev.code)) return;
        setTimeout(() => { if (!this.stopped) this.connect().catch(() => {}); }, this.wait * (0.75 + Math.random() / 4));
        this.wait = Math.min(this.wait * 2, 60000);
      };
    });
  }
  frame({ op, d = {}, id }, done) {
    const call = id === undefined ? null : this.calls.get(id);
    if (call) { this.calls.delete(id); if (op === 'error') call.reject(new PluginError(d)); else call.resolve(d); return; }
    if (op === 'hello') {
      this.send('identify', compact({ v: 2, key: this.spki.toString('base64'), sig: this.sign(`bonfire-gw-v1|${d.nonce}|${this.iid}`), app: this.app, name: this.name, about: this.about, listing: this.hidden ? 'private' : undefined, icon_sha256: this.icon ? this.sha(this.icon) : undefined }));
      this.every = d.heartbeat_ms;
    } else if (op === 'ready') {
      Object.assign(this, { ready: true, wait: 1000, linked: d.linked, channels: new Map(d.channels.map(c => [c.cid, c])) });
      this.beat = setInterval(() => this.send('heartbeat', {}), this.every);
      if (d.icon_needed && this.icon) this.send('icon', { png: Buffer.from(this.icon).toString('base64') });
      done(d);
      this.emit('ready', d);
      for (const c of this.channels.values()) { this.run(this.onChannel, c); this.emit('channel', c); }
    } else if (op === 'channel.attached') { this.channels.set(d.cid, d); this.run(this.onChannel, d); this.emit('channel', d); }
    else if (op === 'channel.updated') Object.assign(this.channels.get(d.cid) || {}, compact({ name: d.name, topic: d.topic }));
    else if (op === 'channel.detached') { this.channels.delete(d.channel); this.emit('detached', d); }
    else if (op === 'action') this.act({ ...d, channel: this.channels.get(d.channel) || { cid: d.channel } });
    else if (op in PLUGIN_EVENTS) { if (op === 'message') this.run(this.onMessage, d); this.emit(PLUGIN_EVENTS[op], d); }
    else if (op === 'linked' || op === 'unlinked') { this.linked = op === 'linked' ? d : null; this.emit(op, d); }
    else if (op === 'error') this.problem(new PluginError(d));
  }
  async act(action) {
    let a;
    try { a = (await this.onAction?.(action)) || {}; } catch (e) { this.problem(e); a = { ok: false, toast: 'Something went wrong in the plugin.' }; }
    this.send('action.result', { ok: !a.errors, ...a, req: action.req });
  }
  send(op, d, id) { if (this.sock?.readyState !== 1) return false; this.sock.send(JSON.stringify({ op, d, id })); return true; }
  /** any frame that gets an answer; a refusal is a PluginError */
  call(op, d) {
    const id = ++this.n;
    return new Promise((resolve, reject) => { this.calls.set(id, { resolve, reject }); if (!this.ready || !this.send(op, d, id)) { this.calls.delete(id); reject(new Error('The plugin is not connected')); } });
  }
  show(cid, view, { user } = {}) { return this.call('view.set', { channel: cid, view, user }); }
  remember(cid, state) { const c = this.channels.get(cid); if (c) c.state = state; return this.call('channel.state', { channel: cid, state }); }
  say(cid, text, { name, avatar, color, badges, ...fields } = {}) { return this.call('message.send', { ...fields, channel: cid, author: compact({ name: name || this.name, avatar, color, badges }), text }); }
  edit_message(id, changes) { return this.call('message.edit', { ...changes, id }); }
  delete_message(id) { return this.call('message.delete', { id }); }
  log(id, ...lines) { return this.call('log.append', { id, lines: lines.map(l => (typeof l === 'string' ? { text: l } : l)) }); }
  clear_log(id) { return this.call('log.clear', { id }); }
  link(code) { return this.call('link', { code }); }
  unlink() { return this.call('unlink', {}); }
  close() { this.stopped = true; this.send('offline', {}); try { this.sock?.close(1000); } catch { /* gone */ } }
}
// ── your status over Nookara's socket, with controls only you see (set_rich_presence { activity: { ui } }) ──
/** a status that lives as long as this socket; presses on its controls call onPress. See the README */
export class ActivitySocket {
  constructor(token, { url = 'wss://nookara.cc/', origin = null, onPress = null, reconnect = true, timeout = 30000, allowInsecure = false, WebSocket: Socket } = {}) {
    if (!/^wss:\/\//.test(url) && !(allowInsecure && /^ws:\/\//.test(url))) throw new TypeError('Use wss:// for a production websocket');
    Object.assign(this, { url, origin, onPress, reconnect, timeout, activity: null, auth: null });
    for (const [k, value] of Object.entries({ token, Socket, sock: null, fns: new Map(), wait: 1000, stopped: false })) Object.defineProperty(this, k, { value, writable: true, enumerable: false });
  }
  on(event, fn) { this.fns.set(event, [...(this.fns.get(event) || []), fn]); return this; }
  emit(event, d) { for (const fn of this.fns.get(event) || []) new Promise(r => r(fn(d))).catch(e => this.problem(e)); return this; }
  problem(e) { if (!this.fns.has('problem')) console.error('Nookara status:', e.message); else for (const fn of this.fns.get('problem')) try { fn(e); } catch { /* its own problem */ } }
  /** resolves on auth_success; a dropped socket reconnects and puts the status back by itself */
  connect() {
    const Socket = this.Socket || globalThis.WebSocket;
    if (!Socket) throw new TypeError('This Node has no WebSocket: use Node 22 or pass { WebSocket } from the ws package');
    this.stopped = false;
    return new Promise((resolve, reject) => {
      let settled = false;
      const fail = e => { if (!settled) { settled = true; clearTimeout(timer); reject(e); } };
      const sock = this.sock = new Socket(this.url, this.origin ? { headers: { Origin: this.origin } } : undefined);
      const timer = setTimeout(() => { fail(new Error('Nookara did not answer in time')); try { sock.close(); } catch { /* gone */ } }, this.timeout);
      sock.onopen = () => sock.send(JSON.stringify({ type: 'auth_token', token: this.token }));
      sock.onerror = () => {};
      sock.onmessage = ev => {
        let f;
        try { f = JSON.parse(ev.data); } catch { return; }
        if (!settled) {
          if (['auth_error', 'auth_failed', 'error'].includes(f.type)) { this.stopped = true; fail(new APIError(401, f)); try { sock.close(); } catch { /* gone */ } return; }
          if (f.type !== 'auth_success') return;
          if (f.tos_required) { this.stopped = true; fail(new APIError(403, { error: 'tos_required' })); try { sock.close(); } catch { /* gone */ } return; }
          settled = true; clearTimeout(timer); this.auth = f; this.wait = 1000;
          if (this.activity) this.write('set_rich_presence', { activity: this.activity });
          resolve(f);
          return;
        }
        if (f.type === 'activity_action') this.press(f);
        else if (f.type === 'chat_error' && /rich_presence|activity_action/.test(f.request || '')) this.problem(Object.assign(new APIError(400, f), { path: f.path || null }));
        this.emit('frame', f);
      };
      sock.onclose = ev => {
        fail(Object.assign(new Error(`Nookara closed the connection (${ev.code}${ev.reason ? ` ${ev.reason}` : ''})`), { code: ev.code }));
        this.emit('closed', { code: ev.code, reason: ev.reason });
        if (!this.reconnect || this.stopped) return;
        setTimeout(() => { if (!this.stopped) this.connect().catch(() => {}); }, this.wait * (0.75 + Math.random() / 4));
        this.wait = Math.min(this.wait * 2, 60000);
      };
    });
  }
  write(type, fields) { if (this.sock?.readyState !== 1) return false; this.sock.send(JSON.stringify({ ...fields, type })); return true; }
  /** { name, type?, details?, state?, icon?, image?, url?, since?, duration?, progress?, progress_at?, paused?, ui? }: send it again to change it */
  set(activity, { onPress } = {}) {
    if (onPress) this.onPress = onPress;
    this.activity = compact(activity);
    return this.write('set_rich_presence', { activity: this.activity });
  }
  clear() { this.activity = null; return this.write('clear_rich_presence', {}); }
  async press(f) {
    let a;
    try { a = await this.onPress?.({ id: f.id, value: f.value ?? null, values: f.values || {} }); } catch (e) { this.problem(e); a = { ok: false, toast: 'Something went wrong in the app.' }; }
    const out = typeof a === 'string' ? { toast: a } : a && typeof a === 'object' ? compact({ ok: a.ok, toast: a.toast, errors: a.errors, reset: a.reset }) : {};
    this.write('activity_action_result', { ...out, req: f.req });
  }
  close() { this.stopped = true; try { this.sock?.close(1000); } catch { /* gone */ } }
}

export const scope_mask = (...names) => names.reduce((m, n) => { if (!(n in SCOPES)) throw new TypeError(`Unknown scope: ${n}`); return m | SCOPES[n]; }, 0);
export const scope_names = mask => Object.keys(SCOPES).filter(n => (Number(mask) & SCOPES[n]) === SCOPES[n] && SCOPES[n]);
export const has_scope = (mask, name) => (Number(mask) & SCOPES[name]) === SCOPES[name];
export { SCOPES, ROUTES, VERSION, EMBER_MEMBER_DEFAULT, CHANNEL_PERMISSION_NAMES, ROLE_PERMISSION_NAMES, EMBER_PERMISSIONS, EMBER_PERMISSION_LABELS, EMBER_ALL_PERMISSIONS, EMBER_CHANNEL_PERMISSIONS, EMBER_EVERYONE_DEFAULT };
