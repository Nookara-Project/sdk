"""EmberPlugin (ember-server PROTOCOL 18) against a scripted socket, and the poll, forum and dynamic channel routes."""
import asyncio
import base64
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1]))
sys.path.insert(0, str(Path(__file__).parent))
from nookara import APIError, EmberPlugin, Instance, PluginError, plugin_identity  # noqa: E402
from test_instance import FakeSocket  # noqa: E402

try:
    from cryptography.hazmat.primitives.serialization import load_der_public_key
except ImportError:
    load_der_public_key = None

HELLO = {'op': 'hello', 'd': {'v': 2, 'nonce': 'n0nce', 'heartbeat_ms': 30000}}
CHANNEL = {'cid': 'c1', 'name': 'lunch', 'state': {}, 'drawn': False}


def after(op, reply):
    def step(log):
        for frame in log:
            if frame.get('op') == op:
                return reply(frame) if callable(reply) else reply
        return None
    return step


READY = after('identify', {'op': 'ready', 'd': {'v': 2, 'channels': [dict(CHANNEL)], 'linked': None, 'limits': {}}})


@unittest.skipUnless(load_der_public_key, 'needs cryptography')
class PluginTests(unittest.IsolatedAsyncioTestCase):
    def plugin(self, script, log, **kwargs):
        async def connect(url):
            self.url = url
            return FakeSocket(script, log)
        return EmberPlugin('https://chat.example', app={'id': 'lunch', 'name': 'Lunch'}, name='Votes', connect=connect, reconnect=False, **kwargs)

    async def test_signs_in_with_its_key_and_draws(self):
        log, acted = [], asyncio.Event()
        script = [HELLO, READY, after('view.set', lambda f: {'op': 'ok', 'id': f['id'], 'd': {}}),
                  {'op': 'action', 'd': {'req': 'r1', 'channel': 'c1', 'id': 'go', 'values': {'a': 1}, 'user': {'id': 'l:1'}}}]
        with tempfile.TemporaryDirectory() as folder:
            key = str(Path(folder) / 'p.pem')
            plugin = self.plugin(script, log, key_file=key)
            self.assertEqual(self.plugin([], [], key_file=key).iid, plugin.iid)  # (the file is who it is)

        @plugin.on_channel
        async def draw(channel):
            await plugin.show(channel['cid'], {'mode': 'ui', 'body': []})

        @plugin.on_action
        def pressed(action):
            self.assertEqual(action['channel']['name'], 'lunch')
            acted.set()
            return {'toast': 'ok'}
        async with plugin:
            await asyncio.wait_for(acted.wait(), 5)
            await asyncio.sleep(0.05)
        self.assertEqual(self.url, 'wss://chat.example/plugin-gateway?v=2')
        who = log[0]['d']
        spki = base64.b64decode(who['key'])
        self.assertEqual(plugin_identity(spki), (plugin.iid, plugin.tag))
        load_der_public_key(spki).verify(base64.b64decode(who['sig']), f'bonfire-gw-v1|n0nce|{plugin.iid}'.encode())
        drawn = next(f for f in log if f['op'] == 'view.set')
        self.assertEqual(drawn['d'], {'channel': 'c1', 'view': {'mode': 'ui', 'body': []}})  # (no user: for everyone)
        self.assertEqual(next(f for f in log if f['op'] == 'action.result')['d'], {'ok': True, 'toast': 'ok', 'req': 'r1'})
        self.assertEqual(log[-1]['op'], 'offline')

    async def test_a_mistake_says_where_and_a_broken_handler_still_answers(self):
        log = []
        script = [HELLO, READY, after('view.set', lambda f: {'op': 'error', 'id': f['id'], 'd': {'code': 'bad_view', 'message': 'nope', 'path': 'view.body[0]'}}),
                  {'op': 'action', 'd': {'req': 'r2', 'channel': 'c1', 'id': 'x', 'values': {}}}]
        plugin, seen = self.plugin(script, log), []
        plugin.on('problem', seen.append)

        @plugin.on_action
        def pressed(action):
            raise RuntimeError('oops')
        async with plugin:
            with self.assertRaises(PluginError) as e:
                await plugin.show('c1', {'mode': 'ui', 'body': [{}]}, user='l:1')
            await asyncio.sleep(0.05)
        self.assertEqual((e.exception.error, e.exception.path, str(e.exception)), ('bad_view', 'view.body[0]', 'nope'))
        self.assertEqual(next(f for f in log if f['op'] == 'action.result')['d']['ok'], False)

    async def test_replaced_is_final(self):
        plugin = self.plugin([HELLO, 4006], [])
        plugin.reconnect = True
        with self.assertRaises(APIError) as e:
            async with plugin:
                pass
        self.assertEqual(e.exception.error, 'replaced')


class RouteTests(unittest.TestCase):
    def test_polls_forums_dynamic_and_bot_parts(self):
        calls = []

        def request(self, method, path, *, json=None, query=None, **kw):
            calls.append((method, path, json))
            return {'poll': {}, 'answers': [], 'posts': [], 'plugins': []}
        with mock.patch.object(Instance, 'request', request):
            chat = Instance('https://chat.example', 's')
            chat.send_poll('c1', 'Eat?', ['a', 'b'], minutes=None)
            chat.vote('9', 2)
            chat.vote('9')
            chat.poll_voters('9')
            chat.end_poll('9')
            chat.forum_posts('c2')
            chat.create_post('c2', 'Title', 'Hi', tags=['t1'])
            chat.press('c3', 'go', values={'a': 1})
            chat.press_message('9', 'go', value='x')
            chat.link_plugin('g1', cid='c3', sid='s1')
            chat.set_channel_plugin('c3', None)
            bot = Instance('https://chat.example', bot_token='T')
            bot.bot_send('5', 'Hi', ui=[{'type': 'divider'}])
            bot.bot_edit('5', '9', ui=None)
            bot.bot_answer({'id': '1', 'token': 'tok'}, toast='ok')
        A = '/api/v1'
        self.assertEqual(calls, [
            ('POST', f'{A}/channels/c1/messages', {'message': 'Eat?', 'reply_to': None, 'attachments': [], 'poll': {'answers': ['a', 'b'], 'multiple': False, 'anonymous': False, 'duration': None}}),
            ('PUT', f'{A}/messages/9/poll/vote', {'answers': [2]}), ('PUT', f'{A}/messages/9/poll/vote', {'answers': []}),
            ('GET', f'{A}/messages/9/poll/voters', None), ('POST', f'{A}/messages/9/poll/end', None), ('GET', f'{A}/channels/c2/posts', None),
            ('POST', f'{A}/channels/c2/posts', {'name': 'Title', 'message': 'Hi', 'tags': ['t1']}),
            ('POST', f'{A}/dynamic/channels/c3/action', {'id': 'go', 'value': None, 'values': {'a': 1}}),
            ('POST', f'{A}/dynamic/messages/9/action', {'id': 'go', 'value': 'x', 'values': {}}),
            ('POST', f'{A}/plugins/connected/g1/link', {'sid': 's1', 'cid': 'c3'}), ('PATCH', f'{A}/channels/c3', {'config': {'plugin': None}}),
            ('POST', '/bot/v1/channels/5/messages', {'content': 'Hi', 'ui': [{'type': 'divider'}]}), ('PATCH', '/bot/v1/channels/5/messages/9', {'ui': None}),
            ('POST', '/bot/v1/interactions/1/tok/callback', {'type': 6, 'data': {'toast': 'ok'}})])


if __name__ == '__main__':
    unittest.main()
