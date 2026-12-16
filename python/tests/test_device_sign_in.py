import pytest

import nookara
from nookara import client as C


def test_device_sign_in_polls_until_approved(monkeypatch):
    calls, waits, script = [], [], [("err", "authorization_pending"), ("err", "slow_down"), ("ok", None)]

    def fake_request(self, method, path, json=None, auth=True, **kw):
        calls.append((path, json, auth))
        if path == "/auth/device/code":
            return {"device_code": "secret", "user_code": "ABCD-EFGH", "verification_uri": "https://nookara.cc/device",
                    "verification_uri_complete": "https://nookara.cc/device?code=ABCD-EFGH", "expires_in": 600, "interval": 5}
        kind, error = script.pop(0)
        if kind == "err":
            raise C.APIError(400, {"error": error})
        return {"token": "devtok", "scopes": 21}

    monkeypatch.setattr(C.Client, "request", fake_request)
    shown = []
    got = nookara.device_sign_in("app_" + "a" * 20, device_name="my-vps (Linux)", on_code=shown.append, sleep=waits.append)
    assert got == ("devtok", 21)
    assert shown[0]["user_code"] == "ABCD-EFGH" and "device_code" not in shown[0]
    assert waits == [5, 5, 10]
    assert calls[0] == ("/auth/device/code", {"app_id": "app_" + "a" * 20, "device_name": "my-vps (Linux)"}, False)
    assert calls[-1][1] == {"device_code": "secret"} and calls[-1][2] is False


@pytest.mark.parametrize("error", ["access_denied", "expired_token"])
def test_device_sign_in_stops_on_denied_or_expired(monkeypatch, error):
    def fake_request(self, method, path, json=None, auth=True, **kw):
        if path == "/auth/device/code":
            return {"device_code": "s", "user_code": "ABCD-EFGH", "verification_uri": "u", "expires_in": 600, "interval": 5}
        raise C.APIError(400, {"error": error})

    monkeypatch.setattr(C.Client, "request", fake_request)
    with pytest.raises(C.APIError) as e:
        nookara.device_sign_in("app_" + "a" * 20, on_code=lambda c: None, sleep=lambda s: None)
    assert e.value.error == error
    with pytest.raises(ValueError):
        nookara.device_sign_in("nope")
