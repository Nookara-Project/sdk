"""Live checks of the homeserver API against the local devstack (not run by `unittest discover`, the name has no test_).

    NOOKARA_DEVSTACK=1 python tests/live_homeservers.py

Expects the devstack of the homeserver work: Nookara on http://localhost:3100, the nookara.cc homeserver on :4101,
b.test on :4102, the seeded accounts alice (Nookara) and carol (b.test, its admin) with passwords devpass-<name>.
It reads and changes only throwaway things (a pusher it removes again, a refresh, a registration invite it deletes).
"""
import http.cookiejar
import os
import re
import sys
import unittest
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
from nookara import (CHANNEL_PERMISSION_NAMES, APIError, Client, Ember, Homeserver, effective_channel_permissions,
                     parse_invite_link)  # noqa: E402

NOOKARA, HS_N, HS_B = 'http://localhost:3100', 'http://localhost:4101', 'http://localhost:4102'
REDIRECT = 'http://localhost:5173/chat/auth/callback.html'


class _NoFollow(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def browser_sign_in(url, username, password):
    """What a person does on the homeserver's /login page: returns the callback URL with code and state."""
    jar = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar), _NoFollow())
    page = opener.open(url).read().decode()
    fields = dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', page))
    fields.update(username=username, password=password, action='login')
    try:
        opener.open(urllib.request.Request(urllib.parse.urljoin(url, '/login'), data=urllib.parse.urlencode(fields).encode()))
    except urllib.error.HTTPError as exc:
        if exc.code in (302, 303):
            return exc.headers['Location']
        raise
    raise AssertionError('the sign-in page did not redirect')


def nookara_token(username):
    c = Client(base_url=NOOKARA, allow_insecure=True)
    return c.request('POST', '/auth/login', json={'username': username, 'password': 'devpass-' + username}, auth=False)['token']


@unittest.skipUnless(os.environ.get('NOOKARA_DEVSTACK'), 'set NOOKARA_DEVSTACK=1 with the devstack running')
class LiveHomeservers(unittest.TestCase):
    def test_discovery_and_delegation(self):
        nk = Client(base_url=NOOKARA, allow_insecure=True)
        self.assertEqual(nk.ember_discovery()['homeserver'], HS_N)
        hs = Homeserver(HS_B, allow_insecure=True)
        self.assertEqual(hs.protocol_version, 2)
        self.assertEqual(hs.domain, 'b.test')
        self.assertIn('cabin@b.test', [c['address'] for c in hs.listed_servers])
        self.assertEqual(hs.resolve('cabin@b.test')['slug'], 'cabin')
        self.assertEqual(hs.social_lookup('carol')['handle'], 'carol@b.test')

    def test_oauth_pkce_refresh_rotation_and_remote_sign_in(self):
        hs = Homeserver(HS_B, allow_insecure=True)
        login = hs.start_login(REDIRECT, login_hint='carol')
        tokens = hs.finish_login(login, browser_sign_in(login.url, 'carol', 'devpass-carol'))
        self.assertEqual(tokens['account']['handle'], 'carol@b.test')
        first = hs.refresh_token
        hs.refresh()
        self.assertNotEqual(hs.refresh_token, first)
        friends = hs.social_friends()
        self.assertIn('alice@nookara.cc', [f['handle'] for f in friends['friends']])
        self.assertTrue(all(d.get('e2ee') for d in hs.social_dms()['dms']))
        # carol on the nookara.cc homeserver, with a token b.test signs for her
        other = Homeserver(HS_N, allow_insecure=True)
        account = other.login_remote(hs)['account']
        self.assertTrue(account['remote'])
        self.assertEqual(other.resolve('garden@nookara.cc')['slug'], 'garden')
        # account routes
        self.assertIn('password', [m['id'] for m in hs.logins()['logins']])
        self.assertIn('available', hs.payments())
        pushkey = 'sdk-live-' + os.urandom(4).hex()
        hs.add_pusher('cc.nookara.sdk.test', pushkey, device_name='sdk live test')
        self.assertIn(pushkey, [p['pushkey'] for p in hs.pushers()['pushers']])
        hs.remove_pusher(pushkey)
        # admin (carol is b.test's admin)
        invite = hs.create_registration_invite(max_uses=1, note='sdk live test')['invite']
        hs.delete_registration_invite(invite['code'])
        self.assertIn('held', hs.federation())
        self.assertIn('limits', hs.branding())
        self.assertIn('servers', hs.all_servers(limit=5))
        self.assertIn('reports', hs.reports())
        hs.revoke()

    def test_nookara_account_social_and_homeserver(self):
        nk = Client(nookara_token('alice'), base_url=NOOKARA, allow_insecure=True)
        friends = nk.social_friends()
        self.assertIn('carol@b.test', [f['handle'] for f in friends['friends']])
        self.assertIn('dms', nk.social_dms())
        carol = Homeserver(HS_B, allow_insecure=True).social_lookup('carol')
        keys = nk.social_keys(carol['id'])
        self.assertEqual(keys['id'], carol['id'])
        hs = nk.ember_homeserver()
        self.assertTrue(hs.user['id'].startswith('v:'))
        self.assertEqual(hs.user.get('nookara_id'), hs.user.get('velora_id'))
        joined = hs.joined_communities()
        self.assertIn('garden@nookara.cc', [s.get('address') for s in joined])
        code = hs.create_invite(sid=hs.resolve('garden@nookara.cc')['sid'])
        code = code.get('code') or code.get('invite', {}).get('code')
        info = hs.invite('garden', code)
        self.assertEqual(parse_invite_link(info['url'])['slug'], 'garden')
        hs.delete_invite(code)
        b = Homeserver(HS_B, allow_insecure=True)
        self.assertTrue(b.login_remote(nk)['account']['id'].startswith('v:'))

    def test_ember_list_signs_in_to_an_own_accounts_homeserver(self):
        nk = Client(nookara_token('alice'), base_url=NOOKARA, allow_insecure=True)
        ember = Ember(nk, allow_insecure=True)
        b = ember.instance(HS_B)                  # b.test hosts only its own accounts: remote sign-in as alice@nookara.cc
        self.assertTrue(b.account['remote'])
        n = ember.instance(HS_N)                  # the nookara.cc homeserver: a Nookara ticket
        self.assertTrue(n.user['id'].startswith('v:'))
        item = ember.communities([HS_B])[0]
        self.assertIsNone(item['error'])

    def test_channel_permission_overwrites(self):
        carol = Homeserver(HS_B, allow_insecure=True)
        carol.login('carol', 'devpass-carol')
        self.assertEqual(carol.permission_table()['channel'], CHANNEL_PERMISSION_NAMES)
        sid = carol.resolve('cabin@b.test')['sid']
        alice = Homeserver(HS_B, allow_insecure=True)
        alice.sign_in_from(Client(nookara_token('alice'), base_url=NOOKARA, allow_insecure=True))
        alice.join(sid)
        me = alice.me()['user']['id']
        server = carol.server(sid)
        cid = next(c['cid'] for c in server['channels'] if c.get('type', 'text') == 'text')
        carol.set_channel_overwrite(cid, 'member', me, deny=['add_reactions', 'embed_links'], sid=sid)
        try:
            listed = carol.channel_overwrites(cid, sid=sid)
            mine = next(o for o in listed['overwrites'] if o['type'] == 'member' and o['id'] == me)
            self.assertEqual(sorted(mine['deny_names']), ['add_reactions', 'embed_links'])
            theirs = carol.effective_permissions(cid, me, sid=sid)
            self.assertEqual(theirs, alice.effective_permissions(cid, sid=sid))
            self.assertNotIn('add_reactions', theirs['names'])
            local = effective_channel_permissions(server['roles'], listed['overwrites'], member_id=me)
            self.assertEqual((local['allow'], local['view']), (theirs['allow'], theirs['view']))
        finally:
            carol.remove_channel_overwrite(cid, 'member', me, sid=sid)
        self.assertIn('add_reactions', alice.effective_permissions(cid, sid=sid)['names'])
        # a category rename keeps it all (and back again)
        category = next(c['category'] for c in server['channels'] if c.get('category'))
        renamed = carol.rename_category(category, category + ' sdk', sid=sid)
        try:
            self.assertIn(category + ' sdk', renamed['categories'])
            with self.assertRaises(APIError) as ctx:
                carol.rename_category('no such category sdk', 'x', sid=sid)
            self.assertEqual(ctx.exception.error, 'category_not_found')
        finally:
            carol.rename_category(category + ' sdk', category, sid=sid)

    def test_errors_carry_codes(self):
        hs = Homeserver(HS_B, allow_insecure=True)
        with self.assertRaises(APIError) as ctx:
            hs.resolve('garden@nookara.cc')
        self.assertEqual(ctx.exception.error, 'wrong_homeserver')


if __name__ == '__main__':
    unittest.main(verbosity=2)
