// Live checks against the local homeserver devstack (not part of npm test):
//   npm run build && NOOKARA_DEVSTACK=1 node --test test/live-homeservers.mjs
// Nookara http://localhost:3100, nookara.cc's homeserver :4101, b.test :4102; accounts alice (Nookara) and carol (b.test's
// admin), passwords devpass-<name>. Changes only throwaway things (a pusher and a registration invite it removes again).
import test from 'node:test';
import assert from 'node:assert';
import { Client, Homeserver, parse_invite_link, CHANNEL_PERMISSION_NAMES, effective_channel_permissions } from '../dist/index.mjs';

const NOOKARA = 'http://localhost:3100', HS_N = 'http://localhost:4101', HS_B = 'http://localhost:4102';
const REDIRECT = 'http://localhost:5173/chat/auth/callback.html';
const skip = !process.env.NOOKARA_DEVSTACK && 'set NOOKARA_DEVSTACK=1 with the devstack running';

// what a person does on the homeserver's /login page: returns the callback URL with code and state
async function browserSignIn(url, username, password) {
  const page = await fetch(url);
  const cookie = page.headers.getSetCookie().map(c => c.split(';')[0]).join('; ');
  const fields = Object.fromEntries([...(await page.text()).matchAll(/<input type="hidden" name="([^"]+)" value="([^"]*)"/g)].map(m => [m[1], m[2]]));
  const r = await fetch(new URL('/login', url), { method: 'POST', redirect: 'manual', headers: { cookie, 'content-type': 'application/x-www-form-urlencoded' }, body: new URLSearchParams({ ...fields, username, password, action: 'login' }) });
  assert.ok([302, 303].includes(r.status), `sign-in answered ${r.status}`);
  return r.headers.get('location');
}
const nookaraToken = async username => (await new Client(null, { baseUrl: NOOKARA, allowInsecure: true }).request('POST', '/auth/login', { auth: false, json: { username, password: `devpass-${username}` } })).token;

test('oauth + pkce, rotation, remote sign-in, admin', { skip }, async () => {
  const hs = new Homeserver(HS_B, { allowInsecure: true });
  assert.equal(await hs.domain(), 'b.test');
  const login = await hs.start_login(REDIRECT, { login_hint: 'carol' });
  const t = await hs.finish_login(login, await browserSignIn(login.url, 'carol', 'devpass-carol'));
  assert.equal(t.account.handle, 'carol@b.test');
  const first = hs.tokens.refresh_token;
  await hs.refresh();
  assert.notEqual(hs.tokens.refresh_token, first);
  assert.ok((await hs.social_friends()).friends.some(f => f.handle === 'alice@nookara.cc'));
  assert.ok((await hs.social_dms()).dms.every(d => d.e2ee));
  const other = new Homeserver(HS_N, { allowInsecure: true });
  assert.ok((await other.login_remote(hs)).account.remote);
  assert.equal((await other.resolve('garden@nookara.cc')).slug, 'garden');
  const key = `sdk-node-${Date.now()}`;
  await hs.add_pusher('cc.nookara.sdk.test', key);
  assert.ok((await hs.pushers()).pushers.some(p => p.pushkey === key));
  await hs.remove_pusher(key);
  const { invite } = await hs.create_registration_invite({ max_uses: 1, note: 'sdk node live test' });
  await hs.delete_registration_invite(invite.code);
  assert.ok('held' in await hs.federation());
  assert.ok('limits' in await hs.branding());
  await hs.revoke();
});

test('a Nookara account: social api, the nookara.cc homeserver, invites', { skip }, async () => {
  const nk = new Client(await nookaraToken('alice'), { baseUrl: NOOKARA, allowInsecure: true });
  assert.equal((await nk.ember_discovery()).homeserver, HS_N);
  assert.ok((await nk.social_friends()).friends.some(f => f.handle === 'carol@b.test'));
  const hsN = new Homeserver(HS_N, { allowInsecure: true });
  await hsN.login_with_nookara(nk);
  assert.ok(hsN.user.id.startsWith('v:'));
  const { sid } = await hsN.resolve('garden@nookara.cc');
  const made = await hsN.request('POST', `/api/v1/servers/${sid}/invites`, { json: {} });
  const code = made.code || made.invite?.code;
  const info = await hsN.invite('garden', code);
  assert.equal(parse_invite_link(info.url).slug, 'garden');
  await hsN.request('DELETE', `/api/v1/invites/${code}`);
  const b = new Homeserver(HS_B, { allowInsecure: true });
  await b.sign_in_from(nk);                          // b.test hosts only its own accounts: the remote sign-in
  assert.ok(b.account.id.startsWith('v:'));
});

test('channel permission overwrites on b.test (carol sets one for alice)', { skip }, async () => {
  const carol = new Homeserver(HS_B, { allowInsecure: true });
  await carol.login('carol', 'devpass-carol');
  assert.deepEqual((await carol.permission_table()).channel, CHANNEL_PERMISSION_NAMES);
  const { sid } = await carol.resolve('cabin@b.test');
  const alice = new Homeserver(HS_B, { allowInsecure: true });
  await alice.sign_in_from(new Client(await nookaraToken('alice'), { baseUrl: NOOKARA, allowInsecure: true }));
  await alice.join(sid);
  const me = (await alice.me()).user.id;
  const server = await carol.server(sid);
  const cid = server.channels.find(c => (c.type || 'text') === 'text').cid;
  await carol.set_channel_overwrite(sid, cid, 'member', me, { deny: ['add_reactions', 'embed_links'] });
  try {
    const listed = await carol.channel_overwrites(sid, cid);
    assert.deepEqual(listed.overwrites.find(o => o.type === 'member' && o.id === me).deny_names.sort(), ['add_reactions', 'embed_links']);
    const theirs = await carol.effective_permissions(sid, cid, me);
    assert.deepEqual(theirs, await alice.effective_permissions(sid, cid));
    assert.ok(!theirs.names.includes('add_reactions'));
    const local = effective_channel_permissions(server.roles, listed.overwrites, { member_id: me });
    assert.deepEqual([local.allow, local.view], [theirs.allow, theirs.view]);
  } finally {
    await carol.remove_channel_overwrite(sid, cid, 'member', me);
  }
  assert.ok((await alice.effective_permissions(sid, cid)).names.includes('add_reactions'));
  const category = server.channels.find(c => c.category).category;
  const renamed = await carol.rename_category(sid, category, `${category} sdk`);
  try {
    assert.ok(renamed.categories.includes(`${category} sdk`));
    await assert.rejects(carol.rename_category(sid, 'no such category sdk', 'x'), e => e.error === 'category_not_found');
  } finally {
    await carol.rename_category(sid, `${category} sdk`, category);
  }
});
