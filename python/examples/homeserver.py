"""Sign in to an Ember homeserver on its own page (OAuth + PKCE), list friends and DMs, then use a server there.

    python homeserver.py b.example

A tiny local web server catches the redirect. The homeserver must allow this redirect address: its ember_clients
include http://localhost by default only in development, so point REDIRECT at a page of a client it allows when
trying a real homeserver. The tokens are kept in homeserver-tokens.json; keep that file private.
"""
import http.server
import json
import sys
import webbrowser
from pathlib import Path

from nookara import Homeserver

REDIRECT = "http://localhost:8765/auth/callback.html"
TOKENS = Path("homeserver-tokens.json")

hs = Homeserver.from_domain(sys.argv[1] if len(sys.argv) > 1 else "nookara.cc",
                            on_tokens=lambda t: TOKENS.write_text(json.dumps(t)))
if TOKENS.exists():
    saved = json.loads(TOKENS.read_text())
    hs.refresh_token = saved.get("refresh_token")
    hs.refresh()
else:
    got = {}

    class Callback(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            got["url"] = "http://localhost:8765" + self.path
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"Signed in. You can close this tab.")

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 8765), Callback)
    login = hs.start_login(REDIRECT)
    webbrowser.open(login.url)
    while "url" not in got:
        server.handle_request()
    hs.finish_login(login, got["url"])

print("Signed in as", hs.account and hs.account["handle"])
print("Friends:", [f["handle"] for f in hs.social_friends()["friends"]])
for dm in hs.social_dms()["dms"]:
    # every DM is end-to-end encrypted: its messages are sealed envelopes your client opens with its keys
    print("DM", dm["id"], [m["handle"] for m in dm["members"]], "unread", dm["unread"])
for server in hs.joined_communities():
    print("Server", server.get("address"), server["name"])
