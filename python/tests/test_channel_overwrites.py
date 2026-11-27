"""Channel permission overwrites (ember-server PROTOCOL 6.5): the bit table, names both ways, the resolution (the same
rows as ember-server's test/overwrites.test.js and test/perms.test.js) and the overwrite routes."""
import json
import sys
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))
sys.path.insert(0, str(Path(__file__).parent))
from nookara import (EMBER_ALL_PERMISSIONS, EMBER_EVERYONE_DEFAULT, EMBER_MEMBER_DEFAULT, EMBER_PERMISSIONS as P,  # noqa: E402
                     Homeserver, base_permissions, can_view_channel, channel_permission_names, channel_permissions,
                     effective_channel_permissions, ember_permission_bit, permission_bits, role_permission_names,
                     EMBER_PERMISSION_ERRORS, EMBER_PERMISSION_EVENTS, is_earlier_reply)
from test_homeserver import Handler  # noqa: E402


def ow(entries):
    return {str(k): v for k, v in entries}


class ResolutionTests(unittest.TestCase):
    def test_bit_table_matches_the_server(self):
        self.assertEqual((P['ADD_REACTIONS'], P['USE_SOUNDBOARD']), (1 << 16, 1 << 25))
        self.assertEqual(EMBER_ALL_PERMISSIONS, 67108863 & ~P['VIEW'])
        self.assertEqual(EMBER_EVERYONE_DEFAULT, P['SEND'] | P['ATTACH'] | P['CHANGE_NICKNAME'] | EMBER_MEMBER_DEFAULT)
        self.assertEqual(ember_permission_bit('read_message_history'), P['READ_HISTORY'])
        self.assertEqual(ember_permission_bit('manage_permissions'), P['MANAGE_ROLES'])

    def test_names_both_ways(self):
        self.assertEqual(channel_permission_names(P['SEND'] | P['CONNECT']), ['send_messages', 'connect'])
        self.assertEqual(permission_bits(['send_messages', 'manage_permissions']), P['SEND'] | P['MANAGE_ROLES'])
        self.assertEqual(permission_bits(['kick_members', 'Attach files', 'SEND']), P['KICK'] | P['ATTACH'] | P['SEND'])
        self.assertEqual(permission_bits('257'), 257)
        self.assertEqual(permission_bits(None), 0)
        with self.assertRaises(ValueError):
            permission_bits(['flying'])
        self.assertIn('add_reactions', role_permission_names(EMBER_EVERYONE_DEFAULT))
        self.assertNotIn('manage_permissions', role_permission_names(EMBER_ALL_PERMISSIONS))

    def test_the_servers_matrix(self):
        roles = [{'id': 1, 'permissions': EMBER_EVERYONE_DEFAULT, 'is_default': 1}, {'id': 2, 'permissions': 0},
                 {'id': 3, 'permissions': 0}, {'id': 4, 'permissions': P['ADMIN']}]
        overwrites = ow([(1, {'allow': 0, 'deny': P['SEND'] | P['ADD_REACTIONS']}), (2, {'allow': P['SEND'], 'deny': P['ATTACH']}),
                         (3, {'allow': P['ATTACH'], 'deny': P['EMBED_LINKS']})])

        def ch(ids, member=None):
            return channel_permissions(base_permissions(roles, ids), overwrites, everyone_id=1, role_ids=ids, member=member)
        rows = [
            ([], None, P['SEND'], False), ([], None, P['ADD_REACTIONS'], False), ([], None, P['ATTACH'], True),
            ([2], None, P['SEND'], True), ([2], None, P['ATTACH'], False), ([2, 3], None, P['ATTACH'], True),  # role allow wins
            ([3], None, P['EMBED_LINKS'], False), ([2], {'allow': 0, 'deny': P['SEND']}, P['SEND'], False),  # member deny wins
            ([], {'allow': P['ADD_REACTIONS'], 'deny': 0}, P['ADD_REACTIONS'], True), ([2], {'allow': P['ATTACH'], 'deny': 0}, P['ATTACH'], True),
            ([], {'allow': 0, 'deny': P['VIEW']}, P['VIEW'], False),
        ]
        for ids, member, bit, want in rows:
            self.assertEqual(ch(ids, member) & bit == bit, want, (ids, member, channel_permission_names(bit)))
        self.assertEqual(ch([4], {'allow': 0, 'deny': P['VIEW'] | P['SEND']}), EMBER_ALL_PERMISSIONS | P['VIEW'])
        owner = base_permissions(roles, (), is_owner=True)
        self.assertEqual(channel_permissions(owner, overwrites, everyone_id=1, member={'allow': 0, 'deny': P['VIEW']}),
                         EMBER_ALL_PERMISSIONS | P['VIEW'])

    def test_perms_test_rows(self):
        everyone = {'id': 1, 'permissions': EMBER_EVERYONE_DEFAULT, 'is_default': 1}
        mod = {'id': 2, 'permissions': P['KICK'] | P['MANAGE_MESSAGES']}
        speaker = {'id': 3, 'permissions': P['MENTION_EVERYONE']}
        admin = {'id': 4, 'permissions': P['ADMIN']}
        roles = [everyone, speaker, mod, admin]
        self.assertEqual(base_permissions(roles, (), is_owner=True), EMBER_ALL_PERMISSIONS)
        self.assertEqual(base_permissions(roles, (), is_member=False), 0)
        self.assertEqual(base_permissions(roles, [2, 3]), EMBER_EVERYONE_DEFAULT | P['KICK'] | P['MANAGE_MESSAGES'] | P['MENTION_EVERYONE'])
        self.assertEqual(base_permissions(roles, [4]), EMBER_ALL_PERMISSIONS)
        o = ow([(1, {'allow': 0, 'deny': P['VIEW']}), (3, {'allow': P['VIEW'], 'deny': 0})])
        self.assertFalse(can_view_channel(base_permissions(roles, []), channel_permissions(base_permissions(roles, []), o, everyone_id=1)))
        b3 = base_permissions(roles, [3])
        self.assertTrue(can_view_channel(b3, channel_permissions(b3, o, everyone_id=1, role_ids=[3])))
        o = ow([(1, {'allow': 0, 'deny': P['SEND']}), (2, {'allow': P['SEND'], 'deny': 0}), (3, {'allow': 0, 'deny': P['SEND']})])
        self.assertEqual(channel_permissions(base_permissions(roles, [2, 3]), o, everyone_id=1, role_ids=[2, 3]) & P['SEND'], P['SEND'])
        self.assertEqual(channel_permissions(base_permissions(roles, [3]), o, everyone_id=1, role_ids=[3]) & P['SEND'], 0)
        manage = [everyone, {'id': 9, 'permissions': P['MANAGE_CHANNELS']}]
        b = base_permissions(manage, [9])
        cp = channel_permissions(b, ow([(1, {'allow': 0, 'deny': P['VIEW']})]), everyone_id=1, role_ids=[9])
        self.assertEqual(cp & P['VIEW'], 0)
        self.assertTrue(can_view_channel(b, cp))   # Manage channels always sees, to fix it

    def test_from_the_api_shapes(self):
        roles = [{'rid': 'r0000000000', 'permissions': EMBER_EVERYONE_DEFAULT, 'is_default': True},
                 {'rid': 'rmods000000', 'permissions': P['MANAGE_MESSAGES']}]
        overwrites = [{'type': 'role', 'id': 'r0000000000', 'allow': 0, 'deny': ['add_reactions', 'send_messages']},
                      {'type': 'role', 'id': 'rmods000000', 'allow': ['send_messages'], 'deny': 0},
                      {'type': 'member', 'id': 'l:5@b.test', 'allow': ['add_reactions'], 'deny': 0}]
        plain = effective_channel_permissions(roles, overwrites, member_id='l:9')
        self.assertEqual((plain['view'], 'send_messages' in plain['names'], 'add_reactions' in plain['names']), (True, False, False))
        amy = effective_channel_permissions(roles, overwrites, member_id='l:5@b.test')
        self.assertIn('add_reactions', amy['names'])
        mod = effective_channel_permissions(roles, overwrites, role_ids=['rmods000000'])
        self.assertIn('send_messages', mod['names'])
        alias = [{'type': 'role', 'id': 'everyone', 'allow': 0, 'deny': ['view_channel']}]
        self.assertFalse(effective_channel_permissions(roles, alias)['view'])
        self.assertTrue(effective_channel_permissions([{'rid': 'r', 'permissions': P['MANAGE_CHANNELS'], 'is_default': True}], alias)['view'])


class RouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f'http://127.0.0.1:{cls.server.server_port}'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def test_overwrite_routes(self):
        Handler.seen.clear()
        Handler.responses = {}
        hs = Homeserver(self.url, 'T', allow_insecure=True)
        hs.user = {'id': 'l:5@b.test'}
        sid = 's0000000001'
        hs.channel_overwrites('c1', sid=sid)
        hs.set_channel_overwrite('c1', 'member', 'l:5@b.test', deny=['add_reactions'], sid=sid)
        hs.remove_channel_overwrite('c1', 'role', 'everyone', sid=sid)
        hs.replace_channel_overwrites('c1', [{'type': 'role', 'id': 'everyone', 'allow': 0, 'deny': ['view_channel']}], sid=sid)
        hs.sync_channel_overwrites('c1', sid=sid)
        hs.set_category_overwrite('Voice Rooms', 'role', 'rmods', allow=['speak'], sid=sid)
        hs.remove_category_overwrite('Voice Rooms', 'role', 'rmods', sid=sid)
        hs.effective_permissions('c1', sid=sid)
        hs.permission_table()
        hs.set_role_permissions('rmods', ['kick_members', 'send_messages'], sid=sid)
        got = [(m, p) for m, p, _, _ in Handler.seen]
        base = f'/api/v1/servers/{sid}'
        self.assertEqual(got, [
            ('GET', base + '/channels/c1/overwrites'), ('PUT', base + '/channels/c1/overwrites/member/l%3A5%40b.test'),
            ('DELETE', base + '/channels/c1/overwrites/role/everyone'), ('PUT', base + '/channels/c1/overwrites'),
            ('POST', base + '/channels/c1/overwrites/sync'), ('PUT', base + '/categories/Voice%20Rooms/overwrites/role/rmods'),
            ('DELETE', base + '/categories/Voice%20Rooms/overwrites/role/rmods'), ('GET', base + '/channels/c1/permissions/l%3A5%40b.test'),
            ('GET', '/api/v1/permissions'), ('PATCH', base + '/roles/rmods')])
        self.assertEqual(json.loads(Handler.seen[1][3]), {'allow': 0, 'deny': ['add_reactions']})
        self.assertEqual(json.loads(Handler.seen[-1][3]), {'permissions': ['kick_members', 'send_messages'], 'full_permissions': True})
        self.assertNotIn('Authorization', Handler.seen[-2][2])


class FoldInTests(RouteTests):
    def test_category_rename_layout_events(self):
        Handler.seen.clear()
        Handler.responses = {}
        hs = Homeserver(self.url, 'T', allow_insecure=True)
        hs.rename_category('Text Channels', 'Chat', sid='s1')
        hs.set_layout(['Chat', 'Voice'], renames={'Voice Rooms': 'Voice'}, sid='s1')
        self.assertEqual([(m, p) for m, p, _, _ in Handler.seen],
                         [('PUT', '/api/v1/servers/s1/categories/Text%20Channels'), ('PUT', '/api/v1/servers/s1/layout')])
        self.assertEqual(json.loads(Handler.seen[0][3]), {'name': 'Chat'})
        self.assertEqual(json.loads(Handler.seen[1][3]), {'categories': ['Chat', 'Voice'], 'renames': {'Voice Rooms': 'Voice'}})
        self.assertTrue(is_earlier_reply({'reply': {'id': '41', 'earlier': True}}))
        self.assertFalse(is_earlier_reply({'reply': {'id': '41', 'body': 'hi'}}))
        self.assertFalse(is_earlier_reply({'reply': None}))
        self.assertIn('chat_message_pinned', EMBER_PERMISSION_EVENTS)
        for code in ('track_kind_mismatch', 'no_voice_permission', 'missing_access', 'category_taken'):
            self.assertIn(code, EMBER_PERMISSION_ERRORS)


if __name__ == '__main__':
    unittest.main()
