"""Friends, profiles, keys, end-to-end encrypted DMs and reports across Ember homeservers (PROTOCOL 4c / 4d).

Shared by ``Homeserver`` and Nookara's ``Client``: both serve these routes under ``/api/v2``.
"""
from __future__ import annotations

from urllib.parse import quote

__all__ = ['SocialAPI']


def _q(value):
    value = str(value)
    if not value or value in ('.', '..'):
        raise ValueError('Path parameters cannot be empty or dot segments')
    return quote(value, safe='')


def _body(**fields):
    return {k: v for k, v in fields.items() if v is not None}


class SocialAPI:
    """Friends, profiles, keys, DMs and reports across homeservers (``<api_url>/social``, PROTOCOL 4c / 4d).

    Mixed into ``Homeserver`` and Nookara's ``Client`` (Nookara serves the same routes at ``/api/v2`` for Nookara
    accounts). Ids are stable ids (``l:5@b.example``, ``v:2@nookara.cc``); handles are ``name@domain``.
    Every DM is end-to-end encrypted: post ``enc`` envelopes your client sealed to ``/api/v1/channels/<channel>/messages``
    on the DM's host (``dm["host_origin"]``), never plain text.
    """
    _social_base = '/api/v2'

    def _s(self, method, path, **kw):
        return self.request(method, self._social_base + path, **kw)

    def social_lookup(self, handle):
        """Find an account of this homeserver by handle (``alice`` or ``alice@<this domain>``): ``{id, handle,
        display_name, avatar_url}``. Public. ``404 user_not_found`` / ``wrong_homeserver``."""
        return self._s('GET', '/users/lookup', query={'handle': handle}, auth=False)

    def social_friends(self):
        """``{friends, incoming, outgoing, blocked}``; friends carry ``presence: {status}`` when it is known."""
        return self._s('GET', '/social/friends')

    def social_add_friend(self, handle=None, *, id=None, message=None):
        """Ask someone to be friends, here or on another homeserver (``"carol@b.example"``). ``{status, friend}``."""
        if not handle and not id:
            raise ValueError('Pass a handle or id=')
        return self._s('POST', '/social/friends', json=_body(handle=handle, id=id, message=message))

    def social_accept_friend(self, id):
        return self._s('POST', '/social/friends/' + _q(id) + '/accept')

    def social_remove_friend(self, id):
        """Unfriend, take a request back or turn one down. Answers the lists again."""
        return self._s('DELETE', '/social/friends/' + _q(id))

    def social_block(self, id):
        return self._s('POST', '/social/blocks/' + _q(id))

    def social_unblock(self, id):
        return self._s('DELETE', '/social/blocks/' + _q(id))

    def social_profile(self, id):
        """``{profile: {id, handle, display_name, avatar_url, bio, pronouns, banner_url, color, presence, updated_at}}``
        (``stale: True`` when only an old copy of another homeserver's account could be had)."""
        return self._s('GET', '/social/profile/' + _q(id))

    # custom profile fields (0.11.0)
    def profile_fields(self, id=None, *, fresh=False):
        """Custom profile fields as ``{key: value}``: your own, or someone's by stable id (``"l:5@b.example"``, also on
        another homeserver; ``fresh=True`` asks theirs again instead of using the copy kept for a few minutes)."""
        if id is None:
            return self._s('GET', '/profile/fields')['fields']
        return self._s('GET', '/social/profile/' + _q(id) + '/fields', query={'fresh': 1} if fresh else None)['fields']

    def profile_field(self, key, id=None, default=None):
        """One field's value (yours, or someone's by stable id), or ``default`` when it is not there."""
        from .client import APIError   # (client.py imports this module)
        try:
            if id is None:
                return self._s('GET', '/profile/fields/' + _q(key))['value']
            return self._s('GET', '/social/profile/' + _q(id) + '/fields/' + _q(key))['value']
        except APIError as exc:
            if exc.error == 'field_not_found':
                return default
            raise

    def set_profile_field(self, key, value):
        """Save a field on your profile, kept by your homeserver and readable by anyone who can see your profile.
        ``value`` is anything JSON can hold. Keys start with a small letter and hold small letters, digits, ``_``, ``.``
        and ``-`` (put your own domain in front: ``"net.example.pet"``). At most 100 fields and 32 KiB together.
        Errors: ``invalid_field_key``, ``invalid_field_value``, ``too_many_fields``, ``profile_too_large``, ``rate_limited``."""
        return self._s('PUT', '/profile/fields/' + _q(key), json={'value': value})

    def delete_profile_field(self, key):
        """Remove a field from your profile (``404 field_not_found`` when there is none)."""
        return self._s('DELETE', '/profile/fields/' + _q(key))

    def social_keys(self, id, *, fresh=False):
        """An account's nke1 key document (PROTOCOL 4c.6). Check ``owner``, kids and ``clients_sig`` before sealing to
        it; ``fresh=True`` asks the account's homeserver again (after ``409 stale_keys``)."""
        return self._s('GET', '/social/keys/' + _q(id), query={'fresh': 1} if fresh else None)

    def social_dms(self):
        """``{dms: [...]}``: DMs hosted here that you are in, and pointers to ones hosted elsewhere (``hosted_here``
        False: sign in to ``host_origin`` with a remote token to open them). Each has ``e2ee: True``."""
        return self._s('GET', '/social/dms')

    def social_dm(self, id):
        return self._s('GET', '/social/dms/' + _q(id))

    def social_start_dm(self, members, *, member_ids=None, name=None, group=None):
        """Start a DM (hosted on your homeserver): ``members`` are handles. One other member is a two-person DM (an
        existing one comes back with ``created: False``); more, or ``group=True``, make a group (10 at most).
        ``403 dm_not_allowed {member}`` when someone's DM privacy says no."""
        if isinstance(members, str):
            members = [members]
        return self._s('POST', '/social/dms', json=_body(members=list(members), member_ids=member_ids, name=name, group=group))

    def social_rename_dm(self, id, name):
        """Rename a group (any member)."""
        return self._s('PATCH', '/social/dms/' + _q(id), json={'name': name})

    def social_add_dm_members(self, id, members, *, member_ids=None):
        """Add people to a group (its owner). They get what is sent from then on."""
        if isinstance(members, str):
            members = [members]
        return self._s('POST', '/social/dms/' + _q(id) + '/members', json=_body(members=list(members), member_ids=member_ids))

    def social_remove_dm_member(self, id, member):
        """Remove someone from a group (its owner)."""
        return self._s('DELETE', '/social/dms/' + _q(id) + '/members/' + _q(member))

    def social_leave_dm(self, id):
        """Leave a group (a two-person DM cannot be left: ``400 not_a_group``)."""
        return self._s('POST', '/social/dms/' + _q(id) + '/leave')

    def social_read_dm(self, id):
        return self._s('POST', '/social/dms/' + _q(id) + '/read')

    def social_rewrap_list(self, id, member, kid):
        """Messages you may wrap again for ``member``'s key ``kid`` (after a key change): ``{member, kid, messages, more}``."""
        return self._s('GET', '/social/dms/' + _q(id) + '/rewrap', query={'member': member, 'kid': kid})

    def social_rewrap(self, id, member, kid, wraps):
        """Add wraps ``{message_id: {e, i, w}}`` (at most 500) -> ``{added, skipped}``."""
        return self._s('POST', '/social/dms/' + _q(id) + '/rewrap', json={'member': member, 'kid': kid, 'wraps': wraps})

    def social_e2ee_me(self):
        """Your DM keys on your home (``/social/e2ee/me``): ``{id, owner, passcode_rules, has, ...}``. A homeserver only
        takes passphrases (12+ characters, Argon2id); Nookara also takes PINs."""
        return self._s('GET', '/social/e2ee/me')

    def social_report(self, message, revealed_key, reason, *, details=None, context=None):
        """Report one DM message to whoever manages its sender (PROTOCOL 4d.4): ``message`` is ``{dm, id, from,
        envelope}``, ``revealed_key`` that message's key (base64url). ``409 report_elsewhere {url}``: send it there."""
        return self._s('POST', '/social/reports', json=_body(message=message, revealed_key=revealed_key, reason=reason,
                                                             details=details, context=context))
