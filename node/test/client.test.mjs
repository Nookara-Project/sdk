import test, { before, after } from 'node:test';
import assert from 'node:assert';
import http from 'node:http';
import { createRequire } from 'node:module';
import { createHash, createPublicKey, verify } from 'node:crypto';
import { EmberPlugin, PluginError, ActivitySocket, startAppLinkLogin, deviceSignIn, shown_name, gift_code, personal_sticker_text, parse_personal_sticker, Client, APIError, ScopeError, TransportError, ROUTES, SCOPES, scope_mask, scope_names, has_scope, VERSION, ember_permission_mask, ember_permission_names, has_ember_permission, EMBER_PERMISSIONS, EMBER_ALL_PERMISSIONS, mention, channel_mention, role_mention, parse_mentions, mentions_user, plain_text, message_link, parse_message_link, Homeserver, nookara_id, is_nookara_account, parse_address, format_address, invite_link, parse_invite_link, pkce_pair, EMBER_EVERYONE_DEFAULT, EMBER_MEMBER_DEFAULT, CHANNEL_PERMISSION_NAMES, ROLE_PERMISSION_NAMES, channel_permission_names, role_permission_names, permission_bits, base_permissions, channel_permissions, can_view_channel, effective_channel_permissions, EMBER_PERMISSION_EVENTS, EMBER_PERMISSION_ERRORS, is_earlier_reply } from '../dist/index.mjs';

let server, base, last;
const STK = { sid: 's0123456789', name: 'wave', animated: false, url: 'https://nookara.cc/uploads/stickers/s0123456789.png', send: 'https://nookara.cc/uploads/stickers/s0123456789.png#wave', created_at: 1 };
const pkce = {};
const deviceCalls = {};
const require_hash = v => createHash('sha256').update(String(v)).digest('base64url');
before(async () => {
  server = http.createServer((req, res) => {
    const chunks = [];
    req.on('data', c => chunks.push(c));
    req.on('end', () => {
      last = { method: req.method, url: req.url, headers: req.headers, body: Buffer.concat(chunks) };
      const send = (code, obj, headers = {}) => { res.writeHead(code, { 'content-type': 'application/json', ...headers }); res.end(JSON.stringify(obj)); };
      if (req.url.startsWith('/boom')) { res.writeHead(500); return res.end('<html>'); }
      if (req.url.startsWith('/redirect')) { res.writeHead(302, { location: 'http://example.test/' }); return res.end(); }
      if (req.url.startsWith('/scope')) return send(403, { error: 'insufficient_scope', required_scope: SCOPES.CHAT });
      if (req.url.startsWith('/limited')) return send(429, { error: 'rate_limited' }, { 'retry-after': '7' });
      if (req.url.startsWith('/text')) { res.writeHead(200, { 'content-type': 'text/plain' }); return res.end('hi'); }
      if (req.url.startsWith('/empty')) { res.writeHead(204); return res.end(); }
      if (req.url === '/auth/ext-code') return send(200, { code: 'c0de' });
      if (req.url === '/auth/device/code') return send(200, { device_code: 'dev-secret', user_code: 'ABCD-EFGH', verification_uri: 'https://nookara.cc/device', verification_uri_complete: 'https://nookara.cc/device?code=ABCD-EFGH', expires_in: 600, interval: 5 });
      if (req.url === '/auth/device/token') { const n = (deviceCalls.n = (deviceCalls.n || 0) + 1); const sc = deviceCalls.script; return sc[n - 1].status === 200 ? send(200, { token: 'devtok', scopes: 21 }) : send(400, { error: sc[n - 1].error }); }
      if (req.url.startsWith('/chat/clone-check')) return send(200, { locked: req.url.includes(createHash('sha256').update('locked').digest('hex')), auth: req.headers.authorization || null });
      if (req.url === '/chat/personal-emojis') return send(200, req.method === 'GET' ? { emojis: [], max: 25, pro_max: 100 } : { emoji: { eid: 'e0123456789', name: 'wave' } });
      if (req.url === '/chat/personal-stickers') return send(200, req.method === 'GET' ? { stickers: [STK], max: 10, pro_max: 50 } : { sticker: STK });
      if (req.url === `/chat/personal-stickers/${STK.sid}/info`) return send(200, { sticker: STK, owner: { username: 'nat', pfp: null } });
      if (req.url === `/chat/personal-stickers/${STK.sid}`) return send(200, { ok: true });
      if (req.url === '/account/me') return send(200, { account: { username: 'nat', display_name: 'Nat' } });
      if (req.url === '/account/update') { let b = {}; try { b = JSON.parse(last.body); } catch {} return b.display_name === 'Nookara' ? send(400, { error: 'display_name_reserved' }) : send(200, { success: true, display_name: b.display_name }); }
      let xb = {}; try { xb = JSON.parse(last.body); } catch {}
      if (req.url === '/auth/ext-code/exchange' && xb.code === 'c0de') { const b = xb; const ok = b.code === 'c0de' && b.grant === 'g'.repeat(32) && require_hash(b.code_verifier) === pkce.challenge; return ok ? send(200, { token: 'apptok', scopes: 5 }) : send(403, { error: 'bad_code_verifier' }); }
      send(200, { ok: true, product: { id: 'p' }, products: [1] });
    });
  });
  await new Promise(r => server.listen(0, '127.0.0.1', r));
  base = `http://127.0.0.1:${server.address().port}`;
});
after(() => server.close());
const client = (token = 'tok', opts = {}) => new Client(token, { baseUrl: base, allowInsecure: true, ...opts });

test('every route is a method, and every path parameter fills in', async () => {
  assert.ok(Object.keys(ROUTES).length > 500);
  const c = client();
  for (const [id, [method, tpl, auth, params]] of Object.entries(ROUTES)) {
    assert.equal(typeof c[id], 'function', id);
    const args = Object.fromEntries(params.map(p => [p[0], 'x y']));
    const scheme = auth === 'bot' ? client('t', { authScheme: 'Bot' }) : c;
    await scheme[id](args);
    assert.equal(last.method, method, id);
    assert.ok(!last.url.includes('/:'), `${id}: ${last.url}`);
    if (params.length && params.some(p => !p[1])) assert.ok(last.url.includes('x%20y'), `${id}: ${last.url}`);
  }
});
test('method names match the catalogue the Python SDK uses', async () => {
  const { readFile } = await import('node:fs/promises');
  const cat = JSON.parse(await readFile(new URL('../catalogue/catalogue.json', import.meta.url), 'utf8'));
  const want = cat.routes.filter(r => !r.staffOnly && r.group !== 'staff' && r.group !== 'maintenance').map(r => r.operationId).sort();
  assert.deepEqual(Object.keys(ROUTES).sort(), want);
  for (const name of ['post_checkout_direct', 'get_purchases', 'get_my_reports', 'get_drive_api_items', 'get_forums_api_home', 'get_devices', 'get_apps', 'get_account_dm_requests', 'get_products_sales']) assert.ok(ROUTES[name], name);
});
test('auth, query and json', async () => {
  const c = client();
  await c.request('POST', '/x', { query: { a: 1, b: null, c: [2, 3], d: true }, json: { é: 1 } });
  assert.equal(last.url, '/x?a=1&c=2&c=3&d=true');
  assert.equal(last.headers.authorization, 'Bearer tok');
  assert.equal(last.headers['content-type'], 'application/json');
  assert.equal(last.headers['user-agent'], `nookara-node/${VERSION}`);
  assert.deepEqual(JSON.parse(last.body), { é: 1 });
  await client('bot', { authScheme: 'Bot' }).request('GET', '/x');
  assert.equal(last.headers.authorization, 'Bot bot');
  await client(null).request('GET', '/x');
  assert.equal(last.headers.authorization, undefined);
  await client('t', { origin: 'https://app.test' }).request('GET', '/x');
  assert.equal(last.headers.origin, 'https://app.test');
});
test('public routes never send the token', async () => {
  const pub = Object.entries(ROUTES).find(([, r]) => r[2] === 'none' && !r[3].length);
  await client()[pub[0]]();
  assert.equal(last.headers.authorization, undefined);
});
test('a route for the other kind of token is refused before sending', () => {
  const botRoute = Object.entries(ROUTES).find(([, r]) => r[2] === 'bot');
  assert.throws(() => client().call(botRoute[0], Object.fromEntries(botRoute[1][3].map(p => [p[0], 'x']))), /requires bot/);
});
test('path parameters are checked', () => {
  assert.throws(() => client().call('nope'), /Unknown operation/);
  assert.throws(() => client().delete_bonfire_keys_by_kid({}), /Missing path parameter/);
  assert.throws(() => client().delete_bonfire_keys_by_kid({ kid: '..' }), /dot segments/);
  assert.throws(() => client().delete_bonfire_keys_by_kid({ kid: 'a', nope: 1 }), /Unknown path parameter/);
});
test('errors', async () => {
  const c = client();
  await assert.rejects(c.request('GET', '/scope'), e => e instanceof ScopeError && e instanceof APIError && e.scope === 'CHAT' && e.status === 403);
  await assert.rejects(c.request('GET', '/limited'), e => e instanceof APIError && e.retry_after === 7 && e.error === 'rate_limited');
  await assert.rejects(c.request('GET', '/boom'), e => e instanceof APIError && e.error === 'http_error');
  await assert.rejects(c.request('GET', '/redirect'), e => e instanceof APIError && e.status === 302);
  await assert.rejects(new Client('t', { baseUrl: 'http://127.0.0.1:1', allowInsecure: true }).request('GET', '/x'), TransportError);
});
test('response kinds', async () => {
  const c = client();
  assert.equal(await c.request('GET', '/text'), 'hi');
  assert.equal(await c.request('GET', '/empty'), null);
  assert.ok((await c.request('GET', '/x', { raw: true })) instanceof Uint8Array);
});
test('uploads', async () => {
  await client().request('POST', '/up', { data: { a: 'b', c: { d: 1 } }, files: { file: ['n.txt', new TextEncoder().encode('hello'), 'text/plain'] } });
  assert.match(last.headers['content-type'], /^multipart\/form-data/);
  const body = last.body.toString();
  assert.ok(body.includes('filename="n.txt"') && body.includes('hello') && body.includes('{"d":1}'));
});
test('helpers', async () => {
  const c = client();
  assert.deepEqual(await c.product('p/1'), { id: 'p' });
  assert.equal(last.url, '/products/p%2F1');
  await c.add_to_cart('p', { plan: 'yearly' });
  assert.deepEqual(JSON.parse(last.body), { product_id: 'p', plan: 'yearly' });
  await c.pay_directly([{ product_id: 'p' }], 5, { idempotency_key: 'k' });
  assert.equal(last.url, '/checkout/direct');
  assert.deepEqual(JSON.parse(last.body), { items: [{ product_id: 'p' }], expected_total: 5, idempotency_key: 'k' });
  await c.pay_directly([], 0);
  assert.ok(JSON.parse(last.body).idempotency_key);
  assert.equal(scope_names(scope_mask('CHAT')).includes('CHAT'), true);
  assert.equal(has_scope(SCOPES.CHAT, 'CHAT'), true);
  assert.throws(() => scope_mask('NOPE'));
});
test('bad settings and token safety', () => {
  assert.throws(() => new Client('t', { baseUrl: 'http://x.test' }), /HTTPS required/);
  assert.throws(() => new Client('t', { baseUrl: 'https://u:p@x.test' }), /credentials/);
  assert.throws(() => new Client('t', { authScheme: 'Basic' }), /authScheme/);
  assert.throws(() => new Client('a\nb'), /Invalid token/);
  assert.ok(!JSON.stringify(new Client('secret')).includes('secret'));
});
test('the CommonJS build works too', () => {
  const { Client: C, ROUTES: R } = createRequire(import.meta.url)('../dist/index.cjs');
  assert.equal(Object.keys(R).length, Object.keys(ROUTES).length);
  assert.equal(typeof new C('t').post_checkout_direct, 'function');
});

test('startAppLinkLogin: PKCE, state, and only the matching link finishes', async () => {
  const p = await startAppLinkLogin('app_' + 'a'.repeat(20), 'myapp://signed-in', { baseUrl: base, allowInsecure: true });
  const start = JSON.parse(last.body);
  pkce.challenge = start.code_challenge;
  assert.equal(start.redirect_uri, 'myapp://signed-in');
  assert.equal(start.code_challenge_method, 'S256');
  assert.match(start.code_challenge, /^[A-Za-z0-9_-]{43}$/);
  assert.equal(start.state, p.state);
  assert.ok(p.url.endsWith('/login?code=c0de'));
  const link = 'myapp://signed-in?nookara_code=c0de&nookara_grant=' + 'g'.repeat(32) + '&state=' + encodeURIComponent(p.state);
  assert.ok(p.matches(link));
  await assert.rejects(p.finish('myapp://signed-in?nookara_code=c0de&nookara_grant=' + 'g'.repeat(32) + '&state=other'), /different sign-in/);
  assert.deepEqual(await p.finish(link), { token: 'apptok', scopes: 5 });
  assert.equal(last.headers.authorization, undefined);
  assert.deepEqual(await p.finish(null, { grant: 'g'.repeat(32) }), { token: 'apptok', scopes: 5 });
  await assert.rejects(p.finish(null, { grant: 'x' }), TypeError);
  await assert.rejects(startAppLinkLogin('nope', 'myapp://x'), TypeError);
});

test('display names: set, clear, read, refusals, shown_name', async () => {
  const c = new Client('tok', { baseUrl: base, allowInsecure: true });
  assert.deepStrictEqual(await c.set_display_name('Nat'), { success: true, display_name: 'Nat' });
  assert.strictEqual(last.method, 'PATCH');
  assert.deepStrictEqual(JSON.parse(last.body), { display_name: 'Nat' });
  await c.clear_display_name();
  assert.deepStrictEqual(JSON.parse(last.body), { display_name: null });
  await c.set_display_name('');
  assert.deepStrictEqual(JSON.parse(last.body), { display_name: null });
  assert.strictEqual(await c.display_name(), 'Nat');
  await assert.rejects(c.set_display_name('Nookara'), e => e instanceof APIError && e.error === 'display_name_reserved');
  assert.strictEqual(shown_name({ username: 'nat', display_name: 'Nat' }), 'Nat');
  assert.strictEqual(shown_name({ username: 'nat', display_name: null }), 'nat');
  assert.strictEqual(shown_name(null), '');
});

test('personal stickers: list, add (multipart), rename, delete, info', async () => {
  const c = new Client('tok', { baseUrl: base, allowInsecure: true });
  const list = await c.personal_stickers();
  assert.strictEqual(last.method, 'GET');
  assert.deepStrictEqual([list.max, list.pro_max], [10, 50]);
  const s = await c.add_personal_sticker(['wave.png', new Uint8Array([137, 80, 78, 71]), 'image/png'], 'wave');
  assert.strictEqual(last.method, 'POST');
  assert.match(last.headers['content-type'], /multipart\/form-data/);
  assert.match(String(last.body), /name="file"; filename="wave.png"/);
  assert.match(String(last.body), /name="name"/);
  assert.strictEqual(s.sid, STK.sid);
  await c.rename_personal_sticker(STK.sid, 'hi');
  assert.deepStrictEqual([last.method, last.url, JSON.parse(last.body)], ['PATCH', '/chat/personal-stickers/s0123456789', { name: 'hi' }]);
  await c.delete_personal_sticker(STK.sid);
  assert.deepStrictEqual([last.method, last.url], ['DELETE', '/chat/personal-stickers/s0123456789']);
  assert.strictEqual((await c.personal_sticker_info(STK.sid)).owner.username, 'nat');
  assert.ok('get_chat_personal_stickers' in ROUTES);
});

test('personal sticker text both ways', () => {
  assert.strictEqual(personal_sticker_text(STK), STK.send);
  assert.strictEqual(personal_sticker_text({ url: STK.url, name: 'wave' }), STK.send);
  assert.deepStrictEqual(parse_personal_sticker(STK.send), { sid: STK.sid, name: 'wave', url: STK.url, animated: false });
  assert.strictEqual(parse_personal_sticker('https://cdn.nookara.cc/uploads/stickers/sabcdefabcd.gif').animated, true);
  for (const t of ['hi ' + STK.send, 'https://evil.example/uploads/stickers/s0123456789.png', 'https://nookara.cc/uploads/emojis/e0123456789.png', '', null]) assert.strictEqual(parse_personal_sticker(t), null);
});

test('clone locks: lock_my_emojis, clone_check (bytes or hash, no token), uploads send from', async () => {
  const c = new Client('tok', { baseUrl: base, allowInsecure: true });
  await c.lock_my_emojis(true);
  assert.deepStrictEqual([last.method, last.url, JSON.parse(String(last.body))], ['PATCH', '/chat/settings', { lock_emojis: true }]);
  const hit = await c.clone_check(new TextEncoder().encode('locked'));
  assert.strictEqual(hit.locked, true);
  assert.strictEqual(hit.auth, null);
  assert.match(last.url, /^\/chat\/clone-check\?sha256=[0-9a-f]{64}$/);
  assert.strictEqual((await c.clone_check(createHash('sha256').update('other').digest('hex'), 42)).locked, false);
  assert.match(last.url, /velora_id=42/);
  const e = await c.add_personal_emoji(['wave.png', new Uint8Array([137, 80]), 'image/png'], 'wave', { source: 'https://camp.example/uploads/emojis/e1.png' });
  assert.strictEqual(e.eid, 'e0123456789');
  assert.match(String(last.body), /name="from"/);
  assert.match(String(last.body), /camp\.example/);
  await c.add_personal_sticker(['wave.png', new Uint8Array([137, 80]), 'image/png'], 'wave');
  assert.doesNotMatch(String(last.body), /name="from"/);
  assert.strictEqual((await c.personal_emojis()).max, 25);
  assert.ok('get_chat_clone_check' in ROUTES);
});

test('ember permissions: names and back', () => {
  assert.deepEqual(ember_permission_names(257), ['SEND', 'ATTACH']);
  assert.deepEqual(ember_permission_names('0x101'), ['SEND', 'ATTACH']);
  assert.deepEqual(ember_permission_names(0), []);
  assert.equal(ember_permission_mask('SEND', 'ATTACH'), 257);
  assert.equal(ember_permission_mask(['send messages', 'Attach files']), 257);
  assert.equal(ember_permission_mask('administrator'), 512);
  assert.throws(() => ember_permission_mask('NOPE'));
  assert.throws(() => ember_permission_names('abc'));
  assert.deepEqual(ember_permission_names(4096 + 2 ** 40), ['UNMARKED_ALIASES', 'BIT_40']);
  assert.equal(ember_permission_mask('UNMARKED_ALIASES', 'BIT_40'), 4096 + 2 ** 40);
  const big = (1n << 60n) | 1n;
  assert.equal(ember_permission_mask(ember_permission_names(big)), big);
  assert.equal(ember_permission_mask(ember_permission_names(big.toString())), big);
  const every = Object.values(EMBER_PERMISSIONS).reduce((a, b) => a | b, 0);
  assert.equal(ember_permission_mask(ember_permission_names(every)), every);
  assert.equal(EMBER_ALL_PERMISSIONS & EMBER_PERMISSIONS.VIEW, 0);
  assert.equal(has_ember_permission(257, 'SEND'), true);
  assert.equal(has_ember_permission(257, 'KICK'), false);
  assert.equal(has_ember_permission(512, 'KICK'), true);
  assert.equal(has_ember_permission(512, 'BIT_40'), false);
});

test('mentions: tokens, plain text and message links', async () => {
  const SID = 's0123456789', CID = 'c0123456789';
  assert.equal(mention(42), '<@42>');
  assert.equal(mention({ id: 'v:42' }), '<@v:42>');
  assert.equal(channel_mention({ cid: `https://chat.example.com|${CID}` }), `<#${CID}>`);
  assert.equal(role_mention('rabcdef0123'), '<@&rabcdef0123>');
  assert.throws(() => mention('nat'));
  const p = parse_mentions(`hi <@42> <@v:7> <@42> <#${CID}> <@&rabcdef0123> <a:wave:e0123456789> @here`);
  assert.deepEqual([p.users, p.channels, p.roles, p.emojis, p.everyone, p.here], [['42', 'v:7'], [CID], ['rabcdef0123'], [{ name: 'wave', eid: 'e0123456789', animated: true }], false, true]);
  assert.deepEqual(parse_mentions('@yell at me for your projects').users, []);
  assert.equal(mentions_user('<@42> hi', { id: 42 }), true);
  assert.equal(mentions_user('@nat hi', 42), false);
  assert.equal(plain_text(`<@42> <@9> <#${CID}> <@&rabcdef0123> <:sob:e0123456789>`, { users: { 42: { username: 'nat', display_name: 'Nat' } }, channels: () => 'general', roles: new Map([['rabcdef0123', 'Crew']]) }), '@Nat @unknown-user #general @Crew :sob:');
  const link = message_link(SID, CID, 123);
  assert.equal(link, `https://ember.nookara.cc/#/s/${SID}/${CID}/123`);
  assert.deepEqual(parse_message_link(link), { instance: null, sid: SID, cid: CID, message_id: '123' });
  const inst = message_link(SID, CID, null, { instance: 'https://chat.example.com' });
  assert.deepEqual(parse_message_link(inst), { instance: 'https://chat.example.com', sid: SID, cid: CID, message_id: null });
  assert.equal(parse_message_link(`https://example.com/#/s/${SID}/${CID}`), null);
  assert.equal(parse_message_link('https://ember.nookara.cc/#/dm/nat'), null);
  const c = new Client('tok', { baseUrl: base, allowInsecure: true });
  await c.link_info(SID, CID).catch(() => null);
  assert.equal(last.url, `/chat/link-info/${SID}/${CID}`);
  assert.ok('get_chat_link_info_by_sid_by_cid' in ROUTES);
});

// ── homeservers (0.2.0) ──
// a scripted fetch: (method, path) -> [status, body] or a list used in turn; every call is recorded
const fakeFetch = (routes) => {
  const calls = [];
  const fn = async (url, init) => {
    const u = new URL(url);
    const key = `${init.method} ${u.pathname}`;
    calls.push({ method: init.method, path: u.pathname + u.search, auth: init.headers.Authorization || null, body: typeof init.body === 'string' ? JSON.parse(init.body) : init.body ?? null });
    let r = routes[key] ?? [200, { ok: true }];
    if (Array.isArray(r[0])) r = r.length > 1 ? r.shift() : r[0];
    const [status, body] = typeof r === 'function' ? r(init) : r;
    return new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
  };
  fn.calls = calls;
  return fn;
};
const HS_DOC = { software: 'ember-server', protocol: 1, protocol_version: 2, homeserver: { domain: 'b.test' }, invites: { url_base: 'https://b.test/i/' }, login: { authorize_url: 'http://hs.test/login' }, communities: [{ sid: 's1', slug: 'cabin', address: 'cabin@b.test' }] };

test('homeserver helpers: addresses, invite links, renamed fields, pkce', async () => {
  assert.deepEqual(parse_address('Camp-Fire@Chat.Example'), ['camp-fire', 'chat.example']);
  assert.equal(format_address('garden', 'nookara.cc'), 'garden@nookara.cc');
  for (const bad of ['garden', 'a@b.test', 'ab--cd@b.test', 'x@y@z', null]) assert.throws(() => parse_address(bad));
  assert.equal(invite_link('https://b.test/i/', 'cabin', 'K7'), 'https://b.test/i/cabin/K7');
  assert.equal(invite_link(HS_DOC, 'cabin', 'K7'), 'https://b.test/i/cabin/K7');
  assert.equal(invite_link('https://b.test', 'cabin', 'K7'), 'https://b.test/i/cabin/K7');
  assert.deepEqual(parse_invite_link('https://b.test/i/cabin/K7'), { origin: 'https://b.test', slug: 'cabin', code: 'K7', address: 'cabin@b.test', instance: null });
  assert.equal(parse_invite_link('web+ember:invite?address=cabin@b.test&code=K7').address, 'cabin@b.test');
  assert.equal(parse_invite_link('https://nookara.cc/chat#/i/cabin%40b.test/K7').code, 'K7');
  assert.deepEqual(parse_invite_link('https://nookara.cc/chat#/i/https%3A%2F%2Fchat.ikelene.net/invite/abc'), { origin: null, slug: null, code: 'abc', address: null, instance: 'https://chat.ikelene.net' });
  assert.equal(parse_invite_link('https://b.test/elsewhere'), null);
  assert.equal(nookara_id({ nookara_id: '5', velora_id: '5' }), '5');
  assert.equal(nookara_id({ velora_id: 7 }), '7');
  assert.equal(nookara_id({ id: 'l:3' }), null);
  assert.ok(is_nookara_account({ kind: 'velora' }) && is_nookara_account({ kind: 'nookara' }) && !is_nookara_account({ kind: 'local' }));
  const { verifier, challenge } = await pkce_pair();
  assert.equal(challenge, createHash('sha256').update(verifier).digest('base64url'));
});

test('homeserver: discovery, delegation and the bonfire fallback', async () => {
  let f = fakeFetch({ 'GET /.well-known/ember': [[200, { homeserver: 'http://hs.test' }], [200, HS_DOC]] });
  const hs = await Homeserver.fromDomain('http://nookara.test', { allowInsecure: true, fetch: f });
  assert.equal(hs.url, 'http://hs.test');
  assert.equal(await hs.domain(), 'b.test');
  assert.equal(await hs.protocol_version(), 2);
  assert.equal(await hs.invite_link('cabin', 'K7'), 'https://b.test/i/cabin/K7');
  assert.deepEqual(f.calls.map(c => c.path), ['/.well-known/ember', '/.well-known/ember']);
  f = fakeFetch({ 'GET /.well-known/ember': [404, { error: 'not_found' }], 'GET /.well-known/bonfire': [200, { software: 'bonfire-server', accounts_mode: 'velora' }] });
  const old = new Homeserver('http://old.test', { allowInsecure: true, fetch: f });
  assert.equal((await old.discover()).software, 'bonfire-server');
  assert.equal(await old.protocol_version(), 1);
});

test('homeserver: oauth with pkce, rotating refresh on a 401, revoke', async () => {
  let n = 0;
  const f = fakeFetch({
    'GET /.well-known/ember': [200, HS_DOC],
    'POST /api/v2/auth/token': () => [200, { access_token: `A${++n}`, refresh_token: `R${n}`, expires_in: 3600, account: { handle: 'carol@b.test' } }],
    'GET /api/v2/social/friends': [[401, { error: 'invalid_session' }], [200, { friends: [] }]],
  });
  const stored = [];
  const hs = new Homeserver('http://hs.test', { allowInsecure: true, fetch: f, onTokens: t => stored.push(t) });
  const login = await hs.start_login('http://localhost:5173/chat/auth/callback.html', { login_hint: 'carol' });
  const q = new URL(login.url).searchParams;
  assert.equal(new URL(login.url).pathname, '/login');
  assert.deepEqual([q.get('client_id'), q.get('code_challenge_method'), q.get('login_hint')], ['ember', 'S256', 'carol']);
  assert.equal(q.get('code_challenge'), createHash('sha256').update(login.verifier).digest('base64url'));
  await assert.rejects(hs.finish_login(login, `${login.redirect_uri}?code=c&state=other`), /another sign-in/);
  await assert.rejects(hs.finish_login(login, `${login.redirect_uri}?error=access_denied&state=${login.state}`), e => e.error === 'access_denied');
  await hs.finish_login(login, `http://localhost:5173/chat#/auth/callback?code=C0DE&state=${login.state}`);
  const tok = f.calls.at(-1);
  assert.deepEqual(tok.body, { grant_type: 'authorization_code', client_id: 'ember', code: 'C0DE', code_verifier: login.verifier, redirect_uri: login.redirect_uri });
  assert.equal(tok.auth, null);
  assert.deepEqual([hs.accessToken, hs.tokens.refresh_token, hs.account.handle, stored.length], ['A1', 'R1', 'carol@b.test', 1]);
  assert.deepEqual(await hs.social_friends(), { friends: [] });
  assert.deepEqual(f.calls.slice(-3).map(c => [c.method, c.path, c.auth]), [['GET', '/api/v2/social/friends', 'Bearer A1'], ['POST', '/api/v2/auth/token', null], ['GET', '/api/v2/social/friends', 'Bearer A2']]);
  assert.equal(f.calls.at(-2).body.refresh_token, 'R1');
  assert.equal(hs.tokens.refresh_token, 'R2');
  await hs.revoke();
  assert.deepEqual(f.calls.at(-1).body, { token: 'R2' });
  assert.equal(hs.accessToken, null);
});

test('homeserver: cross-homeserver sign-in, nookara tickets with the velora fallback', async () => {
  const f = fakeFetch({
    'POST /api/v2/auth/remote-token': [200, { token: 'JWT', expires_in: 3600 }],
    'POST /api/v2/auth/remote': [200, { access_token: 'RA', refresh_token: 'RR', account: { id: 'l:5@a.test', remote: true } }],
    'POST /bonfire/instance-token': [200, { token: 'TICKET' }],
    'POST /api/v1/auth/nookara': [404, { error: 'not_found' }],
    'POST /api/v1/auth/velora': [200, { session: 'S', user: { id: 'v:2', velora_id: '2' } }],
  });
  const home = new Homeserver('http://a.test', { accessToken: 'HOME', allowInsecure: true, fetch: f });
  const here = new Homeserver('http://b.test', { allowInsecure: true, fetch: f });
  await here.login_remote(home);
  assert.deepEqual(f.calls.slice(-2).map(c => [c.path, c.auth, c.body]), [['/api/v2/auth/remote-token', 'Bearer HOME', { audience: 'http://b.test' }], ['/api/v2/auth/remote', null, { token: 'JWT' }]]);
  assert.ok(here.account.remote);
  const nk = new Client('NK', { baseUrl: 'http://nk.test', allowInsecure: true, fetch: f });
  await here.login_remote(nk);
  assert.equal(f.calls.at(-2).auth, 'Bearer NK');
  const hs = new Homeserver('http://hs.test', { allowInsecure: true, fetch: f });
  await hs.login_with_nookara(nk);
  assert.deepEqual(f.calls.slice(-3).map(c => c.path), ['/bonfire/instance-token', '/api/v1/auth/nookara', '/api/v1/auth/velora']);
  assert.equal(hs.accessToken, 'S');
});

test('homeserver: sign-in by code', async () => {
  const doc = { ...HS_DOC, login: { ...HS_DOC.login, device_authorization_url: 'http://hs.test/api/v2/auth/device' } };
  const f = fakeFetch({
    'GET /.well-known/ember': [200, doc],
    'POST /api/v2/auth/device': [200, { device_code: 'DC', user_code: 'BCDF-GHJK', verification_uri: 'http://hs.test/account/device', verification_uri_complete: 'http://hs.test/account/device?code=BCDF-GHJK', expires_in: 900, interval: 3 }],
    'POST /api/v2/auth/device/token': [[400, { error: 'authorization_pending' }], [400, { error: 'slow_down' }], [200, { access_token: 'A', refresh_token: 'R1', expires_in: 3600, account: { handle: 'carol@b.test' } }], [200, { access_token: 'B', refresh_token: 'R2' }], [403, { error: 'access_denied' }]],
    'GET /api/v2/profile/fields': [[401, { error: 'invalid_session' }], [200, { fields: { pet: 'fox' } }]],
  });
  const hs = new Homeserver('http://hs.test', { allowInsecure: true, fetch: f });
  const login = await hs.start_device_login('My game');
  assert.deepEqual(f.calls.at(-1).body, { client_name: 'My game' });
  assert.deepEqual([login.url, login.code], ['http://hs.test/account/device?code=BCDF-GHJK', 'BCDF-GHJK']);
  assert.equal(await hs.poll_device_login(login), null);
  assert.equal(await hs.poll_device_login(login), null);
  assert.equal(login.interval, 8);
  login.interval = 0.01;
  assert.equal((await hs.wait_device_login(login)).access_token, 'A');
  assert.equal(hs.account.handle, 'carol@b.test');
  assert.deepEqual(await hs.profile_fields(), { pet: 'fox' });
  assert.deepEqual(f.calls.at(-2).body, { grant_type: 'refresh_token', refresh_token: 'R1' });
  assert.equal(f.calls.at(-2).path, '/api/v2/auth/device/token');
  assert.equal(hs.tokens.refresh_token, 'R2');
  await assert.rejects(hs.poll_device_login(login), { error: 'access_denied' });
  await assert.rejects(new Homeserver('http://hs.test', { allowInsecure: true, fetch: fakeFetch({ 'GET /.well-known/ember': [200, HS_DOC] }) }).start_device_login(), /no sign-in by code/);
});

test('profile fields on Homeserver and Client, and played games', async () => {
  for (const make of [f => new Homeserver('http://hs.test', { accessToken: 'T', allowInsecure: true, fetch: f }), f => new Client('T', { baseUrl: 'http://hs.test', allowInsecure: true, fetch: f })]) {
    const f = fakeFetch({
      'GET /api/v2/social/profile/l%3A5%40b.test/fields': [200, { id: 'l:5@b.test', fields: { pet: 'cat' } }],
      'GET /api/v2/profile/fields/pet': [200, { key: 'pet', value: null }],
      'GET /api/v2/profile/fields/nope': [404, { error: 'field_not_found' }],
    });
    const api = make(f);
    assert.deepEqual(await api.profile_fields('l:5@b.test', { fresh: true }), { pet: 'cat' });
    assert.match(f.calls.at(-1).path, /fresh=1$/);
    assert.equal(await api.profile_field('pet'), null);
    assert.equal(await api.profile_field('nope'), undefined);
    await api.set_profile_field('pet', { kind: 'fox' });
    assert.deepEqual([f.calls.at(-1).method, f.calls.at(-1).path, f.calls.at(-1).body], ['PUT', '/api/v2/profile/fields/pet', { value: { kind: 'fox' } }]);
    await api.set_profile_field('pet', null);
    assert.deepEqual(f.calls.at(-1).body, { value: null });
    await api.delete_profile_field('pet');
    assert.equal(f.calls.at(-1).method, 'DELETE');
    await assert.rejects(api.set_profile_field('pet'), TypeError);
  }
  const f = fakeFetch({ 'GET /hyperfocus/profile/nat': [200, { other_games: [{ id: 'x', seconds: 60 }] }] });
  const nk = new Client('T', { baseUrl: 'http://nk.test', allowInsecure: true, fetch: f });
  assert.equal((await nk.games_of('nat'))[0].seconds, 60);
  assert.equal(f.calls.at(-1).auth, null);
  await nk.played_games(); await nk.hide_played_game('ab'); await nk.forget_played_game('ab'); await nk.forget_played_games(); await nk.save_played_games(false);
  assert.deepEqual(f.calls.slice(-5).map(c => [c.method, c.path, c.body]), [['GET', '/chat/games', null], ['PATCH', '/chat/games/ab', { hidden: true }], ['DELETE', '/chat/games/ab', null], ['DELETE', '/chat/games', null], ['PATCH', '/chat/settings', { save_games: false }]]);
  await assert.rejects(nk.forget_played_game(''), TypeError);
});

test('whats new and evolving badges', async () => {
  const f = fakeFetch({
    'GET /account/whats-new': [200, { entries: [{ id: 'evolving-badges', date: '2026-12-08', title: 'x', markdown: 'y' }], evolutions: [] }],
    'GET /badges/user/nat': [200, { badges: [{ name: 'Tree', slug: 'account_age', level: 6, max_level: 9 }] }],
    'GET /badges/all': [200, { badges: [{ name: 'Account age', slug: 'account_age', levels: [] }] }],
  });
  const nk = new Client('T', { baseUrl: 'http://nk.test', allowInsecure: true, fetch: f });
  assert.equal((await nk.whats_new()).entries[0].id, 'evolving-badges');
  await nk.mark_whats_new_seen();
  assert.deepEqual(f.calls.slice(-2).map(c => [c.method, c.path, c.body]), [['GET', '/account/whats-new', null], ['POST', '/account/whats-new/seen', { ids: ['evolving-badges'] }]]);
  await nk.mark_whats_new_seen(['a']);
  assert.deepEqual(f.calls.at(-1).body, { ids: ['a'] });
  assert.equal((await nk.badges_of('nat'))[0].level, 6);
  assert.equal((await nk.badge_levels())[0].slug, 'account_age');
  assert.equal(f.calls.at(-1).auth, null);
  assert.equal(typeof nk.call, 'function');
  await nk.call('post_account_whats_new_seen', { json: { ids: [] } });
  assert.equal(f.calls.at(-1).path, '/account/whats-new/seen');
});

test('name looks and video backgrounds', async () => {
  const f = fakeFetch({
    'GET /account/cosmetics/catalog': [200, { fonts: [{ id: 'pacifico', name: 'Pacifico' }], effects: ['shimmer'] }],
    'GET /account/cosmetics': [200, { name_font: null, pro: true }],
    'PATCH /account/cosmetics': [200, { success: true }],
    'POST /media/video-bg': [200, { success: true, url: 'u' }],
    'DELETE /media/video-bg': [200, { success: true }],
  });
  const nk = new Client('T', { baseUrl: 'http://nk.test', allowInsecure: true, fetch: f });
  assert.equal((await nk.cosmetics_catalog()).fonts[0].name, 'Pacifico');
  assert.equal(f.calls.at(-1).auth, null);
  assert.equal((await nk.my_cosmetics()).pro, true);
  await nk.set_name_font('Pacifico');
  assert.deepEqual(f.calls.at(-1).body, { name_font: 'Pacifico' });
  await nk.set_name_effect(null);
  assert.deepEqual(f.calls.at(-1).body, { name_effect: null });
  await nk.set_color_gradient(['#000000', '#ffffff'], 45);
  assert.deepEqual(f.calls.at(-1).body, { color_gradient: { angle: 45, stops: ['#000000', '#ffffff'] } });
  await nk.set_color_gradient(null);
  assert.deepEqual(f.calls.at(-1).body, { color_gradient: null });
  assert.throws(() => nk.set_cosmetics({ banner: 'x' }), TypeError);
  assert.equal((await nk.upload_video_bg(['a.mp4', new Uint8Array([1]), 'video/mp4'])).url, 'u');
  assert.equal(f.calls.at(-1).path, '/media/video-bg');
  await nk.remove_video_bg();
  assert.equal(f.calls.at(-1).method, 'DELETE');
});

test('nookara pro gifts', async () => {
  const code = 'AbCdEfGhJkMnPqRs';
  const f = fakeFetch({
    'GET /gifts/price': [200, { price_per_week: 50, max_weeks: 520, pay: { credits: true, money: 'coming_soon' } }],
    'GET /gifts/mine': [200, { gifts: [{ code, status: 'active' }] }],
    'POST /gifts': [200, { gift: { code }, cost: 200 }],
    [`GET /gifts/${code}`]: [200, { code, status: 'active', from: { username: 'nat' } }],
    [`POST /gifts/${code}/redeem`]: [200, { redeemed: true, applied_to: 'dated' }],
  });
  const nk = new Client('T', { baseUrl: 'http://nk.test', allowInsecure: true, fetch: f });
  assert.equal((await nk.gift_price()).price_per_week, 50);
  assert.equal(f.calls.at(-1).auth, null);
  assert.equal((await nk.my_gifts())[0].status, 'active');
  assert.equal((await nk.buy_gift(4)).cost, 200);
  assert.deepEqual(f.calls.at(-1).body, { weeks: 4, pay: 'credits' });
  assert.equal((await nk.gift_info(`https://nookara.cc/gift/${code}`)).from.username, 'nat');
  assert.equal((await nk.redeem_gift(`https://ember.nookara.cc/#/gift/${code}`)).applied_to, 'dated');
  assert.equal(f.calls.at(-1).path, `/gifts/${code}/redeem`);
  assert.equal(gift_code(`https://ember.nookara.cc/gift/${code}/`), code);
  for (const bad of [`https://evil.cc/gift/${code}`, 'short', `https://nookara.cc/gift/${code}x`, '']) assert.throws(() => gift_code(bad), TypeError);
});

test('ember server tags', async () => {
  const tag = { id: 'abc:s1', sid: 's1', tag: 'NK', icon_url: 'https://x/i.png' };
  const f = fakeFetch({
    'GET /account/server-tag': [200, { server_tag: tag }],
    'DELETE /account/server-tag': [200, { success: true }],
    'GET /ember/server-tags/abc%3As1': [200, { server: { ...tag, name: 'Nook', joinable: true } }],
    'PATCH /api/v1/servers/s1': [200, { server: { tag: 'NK' } }],
    'POST /api/v1/servers/s1/tag/wear': [200, { server_tag: tag }],
  });
  const nk = new Client('T', { baseUrl: 'http://nk.test', allowInsecure: true, fetch: f });
  assert.equal((await nk.my_server_tag()).server_tag.tag, 'NK');
  await nk.clear_server_tag();
  assert.equal(f.calls.at(-1).method, 'DELETE');
  assert.equal((await nk.server_tag_info('abc:s1')).name, 'Nook');
  assert.equal(f.calls.at(-1).auth, null);
  const hs = new Homeserver('http://nk.test', { accessToken: 'T', allowInsecure: true, fetch: f });
  await hs.set_server_tag('s1', 'nk');
  assert.deepEqual(f.calls.at(-1).body, { tag: 'nk' });
  await hs.set_server_tag('s1', null);
  assert.deepEqual(f.calls.at(-1).body, { tag: null });
  assert.equal((await hs.wear_server_tag('s1')).server_tag.sid, 's1');
});

test('social api on Homeserver and Client, admin and account routes', async () => {
  for (const make of [f => new Homeserver('http://hs.test', { accessToken: 'T', allowInsecure: true, fetch: f }), f => new Client('T', { baseUrl: 'http://hs.test', allowInsecure: true, fetch: f })]) {
    const f = fakeFetch({});
    const api = make(f);
    await api.social_add_friend('carol@b.test', { message: 'hi' });
    await api.social_accept_friend('l:5@b.test');
    await api.social_block('l:5@b.test');
    await api.social_keys('v:2@nookara.cc', { fresh: true });
    await api.social_start_dm(['carol@b.test', 'dave@b.test'], { name: 'Trio' });
    await api.social_add_dm_members('d1@b.test', 'erin@b.test');
    await api.social_remove_dm_member('d1@b.test', 'l:9@b.test');
    await api.social_lookup('alice');
    assert.deepEqual(f.calls.map(c => `${c.method} ${c.path}`), [
      'POST /api/v2/social/friends', 'POST /api/v2/social/friends/l%3A5%40b.test/accept', 'POST /api/v2/social/blocks/l%3A5%40b.test',
      'GET /api/v2/social/keys/v%3A2%40nookara.cc?fresh=1', 'POST /api/v2/social/dms', 'POST /api/v2/social/dms/d1%40b.test/members',
      'DELETE /api/v2/social/dms/d1%40b.test/members/l%3A9%40b.test', 'GET /api/v2/users/lookup?handle=alice']);
    assert.deepEqual(f.calls[4].body, { members: ['carol@b.test', 'dave@b.test'], name: 'Trio' });
    assert.deepEqual(f.calls[5].body, { members: ['erin@b.test'] });
    assert.equal(f.calls.at(-1).auth, null);
    assert.throws(() => api.social_add_friend());
  }
  const f = fakeFetch({ 'GET /ember/payment-links': [200, { links: [{ id: 3 }] }] });
  const nk = new Client('T', { baseUrl: 'http://nk.test', allowInsecure: true, fetch: f });
  assert.deepEqual(await nk.ember_payment_links(), [{ id: 3 }]);
  await nk.remove_ember_payment_link(3);
  await nk.ember_discovery();
  assert.deepEqual(f.calls.map(c => `${c.method} ${c.path} ${c.auth}`), ['GET /ember/payment-links Bearer T', 'DELETE /ember/payment-links/3 Bearer T', 'GET /.well-known/ember null']);
  for (const id of ['get_api_v2_social_friends', 'post_api_v2_social_dms_by_id_members', 'get_well_known_ember', 'post_oauth_token', 'get_ember_payment_links']) assert.ok(ROUTES[id], id);
  const g = fakeFetch({});
  const hs = new Homeserver('http://hs.test', { accessToken: 'T', allowInsecure: true, fetch: g });
  await hs.create_registration_invite({ max_uses: 3 });
  await hs.approve_account('l:7');
  await hs.lift_hold('bad.example');
  await hs.update_branding({ accent: '#112233' });
  await hs.upload_branding('icon', ['i.png', new Uint8Array([1]), 'image/png']);
  await hs.reject_server_request('r1', { reason: 'no' });
  await hs.set_password('a long new password', { current_password: 'old password' });
  await hs.add_pusher('app.id', 'key/1');
  await hs.remove_pusher('key/1');
  await hs.buy_tier('s1', 'plus');
  await hs.link_payments({ return_to: 'https://nookara.cc/chat' });
  await hs.resolve('cabin@b.test');
  assert.deepEqual(g.calls.map(c => `${c.method} ${c.path}`), [
    'POST /api/v2/homeserver/registration/invites', 'POST /api/v2/homeserver/registration/pending/l%3A7/approve',
    'DELETE /api/v2/homeserver/federation/holds/bad.example', 'PATCH /api/v2/homeserver/branding', 'POST /api/v2/homeserver/branding/upload?kind=icon',
    'POST /api/v2/homeserver/server-requests/r1/reject', 'POST /api/v2/account/password', 'POST /api/v2/pushers', 'DELETE /api/v2/pushers/key%2F1',
    'POST /api/v2/servers/s1/tier', 'POST /api/v2/account/payments/link', 'GET /api/v1/servers/resolve?address=cabin%40b.test']);
  assert.equal(g.calls.at(-1).auth, null);
});

test('homeserver: sign_in_from picks a ticket or the cross-homeserver sign-in', async () => {
  const own = { ...HS_DOC, accounts_mode: 'local', accounts: { hosts_accounts: true, remote_accounts: { mode: 'all' } } };
  const f = fakeFetch({
    'GET /.well-known/ember': [200, own],
    'POST /api/v2/auth/remote-token': [200, { token: 'JWT' }],
    'POST /api/v2/auth/remote': [200, { access_token: 'RA', refresh_token: 'RR', account: { remote: true } }],
    'POST /bonfire/instance-token': [200, { token: 'TICKET' }],
    'POST /api/v1/auth/nookara': [200, { session: 'S', user: { id: 'v:2' } }],
  });
  const nk = new Client('NK', { baseUrl: 'http://nk.test', allowInsecure: true, fetch: f });
  const b = new Homeserver('http://b.test', { allowInsecure: true, fetch: f });
  await b.sign_in_from(nk);
  assert.equal(b.accessToken, 'RA');
  assert.ok(!f.calls.some(c => c.path === '/api/v1/auth/nookara'));
  const n = new Homeserver('http://n.test', { allowInsecure: true, fetch: f, discovery: { ...own, accounts: { nookara_identity: true } } });
  await n.sign_in_from(nk);
  assert.equal(n.accessToken, 'S');
  const closed = new Homeserver('http://c.test', { allowInsecure: true, fetch: f, discovery: { ...own, accounts: { remote_accounts: { mode: 'none' } } } });
  await assert.rejects(closed.sign_in_from(nk), e => e.error === 'local_accounts');
});

// ── channel permission overwrites (PROTOCOL 6.5): the same rows as ember-server's test/overwrites.test.js and perms.test.js ──
test('channel permissions: table, names both ways', () => {
  const P = EMBER_PERMISSIONS;
  assert.deepEqual([P.ADD_REACTIONS, P.USE_SOUNDBOARD], [1 << 16, 1 << 25]);
  assert.equal(EMBER_EVERYONE_DEFAULT, P.SEND | P.ATTACH | P.CHANGE_NICKNAME | EMBER_MEMBER_DEFAULT);
  assert.deepEqual(channel_permission_names(P.SEND | P.CONNECT), ['send_messages', 'connect']);
  assert.equal(permission_bits(['send_messages', 'manage_permissions']), P.SEND | P.MANAGE_ROLES);
  assert.equal(permission_bits(['kick_members', 'Attach files', 'SEND']), P.KICK | P.ATTACH | P.SEND);
  assert.equal(permission_bits(null), 0);
  assert.throws(() => permission_bits(['flying']));
  assert.ok(role_permission_names(EMBER_EVERYONE_DEFAULT).includes('add_reactions'));
  assert.equal(CHANNEL_PERMISSION_NAMES.manage_permissions, P.MANAGE_ROLES);
  assert.equal(ROLE_PERMISSION_NAMES.change_nickname, P.CHANGE_NICKNAME);
});

test('channel permissions: the server\'s resolution matrix', () => {
  const P = EMBER_PERMISSIONS;
  const roles = [{ id: 1, permissions: EMBER_EVERYONE_DEFAULT, is_default: 1 }, { id: 2, permissions: 0 }, { id: 3, permissions: 0 }, { id: 4, permissions: P.ADMIN }];
  const ow = new Map([[1, { allow: 0, deny: P.SEND | P.ADD_REACTIONS }], [2, { allow: P.SEND, deny: P.ATTACH }], [3, { allow: P.ATTACH, deny: P.EMBED_LINKS }]]);
  const ch = (ids, member = null) => channel_permissions(base_permissions(roles, ids), ow, { everyone_id: 1, role_ids: ids, member });
  const rows = [
    [[], null, P.SEND, false], [[], null, P.ADD_REACTIONS, false], [[], null, P.ATTACH, true],
    [[2], null, P.SEND, true], [[2], null, P.ATTACH, false], [[2, 3], null, P.ATTACH, true],
    [[3], null, P.EMBED_LINKS, false], [[2], { allow: 0, deny: P.SEND }, P.SEND, false],
    [[], { allow: P.ADD_REACTIONS, deny: 0 }, P.ADD_REACTIONS, true], [[2], { allow: P.ATTACH, deny: 0 }, P.ATTACH, true],
    [[], { allow: 0, deny: P.VIEW }, P.VIEW, false],
  ];
  for (const [ids, member, bit, want] of rows) assert.equal((ch(ids, member) & bit) === bit, want, `${ids} ${JSON.stringify(member)} ${channel_permission_names(bit)}`);
  assert.equal(ch([4], { allow: 0, deny: P.VIEW | P.SEND }), EMBER_ALL_PERMISSIONS | P.VIEW);
  const owner = base_permissions(roles, [], { is_owner: true });
  assert.equal(channel_permissions(owner, ow, { everyone_id: 1, member: { allow: 0, deny: P.VIEW } }), EMBER_ALL_PERMISSIONS | P.VIEW);
  // perms.test.js
  const r2 = [{ id: 1, permissions: EMBER_EVERYONE_DEFAULT, is_default: 1 }, { id: 2, permissions: P.KICK | P.MANAGE_MESSAGES }, { id: 3, permissions: P.MENTION_EVERYONE }];
  assert.equal(base_permissions(r2, [2, 3]), EMBER_EVERYONE_DEFAULT | P.KICK | P.MANAGE_MESSAGES | P.MENTION_EVERYONE);
  assert.equal(base_permissions(r2, [], { is_member: false }), 0);
  const deny = new Map([[1, { allow: 0, deny: P.SEND }], [2, { allow: P.SEND, deny: 0 }], [3, { allow: 0, deny: P.SEND }]]);
  assert.equal(channel_permissions(base_permissions(r2, [2, 3]), deny, { everyone_id: 1, role_ids: [2, 3] }) & P.SEND, P.SEND);
  assert.equal(channel_permissions(base_permissions(r2, [3]), deny, { everyone_id: 1, role_ids: [3] }) & P.SEND, 0);
  const manage = [r2[0], { id: 9, permissions: P.MANAGE_CHANNELS }];
  const b = base_permissions(manage, [9]);
  const cp = channel_permissions(b, new Map([[1, { allow: 0, deny: P.VIEW }]]), { everyone_id: 1, role_ids: [9] });
  assert.equal(cp & P.VIEW, 0);
  assert.equal(can_view_channel(b, cp), true);
});

test('channel permissions: from the API shapes, and the routes', async () => {
  const P = EMBER_PERMISSIONS;
  const roles = [{ rid: 'r0', permissions: EMBER_EVERYONE_DEFAULT, is_default: true }, { rid: 'rmods', permissions: P.MANAGE_MESSAGES }];
  const ows = [{ type: 'role', id: 'r0', allow: 0, deny: ['add_reactions', 'send_messages'] }, { type: 'role', id: 'rmods', allow: ['send_messages'], deny: 0 },
    { type: 'member', id: 'l:5@b.test', allow: ['add_reactions'], deny: 0 }];
  const plain = effective_channel_permissions(roles, ows, { member_id: 'l:9' });
  assert.deepEqual([plain.view, plain.names.includes('send_messages'), plain.names.includes('add_reactions')], [true, false, false]);
  assert.ok(effective_channel_permissions(roles, ows, { member_id: 'l:5@b.test' }).names.includes('add_reactions'));
  assert.ok(effective_channel_permissions(roles, ows, { role_ids: ['rmods'] }).names.includes('send_messages'));
  const hidden = effective_channel_permissions(roles, [{ type: 'role', id: 'everyone', deny: ['view_channel'] }]);
  assert.deepEqual([hidden.view, hidden.allow], [false, 0]);
  const f = fakeFetch({});
  const hs = new Homeserver('http://hs.test', { accessToken: 'T', allowInsecure: true, fetch: f });
  hs.user = { id: 'l:5@b.test' };
  await hs.channel_overwrites('s1', 'c1');
  await hs.set_channel_overwrite('s1', 'c1', 'member', 'l:5@b.test', { deny: ['add_reactions'] });
  await hs.remove_channel_overwrite('s1', 'c1', 'role', 'everyone');
  await hs.replace_channel_overwrites('s1', 'c1', []);
  await hs.sync_channel_overwrites('s1', 'c1');
  await hs.set_category_overwrite('s1', 'Voice Rooms', 'role', 'rmods', { allow: ['speak'] });
  await hs.remove_category_overwrite('s1', 'Voice Rooms', 'role', 'rmods');
  await hs.effective_permissions('s1', 'c1');
  await hs.permission_table();
  await hs.set_role_permissions('s1', 'rmods', ['kick_members']);
  const B = '/api/v1/servers/s1';
  assert.deepEqual(f.calls.map(c => `${c.method} ${c.path}`), [
    `GET ${B}/channels/c1/overwrites`, `PUT ${B}/channels/c1/overwrites/member/l%3A5%40b.test`, `DELETE ${B}/channels/c1/overwrites/role/everyone`,
    `PUT ${B}/channels/c1/overwrites`, `POST ${B}/channels/c1/overwrites/sync`, `PUT ${B}/categories/Voice%20Rooms/overwrites/role/rmods`,
    `DELETE ${B}/categories/Voice%20Rooms/overwrites/role/rmods`, `GET ${B}/channels/c1/permissions/l%3A5%40b.test`, 'GET /api/v1/permissions', `PATCH ${B}/roles/rmods`]);
  assert.deepEqual(f.calls[1].body, { allow: 0, deny: ['add_reactions'] });
  assert.deepEqual(f.calls.at(-1).body, { permissions: ['kick_members'], full_permissions: true });
  assert.equal(f.calls.at(-2).auth, null);
});

test('category rename, layout renames, permission events and errors', async () => {
  const f = fakeFetch({});
  const hs = new Homeserver('http://hs.test', { accessToken: 'T', allowInsecure: true, fetch: f });
  await hs.rename_category('s1', 'Text Channels', 'Chat');
  await hs.set_layout('s1', ['Chat', 'Voice'], { renames: { 'Voice Rooms': 'Voice' } });
  assert.deepEqual(f.calls.map(c => [c.method, c.path, c.body]), [
    ['PUT', '/api/v1/servers/s1/categories/Text%20Channels', { name: 'Chat' }],
    ['PUT', '/api/v1/servers/s1/layout', { categories: ['Chat', 'Voice'], renames: { 'Voice Rooms': 'Voice' } }]]);
  assert.equal(is_earlier_reply({ reply: { id: '41', earlier: true } }), true);
  assert.equal(is_earlier_reply({ reply: { id: '41' } }), false);
  assert.equal(is_earlier_reply(null), false);
  assert.ok(EMBER_PERMISSION_EVENTS.includes('chat_rtc_tracks_closed'));
  for (const code of ['track_kind_mismatch', 'no_voice_permission', 'missing_access', 'category_taken']) assert.ok(EMBER_PERMISSION_ERRORS.includes(code), code);
});

test('polls, forums, dynamic channels and parts under a bot message', async () => {
  const f = fakeFetch({ poll: {}, answers: [], plugins: [] });
  const hs = new Homeserver('http://hs.test', { accessToken: 'T', allowInsecure: true, fetch: f });
  await hs.send_poll('c1', 'Eat?', ['a', 'b'], { minutes: null });
  await hs.vote('9', 2); await hs.vote('9', []); await hs.poll_voters('9'); await hs.end_poll('9');
  await hs.create_post('c2', 'Title', 'Hi', { tags: ['t1'] });
  await hs.press('c3', 'go', { values: { a: 1 } }); await hs.press_message('9', 'go', { value: 'x' });
  await hs.link_plugin('s1', 'g1', { cid: 'c3' }); await hs.set_channel_plugin('c3', null);
  const bot = new Homeserver('http://hs.test', { botToken: 'B', allowInsecure: true, fetch: f });
  await bot.bot_send('5', 'Hi', { ui: [{ type: 'divider' }] }); await bot.bot_answer({ id: '1', token: 'tok' }, 6, { toast: 'ok' });
  assert.deepEqual(f.calls.map(c => [c.method, c.path, c.body]).filter(c => c[0] !== 'GET'), [
    ['POST', '/api/v1/channels/c1/messages', { message: 'Eat?', reply_to: null, attachments: [], poll: { answers: ['a', 'b'], multiple: false, anonymous: false, duration: null } }],
    ['PUT', '/api/v1/messages/9/poll/vote', { answers: [2] }], ['PUT', '/api/v1/messages/9/poll/vote', { answers: [] }], ['POST', '/api/v1/messages/9/poll/end', null],
    ['POST', '/api/v1/channels/c2/posts', { name: 'Title', message: 'Hi', tags: ['t1'] }],
    ['POST', '/api/v1/dynamic/channels/c3/action', { id: 'go', value: null, values: { a: 1 } }], ['POST', '/api/v1/dynamic/messages/9/action', { id: 'go', value: 'x', values: {} }],
    ['POST', '/api/v1/plugins/connected/g1/link', { sid: 's1', cid: 'c3' }], ['PATCH', '/api/v1/channels/c3', { config: { plugin: null } }],
    ['POST', '/bot/v1/channels/5/messages', { content: 'Hi', ui: [{ type: 'divider' }] }], ['POST', '/bot/v1/interactions/1/tok/callback', { type: 6, data: { toast: 'ok' } }]]);
});

test('EmberPlugin: signs in with its key, draws, answers and says where a mistake is', async () => {
  const sent = [];
  let sock;
  class Fake {
    constructor(url) { this.url = url; this.readyState = 1; sock = this; queueMicrotask(() => this.say({ op: 'hello', d: { nonce: 'n0nce', heartbeat_ms: 30000 } })); }
    say(x) { this.onmessage({ data: JSON.stringify(x) }); }
    send(raw) {
      const x = JSON.parse(raw); sent.push(x);
      if (x.op === 'identify') this.say({ op: 'ready', d: { channels: [{ cid: 'c1', name: 'lunch', state: {} }], linked: null } });
      if (x.op === 'view.set') queueMicrotask(() => this.say(x.d.view.body.length ? { op: 'error', id: x.id, d: { code: 'bad_view', message: 'nope', path: 'view.body[0]' } } : { op: 'ok', id: x.id, d: {} }));
    }
    close() { this.readyState = 3; this.onclose({ code: 1000, reason: '' }); }
  }
  const p = new EmberPlugin('https://chat.example', { app: { id: 'lunch', name: 'Lunch' }, name: 'Votes', WebSocket: Fake, onChannel: c => p.show(c.cid, { mode: 'ui', body: [] }), onAction: a => { if (a.id === 'x') throw new Error('oops'); return { toast: a.channel.name }; } });
  const problems = [];
  p.on('problem', e => problems.push(e.message));
  await p.connect();
  assert.equal(sock.url, 'wss://chat.example/plugin-gateway?v=2');
  const who = sent[0].d, pub = createPublicKey({ key: Buffer.from(who.key, 'base64'), format: 'der', type: 'spki' });
  assert.ok(verify(null, Buffer.from(`bonfire-gw-v1|n0nce|${p.iid}`), pub, Buffer.from(who.sig, 'base64')));
  assert.match(p.tag, /^[0-9A-Z]{3}-[0-9A-Z]{3}$/);
  await assert.rejects(p.show('c1', { mode: 'ui', body: [{}] }, { user: 'l:1' }), e => e instanceof PluginError && e.path === 'view.body[0]' && e.code === 'bad_view');
  sock.say({ op: 'action', d: { req: 'r1', channel: 'c1', id: 'go', values: {} } }); sock.say({ op: 'action', d: { req: 'r2', channel: 'c1', id: 'x', values: {} } });
  await new Promise(r => setTimeout(r, 20));
  assert.deepEqual(sent.filter(x => x.op === 'action.result').map(x => [x.d.req, x.d.ok, x.d.toast]).sort(), [['r1', true, 'lunch'], ['r2', false, 'Something went wrong in the plugin.']]);
  assert.deepEqual(problems, ['oops']);
  p.close();
  assert.equal(sent.at(-1).op, 'offline');
});


test('ActivitySocket: a status with controls, presses answered, put back after a drop', async () => {
  const sent = [], socks = [];
  class Fake {
    constructor(url, opts) { Object.assign(this, { url, opts, readyState: 1 }); socks.push(this); queueMicrotask(() => this.onopen()); }
    say(x) { this.onmessage({ data: JSON.stringify(x) }); }
    send(raw) { const x = JSON.parse(raw); sent.push(x); if (x.type === 'auth_token') queueMicrotask(() => this.say({ type: 'auth_success', scopes: 1 << 20 })); }
    close(code = 1006) { this.readyState = 3; this.onclose({ code, reason: '' }); }
  }
  assert.throws(() => new ActivitySocket('t', { url: 'ws://x' }), /wss/);
  const s = new ActivitySocket('tok', { origin: 'https://app.example', WebSocket: Fake, onPress: p => { if (p.id === 'x') throw new Error('oops'); return p.id === 'toggle' ? 'Paused' : { ok: true, reset: true, extra: 1 }; } });
  const problems = [];
  s.on('problem', e => problems.push(e.error || e.message));
  await s.connect();
  assert.equal(socks[0].url, 'wss://nookara.cc/'); assert.deepEqual(socks[0].opts, { headers: { Origin: 'https://app.example' } });
  const ui = [{ type: 'button', id: 'toggle', label: 'Pause', icon: 'pause', submit: false }];
  s.set({ name: 'Chime', type: 'listening', details: undefined, ui });
  assert.deepEqual(sent.at(-1), { type: 'set_rich_presence', activity: { name: 'Chime', type: 'listening', ui } });
  for (const [req, id] of [['a1', 'toggle'], ['a2', 'set'], ['a3', 'x']]) socks[0].say({ type: 'activity_action', req, id, values: {} });
  socks[0].say({ type: 'chat_error', request: 'set_rich_presence', error: 'bad_view', path: 'ui[0]' });
  await new Promise(r => setTimeout(r, 20));
  const res = Object.fromEntries(sent.filter(x => x.type === 'activity_action_result').map(x => [x.req, x]));
  assert.deepEqual(res.a1, { type: 'activity_action_result', req: 'a1', toast: 'Paused' });
  assert.deepEqual(res.a2, { type: 'activity_action_result', req: 'a2', ok: true, reset: true });
  assert.equal(res.a3.ok, false);
  assert.deepEqual(problems, ['oops', 'bad_view']);
  s.wait = 1; socks[0].close();
  await new Promise(r => setTimeout(r, 30));
  assert.equal(socks.length, 2);
  assert.deepEqual(sent.slice(-2).map(x => x.type), ['auth_token', 'set_rich_presence']);
  s.clear(); assert.equal(sent.at(-1).type, 'clear_rich_presence');
  s.close(); await new Promise(r => setTimeout(r, 10)); assert.equal(socks.length, 2);
});
test('deviceSignIn: shows the code, waits through pending and slow_down, returns the token', async () => {
  deviceCalls.n = 0; deviceCalls.script = [{ error: 'authorization_pending' }, { error: 'slow_down' }, { status: 200 }];
  const waits = []; let shown;
  const r = await deviceSignIn({ appId: 'app_' + 'a'.repeat(20), deviceName: 'my-vps (Linux)', onCode: c => { shown = c; }, baseUrl: base, allowInsecure: true, sleep: ms => { waits.push(ms); return Promise.resolve(); } });
  assert.deepEqual(r, { token: 'devtok', scopes: 21 });
  assert.equal(shown.user_code, 'ABCD-EFGH');
  assert.equal(shown.device_code, undefined);
  assert.deepEqual(waits, [5000, 5000, 10000]);
  assert.equal(last.headers.authorization, undefined);
  assert.equal(JSON.parse(last.body).device_code, 'dev-secret');
});

test('deviceSignIn: a denied or expired sign-in rejects with the error, a bad app id never calls out', async () => {
  for (const error of ['access_denied', 'expired_token']) {
    deviceCalls.n = 0; deviceCalls.script = [{ error }];
    await assert.rejects(deviceSignIn({ appId: 'app_' + 'a'.repeat(20), onCode: () => {}, baseUrl: base, allowInsecure: true, sleep: () => Promise.resolve() }), e => e instanceof APIError && e.error === error);
  }
  await assert.rejects(deviceSignIn({ appId: 'nope' }), TypeError);
});
