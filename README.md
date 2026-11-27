# Nookara SDK

Client libraries for the [Nookara](https://nookara.cc) API.

| Folder | Package | Install |
|---|---|---|
| [`python/`](python) | [`nookara`](https://pypi.org/project/nookara/) on PyPI | `pip install nookara` |
| [`node/`](node) | [`nookara`](https://www.npmjs.com/package/nookara) on npm | `npm install nookara` |

Both are generated from the same route catalogue (`python/nookara/catalogue.json`, copied to `node/catalogue/`).
Both talk to Nookara and to Ember homeservers (`Homeserver`: OAuth + PKCE sign-in, friends and end-to-end encrypted DMs
across homeservers, admin routes); the Python one also covers older Ember instances, gateways and signing.
Guides: [Python](https://nookara.cc/guides/python-sdk), [Node](https://nookara.cc/guides/node-sdk). Every route: https://nookara.cc/guides/velora-api

## Tests

```bash
cd python && python -m unittest discover -s tests -p "test_*.py"
cd node && npm test
```

Live checks against a local homeserver devstack (Nookara :3100, homeservers :4101 / :4102):
`NOOKARA_DEVSTACK=1 python python/tests/live_homeservers.py` and `NOOKARA_DEVSTACK=1 node --test node/test/live-homeservers.mjs`.

## License

MIT, see [LICENSE](LICENSE).
