"""Look at Nookara-hosted Ember servers you owned (needs Chat).

Nookara hosting is retired: the hosted servers moved to the nookara.cc homeserver with their addresses kept, so
hosting_plans() warns and new servers are made on a homeserver (see homeserver.py).
"""
import os

from nookara import Client

nookara = Client(os.environ["NOOKARA_TOKEN"])
for plan in nookara.hosting_plans()["plans"]:
    print(plan["id"], plan["price_credits"], plan["period"])
for server in nookara.hosting_servers()["servers"]:
    print(server["url"], server["plan"], server["billing"], server["paid_until"])
