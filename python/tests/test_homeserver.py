"""Homeservers (0.10.0): discovery with the new names, OAuth + PKCE, refresh rotation, cross-homeserver sign-in,
the v2 social API on both Homeserver and Client, addresses and invite links. A local HTTP server stands in for them."""
import base64
import hashlib
import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).parents[1]))
from nookara import (APIError, Client, Ember, Homeserver, Instance, discover_homeserver, format_address, invite_link,  # noqa: E402
                     is_nookara_account, nookara_id, parse_address, parse_invite_link, pkce_pair)
from nookara.instance import INSTANCE_OPERATIONS  # noqa: E402


class Handler(BaseHTTPRequestHandler):
    seen = []
    responses = {}   # (method, path) -> (status, body) or a list of them, used in turn

    def log_message(self, *args):
        pass

    def do_GET(self):
        body = self.rfile.read(int(self.headers.get('Content-Length', 0)))
        type(self).seen.append((self.command, self.path, dict(self.headers), body))
        key = (self.command, self.path.split('?')[0])
        answer = type(self).responses.get(key, (200, {'ok': True}))
        if isinstance(answer, list):
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        status, payload = answer
        if callable(payload):
            payload = payload(self, body)
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode())
    do_POST = do_PUT = do_PATCH = do_DELETE = do_GET


DISCOVERY = {'software': 'ember-server', 'protocol': 1, 'protocol_version': 2, 'accounts_mode': 'local',
             'homeserver': {'domain': 'b.test', 'name': 'B', 'theme': {'colors': {'dark': {'accent': '#ff8800'}}}},
             'communities': [{'sid': 's0000000001', 'slug': 'cabin', 'address': 'cabin@b.test'}],
             'community': {'sid': 's0000000001', 'slug': 'cabin'},
             'accounts': {'hosts_accounts': True, 'registration': 'open'},
             'invites': {'url_base': 'https://b.test/i/'},
             'login': {'token_url': 'x', 'methods': [{'id': 'password', 'kind': 'password'}]}}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f'http://127.0.0.1:{cls.server.server_port}'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        Handler.seen.clear()
        Handler.responses = {('GET', '/.well-known/ember'): (200, DISCOVERY)}

    def last(self):
        method, path, headers, body = Handler.seen[-1]
        return method, path, headers, json.loads(body) if body else None


class HelperTests(unittest.TestCase):
    def test_addresses(self):
        self.assertEqual(parse_address('Camp-Fire@Chat.Example'), ('camp-fire', 'chat.example'))
        self.assertEqual(format_address('garden', 'nookara.cc'), 'garden@nookara.cc')
        for bad in ('garden', 'a@b.test', '-x-@b.test', 'ab--cd@b.test', 'garden@', None):
            with self.assertRaises(ValueError):
                parse_address(bad)

    def test_invite_links(self):
        self.assertEqual(invite_link('https://b.test/i/', 'cabin', 'K7Q2'), 'https://b.test/i/cabin/K7Q2')
        self.assertEqual(invite_link(DISCOVERY, 'cabin', 'K7Q2'), 'https://b.test/i/cabin/K7Q2')
        self.assertEqual(invite_link('https://b.test', 'cabin', 'K7Q2'), 'https://b.test/i/cabin/K7Q2')
        self.assertEqual(parse_invite_link('https://b.test/i/cabin/K7Q2'),
                         dict(origin='https://b.test', slug='cabin', code='K7Q2', address='cabin@b.test', instance=None))
        self.assertEqual(parse_invite_link('https://b.test/i/cabin')['code'], None)
        self.assertEqual(parse_invite_link('web+ember:invite?address=cabin@b.test&code=K7Q2')['address'], 'cabin@b.test')
        self.assertEqual(parse_invite_link('https://nookara.cc/chat#/i/cabin%40b.test/K7Q2')['code'], 'K7Q2')
        old = parse_invite_link('https://nookara.cc/chat#/i/https%3A%2F%2Fchat.ikelene.net/invite/abc')
        self.assertEqual((old['instance'], old['code']), ('https://chat.ikelene.net', 'abc'))
        self.assertEqual(parse_invite_link('https://chat.ikelene.net/invite/abc')['instance'], 'https://chat.ikelene.net')
        self.assertIsNone(parse_invite_link('https://b.test/somewhere'))
        self.assertIsNone(parse_invite_link('not a link'))

    def test_renamed_fields(self):
        self.assertEqual(nookara_id({'nookara_id': '5', 'velora_id': '5'}), '5')
        self.assertEqual(nookara_id({'velora_id': 7}), '7')
        self.assertIsNone(nookara_id({'id': 'l:3'}))
        self.assertTrue(is_nookara_account({'kind': 'velora'}))
        self.assertTrue(is_nookara_account({'kind': 'nookara'}))
        self.assertFalse(is_nookara_account({'kind': 'local'}))

    def test_pkce(self):
        verifier, challenge = pkce_pair()
        self.assertTrue(43 <= len(verifier) <= 128)
        want = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
        self.assertEqual(challenge, want)


class DiscoveryTests(Base):
    def test_prefers_ember_and_falls_back_to_bonfire(self):
        inst = Instance(self.url, allow_insecure=True)
        self.assertEqual(inst.discover()['software'], 'ember-server')
        self.assertEqual(Handler.seen[-1][1], '/.well-known/ember')
        Handler.responses = {('GET', '/.well-known/ember'): (404, {'error': 'not_found'}),
                             ('GET', '/.well-known/bonfire'): (200, {'software': 'bonfire-server', 'accounts_mode': 'velora',
                                                                     'community': {'sid': 's1'}})}
        inst = Instance(self.url, allow_insecure=True)
        self.assertEqual(inst.accounts_mode, 'velora')
        self.assertTrue(inst.uses_nookara_accounts)
        self.assertEqual(inst.community_id(), 's1')
        Handler.responses = {('GET', '/.well-known/ember'): (200, {'software': 'other'})}
        with self.assertRaises(ValueError):
            Instance(self.url, allow_insecure=True).discover()

    def test_homeserver_properties(self):
        hs = Homeserver(self.url, allow_insecure=True)
        self.assertEqual(hs.protocol_version, 2)
        self.assertEqual(hs.domain, 'b.test')
        self.assertEqual(hs.address('cabin'), 'cabin@b.test')
        self.assertEqual(hs.invite_link('cabin', 'K7'), 'https://b.test/i/cabin/K7')
        self.assertEqual(hs.homeserver_info['theme']['colors']['dark']['accent'], '#ff8800')
        self.assertEqual([c['address'] for c in hs.listed_servers], ['cabin@b.test'])
        self.assertFalse(hs.uses_nookara_accounts)

    def test_delegation_is_followed_once(self):
        Handler.responses = {('GET', '/.well-known/ember'): [(200, {'homeserver': self.url + '/'}), (200, DISCOVERY)]}
        origin, doc = discover_homeserver(self.url, allow_insecure=True)
        self.assertEqual((origin, doc['homeserver']['domain']), (self.url, 'b.test'))
        self.assertEqual([s[1] for s in Handler.seen], ['/.well-known/ember', '/.well-known/ember'])


class SignInTests(Base):
    def test_ticket_sign_in_uses_the_new_route_and_falls_back(self):
        class Nookara:
            def post_bonfire_instance_token(self, json):
                return {'token': 'a.eyJzY3AiOlsiY2hhdCJdfQ.c'}
        Handler.responses[('POST', '/api/v1/auth/nookara')] = (200, {'session': 'S1', 'user': {'id': 'v:2'}})
        inst = Instance(self.url, allow_insecure=True)
        inst.login_with_nookara(Nookara())
        self.assertEqual(Handler.seen[-1][1], '/api/v1/auth/nookara')
        self.assertEqual(inst.session, 'S1')
        Handler.responses[('POST', '/api/v1/auth/nookara')] = (404, {'error': 'not_found'})
        Handler.responses[('POST', '/api/v1/auth/velora')] = (200, {'session': 'S2', 'user': {'id': 'v:2'}})
        inst = Instance(self.url, allow_insecure=True)
        inst.login_with_nookara(Nookara())
        self.assertEqual([s[1] for s in Handler.seen[-2:]], ['/api/v1/auth/nookara', '/api/v1/auth/velora'])
        self.assertEqual(inst.session, 'S2')

    def test_oauth_with_pkce(self):
        hs = Homeserver(self.url, allow_insecure=True)
        login = hs.start_login('http://localhost:5173/chat/auth/callback.html', login_hint='carol')
        q = {k: v[0] for k, v in parse_qs(urlsplit(login.url).query).items()}
        self.assertEqual(urlsplit(login.url).path, '/login')
        self.assertEqual((q['client_id'], q['code_challenge_method'], q['login_hint']), ('ember', 'S256', 'carol'))
        want = base64.urlsafe_b64encode(hashlib.sha256(login.verifier.encode()).digest()).rstrip(b'=').decode()
        self.assertEqual(q['code_challenge'], want)
        with self.assertRaises(ValueError):
            login.code_from(login.redirect_uri + '?code=c&state=someone-else')
        with self.assertRaises(APIError) as ctx:
            login.code_from(login.redirect_uri + '?error=access_denied&state=' + login.state)
        self.assertEqual(ctx.exception.error, 'access_denied')
        seen = []
        Handler.responses[('POST', '/api/v2/auth/token')] = (200, lambda h, b: seen.append(json.loads(b)) or {
            'access_token': 'A1', 'refresh_token': 'R1', 'expires_in': 3600, 'account': {'handle': 'carol@b.test'}})
        stored = []
        hs.on_tokens = stored.append
        hs.finish_login(login, f'http://localhost:5173/chat#/auth/callback?code=C0DE&state={login.state}')
        self.assertEqual(seen[0], {'grant_type': 'authorization_code', 'client_id': 'ember', 'code': 'C0DE',
                                   'code_verifier': login.verifier, 'redirect_uri': login.redirect_uri})
        self.assertEqual((hs.session, hs.refresh_token, hs.account['handle']), ('A1', 'R1', 'carol@b.test'))
        self.assertEqual(stored[0]['refresh_token'], 'R1')

    def test_a_401_refreshes_once_and_rotates(self):
        hs = Homeserver(self.url, 'OLD', refresh_token='R1', allow_insecure=True)
        Handler.responses[('GET', '/api/v2/social/friends')] = [(401, {'error': 'invalid_session'}), (200, {'friends': []})]
        Handler.responses[('POST', '/api/v2/auth/token')] = (200, {'access_token': 'NEW', 'refresh_token': 'R2', 'expires_in': 3600})
        self.assertEqual(hs.social_friends(), {'friends': []})
        calls = [(m, p, h.get('Authorization')) for m, p, h, _ in Handler.seen]
        self.assertEqual(calls, [('GET', '/api/v2/social/friends', 'Bearer OLD'), ('POST', '/api/v2/auth/token', None),
                                 ('GET', '/api/v2/social/friends', 'Bearer NEW')])
        self.assertEqual(json.loads(Handler.seen[1][3])['refresh_token'], 'R1')
        self.assertEqual(hs.tokens['refresh_token'], 'R2')
        Handler.responses[('GET', '/api/v2/social/friends')] = (401, {'error': 'invalid_session'})
        Handler.responses[('POST', '/api/v2/auth/token')] = (400, {'error': 'invalid_grant'})
        with self.assertRaises(APIError) as ctx:
            hs.social_friends()
        self.assertEqual(ctx.exception.error, 'invalid_grant')

    def test_cross_homeserver_sign_in(self):
        home = Homeserver(self.url, 'HOME', allow_insecure=True)
        here = Homeserver(self.url, allow_insecure=True)
        Handler.responses[('POST', '/api/v2/auth/remote-token')] = (200, {'token': 'JWT', 'expires_in': 3600})
        Handler.responses[('POST', '/api/v2/auth/remote')] = (200, {'access_token': 'RA', 'refresh_token': 'RR',
                                                                     'account': {'id': 'l:5@a.test', 'remote': True}})
        here.login_remote(home)
        (_, p1, h1, b1), (_, p2, h2, b2) = Handler.seen[-2:]
        self.assertEqual((p1, h1['Authorization'], json.loads(b1)), ('/api/v2/auth/remote-token', 'Bearer HOME', {'audience': self.url}))
        self.assertEqual((p2, h2.get('Authorization'), json.loads(b2)), ('/api/v2/auth/remote', None, {'token': 'JWT'}))
        self.assertTrue(here.account['remote'])
        nk = Client('NK', base_url=self.url, allow_insecure=True)
        here.login_remote(nk)
        self.assertEqual(Handler.seen[-2][2]['Authorization'], 'Bearer NK')


class DeviceSignInTests(Base):
    def test_sign_in_by_code(self):
        with self.assertRaises(ValueError):
            Homeserver(self.url, allow_insecure=True).start_device_login()
        Handler.responses[('GET', '/.well-known/ember')] = (200, {**DISCOVERY, 'login': {
            **DISCOVERY['login'], 'device_authorization_url': self.url + '/api/v2/auth/device'}})
        Handler.responses[('POST', '/api/v2/auth/device')] = (200, {
            'device_code': 'DC', 'user_code': 'BCDF-GHJK', 'verification_uri': self.url + '/account/device',
            'verification_uri_complete': self.url + '/account/device?code=BCDF-GHJK', 'expires_in': 900, 'interval': 3})
        Handler.responses[('POST', '/api/v2/auth/device/token')] = [
            (400, {'error': 'authorization_pending'}), (400, {'error': 'slow_down'}),
            (200, {'access_token': 'A', 'refresh_token': 'R1', 'expires_in': 3600, 'account': {'handle': 'carol@b.test'}}),
            (200, {'access_token': 'B', 'refresh_token': 'R2'}), (403, {'error': 'access_denied'})]
        hs = Homeserver(self.url, allow_insecure=True)
        login = hs.start_device_login('My game')
        self.assertEqual(self.last()[3], {'client_name': 'My game'})
        self.assertNotIn('Authorization', Handler.seen[-1][2])
        self.assertEqual((login.code, login.url), ('BCDF-GHJK', self.url + '/account/device?code=BCDF-GHJK'))
        self.assertIsNone(hs.poll_device_login(login))
        self.assertIsNone(hs.poll_device_login(login))
        self.assertEqual(login.interval, 8)
        login.interval = 0.01
        self.assertEqual(hs.wait_device_login(login)['access_token'], 'A')
        self.assertEqual((hs.session, hs.account['handle']), ('A', 'carol@b.test'))
        Handler.responses[('GET', '/api/v2/profile/fields')] = [(401, {'error': 'invalid_session'}), (200, {'fields': {'pet': 'fox'}})]
        self.assertEqual(hs.profile_fields(), {'pet': 'fox'})
        self.assertEqual((Handler.seen[-2][1], json.loads(Handler.seen[-2][3])),
                         ('/api/v2/auth/device/token', {'grant_type': 'refresh_token', 'refresh_token': 'R1'}))
        self.assertEqual(hs.tokens['refresh_token'], 'R2')
        with self.assertRaises(APIError) as ctx:
            hs.poll_device_login(login)
        self.assertEqual(ctx.exception.error, 'access_denied')


class ProfileFieldTests(Base):
    def test_fields_on_both_clients(self):
        for api in (Homeserver(self.url, 'T', allow_insecure=True), Client('T', base_url=self.url, allow_insecure=True)):
            Handler.responses = {
                ('GET', '/api/v2/social/profile/l%3A5%40b.test/fields'): (200, {'id': 'l:5@b.test', 'fields': {'pet': 'cat'}}),
                ('GET', '/api/v2/profile/fields/pet'): (200, {'key': 'pet', 'value': None}),
                ('GET', '/api/v2/profile/fields/nope'): (404, {'error': 'field_not_found'})}
            self.assertEqual(api.profile_fields('l:5@b.test', fresh=True), {'pet': 'cat'})
            self.assertTrue(Handler.seen[-1][1].endswith('/fields?fresh=1'))
            self.assertIsNone(api.profile_field('pet', default='x'))
            self.assertEqual(api.profile_field('nope', default='x'), 'x')
            for value in ({'kind': 'fox'}, None, 0):
                api.set_profile_field('pet', value)
                self.assertEqual((self.last()[0], self.last()[1], self.last()[3]), ('PUT', '/api/v2/profile/fields/pet', {'value': value}))
            api.delete_profile_field('pet')
            self.assertEqual(self.last()[0], 'DELETE')

    def test_whats_new_and_badges(self):
        nk = Client('T', base_url=self.url, allow_insecure=True)
        Handler.responses = {
            ('GET', '/account/whats-new'): (200, {'entries': [{'id': 'evolving-badges', 'date': '2026-12-08', 'title': 'x', 'markdown': 'y'}], 'evolutions': []}),
            ('GET', '/badges/user/nat'): (200, {'badges': [{'name': 'Tree', 'slug': 'account_age', 'level': 6, 'max_level': 9}]}),
            ('GET', '/badges/all'): (200, {'badges': [{'name': 'Account age', 'slug': 'account_age', 'levels': []}]}),
        }
        self.assertEqual(nk.whats_new()['entries'][0]['id'], 'evolving-badges')
        nk.mark_whats_new_seen()
        self.assertEqual([(m, p, json.loads(b) if b else None) for m, p, _, b in Handler.seen[-2:]], [
            ('GET', '/account/whats-new', None), ('POST', '/account/whats-new/seen', {'ids': ['evolving-badges']})])
        nk.mark_whats_new_seen(['a'])
        self.assertEqual(json.loads(Handler.seen[-1][3]), {'ids': ['a']})
        self.assertEqual(nk.badges_of('nat')[0]['level'], 6)
        self.assertEqual(nk.badge_levels()[0]['slug'], 'account_age')

    def test_name_looks(self):
        nk = Client('T', base_url=self.url, allow_insecure=True)
        Handler.responses = {
            ('GET', '/account/cosmetics/catalog'): (200, {'fonts': [{'id': 'pacifico', 'name': 'Pacifico'}], 'effects': ['wave']}),
            ('GET', '/account/cosmetics'): (200, {'name_font': None, 'pro': True}),
            ('PATCH', '/account/cosmetics'): (200, {'success': True}),
            ('POST', '/media/video-bg'): (200, {'success': True, 'url': 'u'}),
            ('DELETE', '/media/video-bg'): (200, {'success': True}),
        }
        self.assertEqual(nk.cosmetics_catalog()['fonts'][0]['name'], 'Pacifico')
        self.assertTrue(nk.my_cosmetics()['pro'])
        nk.set_name_font('Pacifico')
        self.assertEqual(json.loads(Handler.seen[-1][3]), {'name_font': 'Pacifico'})
        nk.set_color_gradient(['#000000', '#ffffff'], angle=45)
        self.assertEqual(json.loads(Handler.seen[-1][3]), {'color_gradient': {'angle': 45, 'stops': ['#000000', '#ffffff']}})
        nk.set_name_effect(None)
        self.assertEqual(json.loads(Handler.seen[-1][3]), {'name_effect': None})
        with self.assertRaises(TypeError):
            nk.set_cosmetics(banner='x')
        self.assertEqual(nk.upload_video_bg(('a.mp4', b'1', 'video/mp4'))['url'], 'u')
        self.assertEqual(Handler.seen[-1][:2], ('POST', '/media/video-bg'))
        nk.remove_video_bg()
        self.assertEqual(Handler.seen[-1][:2], ('DELETE', '/media/video-bg'))

    def test_pro_gifts(self):
        from nookara import gift_code
        nk = Client('T', base_url=self.url, allow_insecure=True)
        code = 'AbCdEfGhJkMnPqRs'
        Handler.responses = {
            ('GET', '/gifts/price'): (200, {'price_per_week': 50, 'max_weeks': 520, 'pay': {'credits': True, 'money': 'coming_soon'}}),
            ('GET', '/gifts/mine'): (200, {'gifts': [{'code': code, 'status': 'active'}]}),
            ('POST', '/gifts'): (200, {'gift': {'code': code}, 'cost': 200}),
            ('GET', '/gifts/' + code): (200, {'code': code, 'status': 'active', 'from': {'username': 'nat'}}),
            ('POST', '/gifts/' + code + '/redeem'): (200, {'redeemed': True, 'applied_to': 'credits'}),
        }
        self.assertEqual(nk.gift_price()['price_per_week'], 50)
        self.assertEqual(nk.my_gifts()[0]['status'], 'active')
        self.assertEqual(nk.buy_gift(4)['cost'], 200)
        self.assertEqual(json.loads(Handler.seen[-1][3]), {'weeks': 4, 'pay': 'credits'})
        self.assertEqual(nk.gift_info('https://nookara.cc/gift/' + code)['from']['username'], 'nat')
        self.assertEqual(nk.redeem_gift('https://ember.nookara.cc/#/gift/' + code)['applied_to'], 'credits')
        self.assertEqual(Handler.seen[-1][:2], ('POST', '/gifts/' + code + '/redeem'))
        self.assertEqual(gift_code(code), code)
        self.assertEqual(gift_code('https://ember.nookara.cc/gift/' + code + '/'), code)
        for bad in ('https://evil.cc/gift/' + code, 'short', 'https://nookara.cc/gift/' + code + 'x', ''):
            with self.assertRaises(ValueError):
                gift_code(bad)

    def test_server_tags(self):
        nk = Client('T', base_url=self.url, allow_insecure=True)
        tag = {'id': 'abc:s1', 'sid': 's1', 'home': 'nookara.cc', 'tag': 'NK', 'icon_url': 'https://x/i.png'}
        Handler.responses = {
            ('GET', '/account/server-tag'): (200, {'server_tag': tag}),
            ('DELETE', '/account/server-tag'): (200, {'success': True, 'server_tag': None}),
            ('GET', '/ember/server-tags/abc%3As1'): (200, {'server': {**tag, 'name': 'Nook', 'joinable': True}}),
            ('PATCH', '/api/v1/servers/s1'): (200, {'server': {'tag': 'NK', 'tag_active': True}}),
            ('POST', '/api/v1/servers/s1/tag/wear'): (200, {'server_tag': tag}),
        }
        self.assertEqual(nk.my_server_tag()['server_tag']['tag'], 'NK')
        nk.clear_server_tag()
        self.assertEqual(Handler.seen[-1][:2], ('DELETE', '/account/server-tag'))
        self.assertEqual(nk.server_tag_info('abc:s1')['name'], 'Nook')
        hs = Homeserver(self.url, 'T', allow_insecure=True)
        hs.set_server_tag('nk', sid='s1')
        self.assertEqual(json.loads(Handler.seen[-1][3]), {'tag': 'nk'})
        hs.set_server_tag('', sid='s1')
        self.assertEqual(json.loads(Handler.seen[-1][3]), {'tag': None})
        self.assertEqual(hs.wear_server_tag('s1')['server_tag']['sid'], 's1')

    def test_played_games(self):
        nk = Client('T', base_url=self.url, allow_insecure=True)
        Handler.responses = {('GET', '/hyperfocus/profile/nat'): (200, {'other_games': [{'id': 'x', 'seconds': 60}]})}
        self.assertEqual(nk.games_of('nat')[0]['seconds'], 60)
        nk.played_games(), nk.hide_played_game('ab'), nk.forget_played_game('ab'), nk.forget_played_games(), nk.save_played_games(False)
        self.assertEqual([(m, p, json.loads(b) if b else None) for m, p, _, b in Handler.seen[-5:]], [
            ('GET', '/chat/games', None), ('PATCH', '/chat/games/ab', {'hidden': True}), ('DELETE', '/chat/games/ab', None),
            ('DELETE', '/chat/games', None), ('PATCH', '/chat/settings', {'save_games': False})])
        with self.assertRaises(ValueError):
            nk.forget_played_game('')


class RouteTests(Base):
    def test_social_routes_on_both_clients(self):
        for api in (Homeserver(self.url, 'T', allow_insecure=True), Client('T', base_url=self.url, allow_insecure=True)):
            Handler.seen.clear()
            api.social_add_friend('carol@b.test', message='hi')
            api.social_accept_friend('l:5@b.test')
            api.social_remove_friend('l:5@b.test')
            api.social_block('l:5@b.test')
            api.social_keys('v:2@nookara.cc', fresh=True)
            api.social_start_dm(['carol@b.test', 'dave@b.test'], name='Trio')
            api.social_add_dm_members('d1@b.test', 'erin@b.test')
            api.social_remove_dm_member('d1@b.test', 'l:9@b.test')
            api.social_rewrap('d1@b.test', 'l:5@b.test', 'k' * 22, {'41': {'e': 'x', 'i': 'y', 'w': 'z'}})
            api.social_lookup('alice')
            got = [(m, p) for m, p, _, _ in Handler.seen]
            self.assertEqual(got, [
                ('POST', '/api/v2/social/friends'), ('POST', '/api/v2/social/friends/l%3A5%40b.test/accept'),
                ('DELETE', '/api/v2/social/friends/l%3A5%40b.test'), ('POST', '/api/v2/social/blocks/l%3A5%40b.test'),
                ('GET', '/api/v2/social/keys/v%3A2%40nookara.cc?fresh=1'), ('POST', '/api/v2/social/dms'),
                ('POST', '/api/v2/social/dms/d1%40b.test/members'), ('DELETE', '/api/v2/social/dms/d1%40b.test/members/l%3A9%40b.test'),
                ('POST', '/api/v2/social/dms/d1%40b.test/rewrap'), ('GET', '/api/v2/users/lookup?handle=alice')])
            self.assertEqual(json.loads(Handler.seen[5][3]), {'members': ['carol@b.test', 'dave@b.test'], 'name': 'Trio'})
            self.assertEqual(json.loads(Handler.seen[6][3]), {'members': ['erin@b.test']})
            self.assertNotIn('Authorization', Handler.seen[-1][2])
        with self.assertRaises(ValueError):
            Client('T', base_url=self.url, allow_insecure=True).social_add_friend()

    def test_admin_and_account_helpers(self):
        hs = Homeserver(self.url, 'T', allow_insecure=True)
        hs.create_registration_invite(max_uses=3)
        hs.approve_account('l:7')
        hs.lift_hold('bad.example')
        hs.update_branding(accent='#112233')
        hs.upload_branding('icon', ('i.png', b'\x89PNG', 'image/png'))
        hs.reject_server_request('r1', reason='no')
        hs.set_password('a long new password', current_password='old password')
        hs.add_pusher('app.id', 'key/1')
        hs.remove_pusher('key/1')
        hs.buy_tier('plus', sid='s0000000001')
        hs.link_login('corp', return_to='https://nookara.cc/chat')
        got = [(m, p.split('?')[0]) for m, p, _, _ in Handler.seen]
        self.assertEqual(got, [
            ('POST', '/api/v2/homeserver/registration/invites'), ('POST', '/api/v2/homeserver/registration/pending/l%3A7/approve'),
            ('DELETE', '/api/v2/homeserver/federation/holds/bad.example'), ('PATCH', '/api/v2/homeserver/branding'),
            ('POST', '/api/v2/homeserver/branding/upload'), ('POST', '/api/v2/homeserver/server-requests/r1/reject'),
            ('POST', '/api/v2/account/password'), ('POST', '/api/v2/pushers'), ('DELETE', '/api/v2/pushers/key%2F1'),
            ('POST', '/api/v2/servers/s0000000001/tier'), ('POST', '/login/link/corp')])
        self.assertIn('kind=icon', Handler.seen[4][1])

    def test_every_new_instance_route_dispatches(self):
        hs = Homeserver(self.url, 'T', allow_insecure=True)
        bot = Homeserver(self.url, bot_token='B', allow_insecure=True)
        v2 = [op for op, r in INSTANCE_OPERATIONS.items() if r['path'].startswith(('/api/v2/', '/i/', '/.well-known/ember'))]
        self.assertGreater(len(v2), 70)
        for op in v2:
            route = INSTANCE_OPERATIONS[op]
            args = {p['name']: 'x' for p in route['params']}
            getattr(bot if route['auth'] == 'bot' else hs, op)(**args)
            self.assertEqual(Handler.seen[-1][0], route['method'], op)

    def test_nookara_payment_links_and_discovery(self):
        nk = Client('T', base_url=self.url, allow_insecure=True)
        Handler.responses[('GET', '/ember/payment-links')] = (200, {'links': [{'id': 3}]})
        self.assertEqual(nk.ember_payment_links(), [{'id': 3}])
        nk.remove_ember_payment_link(3)
        self.assertEqual(Handler.seen[-1][:2], ('DELETE', '/ember/payment-links/3'))
        self.assertEqual(nk.ember_discovery()['software'], 'ember-server')


class EmberRemoteTests(Base):
    def setUp(self):
        super().setUp()
        own = dict(DISCOVERY, accounts={'hosts_accounts': True, 'registration': 'open', 'remote_accounts': {'mode': 'all'}})
        Handler.responses.update({
            ('GET', '/.well-known/ember'): (200, own),
            ('GET', '/bonfire/instances'): (200, {'instances': [{'url': self.url}]}),
            ('POST', '/api/v2/auth/remote-token'): (200, {'token': 'JWT', 'expires_in': 3600}),
            ('POST', '/api/v2/auth/remote'): (200, {'access_token': 'RA', 'refresh_token': 'RR', 'account': {'id': 'v:2@nookara.cc', 'remote': True}}),
            ('GET', '/api/v1/servers'): (200, {'servers': [{'sid': 's1', 'address': 'cabin@b.test'}, {'sid': 's2', 'address': 'den@b.test'}]}),
        })

    def test_own_accounts_homeserver_uses_the_remote_sign_in(self):
        nk = Client('NK', base_url=self.url, allow_insecure=True)
        item = Ember(nk, allow_insecure=True).communities()[0]
        self.assertIsNone(item['error'])
        self.assertEqual([c['sid'] for c in item['communities']], ['s1', 's2'])
        paths = [(m, p, h.get('Authorization')) for m, p, h, _ in Handler.seen]
        self.assertIn(('POST', '/api/v2/auth/remote-token', 'Bearer NK'), paths)
        self.assertIn(('GET', '/api/v1/servers', 'Bearer RA'), paths)
        self.assertNotIn('/api/v1/auth/nookara', [p for _, p, _ in paths])

    def test_a_homeserver_account_as_home(self):
        nk = Client('NK', base_url=self.url, allow_insecure=True)
        home = Homeserver(self.url, 'HOME', allow_insecure=True)
        Ember(nk, allow_insecure=True, home=home).communities()
        self.assertIn(('POST', '/api/v2/auth/remote-token', 'Bearer HOME'), [(m, p, h.get('Authorization')) for m, p, h, _ in Handler.seen])

    def test_no_remote_accounts_is_still_local_accounts(self):
        Handler.responses[('GET', '/.well-known/ember')] = (200, dict(DISCOVERY, accounts={'hosts_accounts': True, 'remote_accounts': {'mode': 'none'}}))
        nk = Client('NK', base_url=self.url, allow_insecure=True)
        self.assertEqual(Ember(nk, allow_insecure=True).communities()[0]['error'], 'local_accounts')
        hs = Homeserver(self.url, allow_insecure=True)
        with self.assertRaises(ValueError):
            hs.sign_in_from(nk)


if __name__ == '__main__':
    unittest.main()
