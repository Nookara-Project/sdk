"""Ember server permission numbers: a role's ``permissions``, your ``server.perms``, a channel's allow / deny.

Each permission is one bit; the number is all of them added up. These turn a number into names and back.
Calculator and the full list: https://nookara.cc/docs/ember-permissions

    >>> ember_permission_names(257)
    ['SEND', 'ATTACH']
    >>> ember_permission_mask("SEND", "ATTACH")
    257

Channel permission overwrites (ember-server PROTOCOL 6.5) use snake_case names (``send_messages``, ``add_reactions``,
``manage_permissions``): ``channel_permission_names`` / ``permission_bits`` turn them into bits and back, and
``effective_channel_permissions`` works out what a member may do in a channel the way the server does.

Bits this version doesn't know come out as ``BIT_<n>`` and go back in the same way, so nothing is lost.
"""
from __future__ import annotations

# The table below is generated from ember-server's src/perms.js (VELORA scripts/ember-permissions/gen.js --sdk). Don't edit it by hand.
# gen:start
EMBER_PERMISSIONS = {
    "SEND": 1,
    "MANAGE_CHANNELS": 2,
    "MANAGE_SERVER": 4,
    "MANAGE_ROLES": 8,
    "KICK": 16,
    "BAN": 32,
    "MANAGE_MESSAGES": 64,
    "MENTION_EVERYONE": 128,
    "ATTACH": 256,
    "ADMIN": 512,
    "VIEW": 1024,
    "MANAGE_USERS": 2048,
    "UNMARKED_ALIASES": 4096,
    "CHANGE_NICKNAME": 8192,
    "MANAGE_NICKNAMES": 16384,
    "CUSTOMIZE_PROFILE": 32768,
    "ADD_REACTIONS": 65536,
    "EMBED_LINKS": 131072,
    "READ_HISTORY": 262144,
    "USE_EXTERNAL_EMOJIS": 524288,
    "PIN_MESSAGES": 1048576,
    "CONNECT": 2097152,
    "SPEAK": 4194304,
    "VIDEO": 8388608,
    "STREAM": 16777216,
    "USE_SOUNDBOARD": 33554432,
}

EMBER_PERMISSION_LABELS = {
    "SEND": "Send messages",
    "MANAGE_CHANNELS": "Manage channels",
    "MANAGE_SERVER": "Manage server",
    "MANAGE_ROLES": "Manage roles",
    "KICK": "Kick members",
    "BAN": "Ban members",
    "MANAGE_MESSAGES": "Manage messages",
    "MENTION_EVERYONE": "Mention @everyone, @here and all roles",
    "ATTACH": "Attach files",
    "ADMIN": "Administrator",
    "VIEW": "View channel",
    "MANAGE_USERS": "Manage users",
    "UNMARKED_ALIASES": "Use unmarked aliases",
    "CHANGE_NICKNAME": "Change nickname",
    "MANAGE_NICKNAMES": "Manage nicknames",
    "CUSTOMIZE_PROFILE": "Customize server profile",
    "ADD_REACTIONS": "Add reactions",
    "EMBED_LINKS": "Embed links",
    "READ_HISTORY": "Read message history",
    "USE_EXTERNAL_EMOJIS": "Use external emojis",
    "PIN_MESSAGES": "Pin messages",
    "CONNECT": "Connect",
    "SPEAK": "Speak",
    "VIDEO": "Video",
    "STREAM": "Stream",
    "USE_SOUNDBOARD": "Use soundboard",
}

EMBER_ALL_PERMISSIONS = 67107839
EMBER_CHANNEL_PERMISSIONS = 67044811
EMBER_EVERYONE_DEFAULT = 66003201
EMBER_MEMBER_DEFAULT = 65994752

# the names the API takes and shows: an overwrite's (channel) and a role's
CHANNEL_PERMISSION_NAMES = {
    "view_channel": 1024,
    "send_messages": 1,
    "attach_files": 256,
    "embed_links": 131072,
    "add_reactions": 65536,
    "mention_everyone": 128,
    "manage_messages": 64,
    "pin_messages": 1048576,
    "read_message_history": 262144,
    "use_external_emojis": 524288,
    "connect": 2097152,
    "speak": 4194304,
    "video": 8388608,
    "stream": 16777216,
    "use_soundboard": 33554432,
    "manage_channel": 2,
    "manage_permissions": 8
}
ROLE_PERMISSION_NAMES = {
    "administrator": 512,
    "manage_server": 4,
    "manage_channels": 2,
    "manage_roles": 8,
    "kick_members": 16,
    "ban_members": 32,
    "manage_users": 2048,
    "unmarked_aliases": 4096,
    "change_nickname": 8192,
    "manage_nicknames": 16384,
    "customize_profile": 32768,
    "view_channel": 1024,
    "send_messages": 1,
    "attach_files": 256,
    "embed_links": 131072,
    "add_reactions": 65536,
    "mention_everyone": 128,
    "manage_messages": 64,
    "pin_messages": 1048576,
    "read_message_history": 262144,
    "use_external_emojis": 524288,
    "connect": 2097152,
    "speak": 4194304,
    "video": 8388608,
    "stream": 16777216,
    "use_soundboard": 33554432
}
# gen:end

_ALIASES = {"SEND_MESSAGES": "SEND", "KICK_MEMBERS": "KICK", "BAN_MEMBERS": "BAN", "ATTACH_FILES": "ATTACH",
            "ADMINISTRATOR": "ADMIN", "VIEW_CHANNEL": "VIEW", "UNMARKED_ALIAS": "UNMARKED_ALIASES",
            "READ_MESSAGE_HISTORY": "READ_HISTORY", "MANAGE_CHANNEL": "MANAGE_CHANNELS", "MANAGE_PERMISSIONS": "MANAGE_ROLES"}


def _known():
    mask = 0
    for bit in EMBER_PERMISSIONS.values():
        mask |= bit
    return mask


def _number(value):
    if isinstance(value, bool):
        raise TypeError("Permissions must be a whole number, not %r" % (value,))
    if isinstance(value, int):
        number = value
    else:
        text = str(value).strip().replace("_", "")
        try:
            number = int(text, 0) if text else 0
        except ValueError:
            raise ValueError("Permissions must be a whole number, like 257: %r" % (value,)) from None
    if number < 0:
        raise ValueError("Permissions can't be negative: %r" % (value,))
    return number


def ember_permission_bit(permission):
    """``"SEND"``, ``"send messages"``, ``"Attach files"``, ``"BIT_13"`` or ``256`` -> its bit value."""
    if isinstance(permission, int) and not isinstance(permission, bool):
        if permission <= 0 or permission & (permission - 1):
            raise ValueError("Not a single permission bit: %r" % (permission,))
        return permission
    text = str(permission).strip()
    key = "_".join(text.upper().replace("-", " ").split())
    key = _ALIASES.get(key, key)
    if key in EMBER_PERMISSIONS:
        return EMBER_PERMISSIONS[key]
    for name, label in EMBER_PERMISSION_LABELS.items():
        if label.lower() == text.lower():
            return EMBER_PERMISSIONS[name]
    if key.startswith("BIT_") and key[4:].isdigit():
        return 1 << int(key[4:])
    raise ValueError("Unknown Ember permission: %r (see https://nookara.cc/docs/ember-permissions)" % (permission,))


def ember_permission_mask(*permissions):
    """Names (or bits) -> the number: ``ember_permission_mask("SEND", "ATTACH") == 257``. A single list works too."""
    if len(permissions) == 1 and isinstance(permissions[0], (list, tuple, set, frozenset)):
        permissions = tuple(permissions[0])
    mask = 0
    for p in permissions:
        mask |= ember_permission_bit(p)
    return mask


def ember_permission_names(value):
    """The number (int, or a string like ``"257"`` / ``"0x101"``) -> names, lowest bit first."""
    number = _number(value)
    names = [name for name, bit in EMBER_PERMISSIONS.items() if number & bit == bit]
    rest, bit = number & ~_known(), 0
    while rest:
        if rest & 1:
            names.append("BIT_%d" % bit)
        rest >>= 1
        bit += 1
    return names


def has_ember_permission(value, permission):
    """Does this number allow ``permission``? ADMIN counts as every permission, like the server does."""
    number, bit = _number(value), ember_permission_bit(permission)
    if number & EMBER_PERMISSIONS["ADMIN"] and bit & _known():
        return True
    return number & bit == bit


# ── channel permission overwrites (PROTOCOL 6.5) ──

# gateway events about channel permissions and what a member may see:
#   chat_perms_changed {server, channel | category}   overwrites changed (fetch the channel views again)
#   chat_message_pinned {server, channel, id, pinned} a pin, for members without Read message history (no message body)
#   chat_rtc_tracks_closed {room, tracks, reason}      Speak / Video / Stream was taken away during a call ("not_allowed")
#   chat_rtc_left {room, reason}                       reason "not_allowed": Connect was taken away, the call ended
EMBER_PERMISSION_EVENTS = ("chat_perms_changed", "chat_message_pinned", "chat_rtc_tracks_closed", "chat_rtc_left")
# error codes of the permission checks (APIError.error)
EMBER_PERMISSION_ERRORS = ("not_a_channel_permission", "invalid_permissions", "invalid_overwrite_type", "cannot_grant",
                           "role_too_high", "member_too_high", "owner_not_affected", "would_lock_you_out", "role_not_found",
                           "member_not_found", "category_not_found", "category_taken", "category_required", "no_category",
                           "no_external_emojis", "no_voice_permission", "track_kind_mismatch", "missing_access")


def is_earlier_reply(message):
    """True when a message's ``reply`` is ``{id, earlier: True}``: it answers a message from before you could read the
    channel's history, so there is no text to quote (you lack Read message history)."""
    reply = (message or {}).get("reply") if isinstance(message, dict) else None
    return isinstance(reply, dict) and bool(reply.get("earlier"))


def _names_of(bits, table):
    bits = _number(bits)
    return [name for name, bit in table.items() if bits & bit == bit]


def channel_permission_names(value):
    """Bits -> the channel names the API uses (``["send_messages", "add_reactions"]``), as in ``allow_names``."""
    return _names_of(value, CHANNEL_PERMISSION_NAMES)


def role_permission_names(value):
    """Bits -> a role's names (``permission_names`` on a role: ``administrator``, ``kick_members``, ``send_messages``...)."""
    return _names_of(value, ROLE_PERMISSION_NAMES)


def permission_bits(value):
    """A number, or a list of names (``"send_messages"``, ``"manage_permissions"``, ``"SEND"``, ``"Attach files"``) -> the
    number. ``None`` and ``[]`` are 0. Raises ``ValueError`` for a name nobody knows."""
    if value is None:
        return 0
    if isinstance(value, (int, str)) and not isinstance(value, bool) and (isinstance(value, int) or value.strip().isdigit()):
        return _number(value)
    if isinstance(value, str):
        value = [value]
    bits = 0
    for name in value:
        key = str(name).strip()
        if key in CHANNEL_PERMISSION_NAMES:
            bits |= CHANNEL_PERMISSION_NAMES[key]
        elif key in ROLE_PERMISSION_NAMES:
            bits |= ROLE_PERMISSION_NAMES[key]
        else:
            bits |= ember_permission_bit(key)
    return bits


def _role_id(role):
    return role.get("rid", role.get("id")) if isinstance(role, dict) else role


def base_permissions(roles, role_ids=(), *, is_owner=False, is_member=True):
    """A member's server permissions: @everyone OR the roles they hold. The owner and Administrator get everything
    (``EMBER_ALL_PERMISSIONS``). ``roles`` are the server's roles (``{rid, permissions, is_default}``)."""
    if not is_member:
        return 0
    if is_owner:
        return EMBER_ALL_PERMISSIONS
    held = {str(r) for r in role_ids}
    bits = 0
    for role in roles:
        if role.get("is_default") or str(_role_id(role)) in held:
            bits |= permission_bits(role.get("permissions"))
    return EMBER_ALL_PERMISSIONS if bits & EMBER_PERMISSIONS["ADMIN"] else bits


def _overwrite_map(overwrites):
    if overwrites is None:
        return {}, {}
    if isinstance(overwrites, dict):
        return {str(k): v for k, v in overwrites.items()}, {}
    roles, members = {}, {}
    for o in overwrites:
        kind = o.get("type", "role")
        key = str(o.get("id", o.get("rid")))
        (members if kind == "member" else roles)[key] = o
    return roles, members


def _ad(o):
    return permission_bits(o.get("allow")), permission_bits(o.get("deny"))


def channel_permissions(base, overwrites=None, *, everyone_id=None, role_ids=(), member=None):
    """One channel, in the server's order: the server permissions, then the @everyone overwrite (deny, then allow), then
    the overwrites of the member's roles (their denies OR'd and taken away, then their allows OR'd and given), then the
    member's own overwrite. The owner and Administrator (``base == EMBER_ALL_PERMISSIONS``) skip it.

    ``overwrites``: ``{role id: {allow, deny}}``, or the API's list ``[{type, id, allow, deny}]`` (``id`` ``"everyone"`` for
    @everyone); ``member``: the member's own ``{allow, deny}``, or their principal to look up in that list."""
    if base == EMBER_ALL_PERMISSIONS:
        return EMBER_ALL_PERMISSIONS | EMBER_PERMISSIONS["VIEW"]
    roles, members = _overwrite_map(overwrites)
    bits = base | EMBER_PERMISSIONS["VIEW"]
    everyone = roles.get(str(everyone_id)) if everyone_id is not None else None
    everyone = everyone or roles.get("everyone")
    if everyone:
        allow, deny = _ad(everyone)
        bits = (bits & ~deny) | allow
    allow = deny = 0
    for rid in role_ids:
        o = roles.get(str(rid))
        if o and str(rid) != str(everyone_id):
            a, d = _ad(o)
            allow, deny = allow | a, deny | d
    bits = (bits & ~deny) | allow
    if isinstance(member, str):
        member = members.get(member)
    if member:
        a, d = _ad(member)
        bits = (bits & ~d) | a
    return bits


def can_view_channel(base, channel_bits):
    """Seeing a channel: Administrator, server-level Manage channels (so they can fix it) or View channel there."""
    return (base == EMBER_ALL_PERMISSIONS or base & (EMBER_PERMISSIONS["ADMIN"] | EMBER_PERMISSIONS["MANAGE_CHANNELS"]) != 0
            or channel_bits & EMBER_PERMISSIONS["VIEW"] != 0)


def effective_channel_permissions(roles, overwrites, *, role_ids=(), member_id=None, is_owner=False):
    """What a member may do in a channel, from the API's shapes: ``roles`` = the server's roles, ``overwrites`` = the
    channel's ``permission_overwrites`` (or ``GET .../overwrites`` ``overwrites``), ``role_ids`` = the rids the member holds,
    ``member_id`` = their principal. Returns ``{allow, names, view, server, server_names}`` like the server's
    effective-permissions route (``allow``: channel bits only, 0 when hidden; ``bits``: everything ``channel_permissions`` gave)."""
    everyone = next((_role_id(r) for r in roles if r.get("is_default")), None)
    base = base_permissions(roles, role_ids, is_owner=is_owner)
    bits = channel_permissions(base, overwrites, everyone_id=everyone, role_ids=role_ids, member=member_id)
    view = can_view_channel(base, bits)
    allow = bits & EMBER_CHANNEL_PERMISSIONS if view else 0   # like the server: channel bits only, nothing when hidden
    return {"allow": allow, "names": channel_permission_names(allow), "view": view, "bits": bits,
            "server": base, "server_names": role_permission_names(base)}
