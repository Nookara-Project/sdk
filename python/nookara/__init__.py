"""Nookara's Python SDK. Tokens are intentionally excluded from repr and logs."""
from ._origin import normalize_origin
from ._version import __version__
from .ember import Ember
from .homeserver import (DeviceLogin, Homeserver, HomeserverLogin, discover_homeserver, format_address, invite_link,
                         is_nookara_account, nookara_id, parse_address, parse_invite_link, pkce_pair)
from .social import SocialAPI
from .botpayments import (BotClient, BuyerError, InvalidBotToken, InvalidPaymentRequest, MerchantUnavailable, NotCancellable,
                          OrderConflict, PaymentError, PaymentInProgress, PaymentNotFound, PaymentRateLimited,
                          PaymentTimeout, is_paid)
from .botdms import DM_REFUSALS, DMRefused, dm_channel_id, dm_user_id, is_dm_event
from .botprogram import BotProgram
from .client import APIError, AppLinkLogin, Client, ScopeError, TransportError, gift_code, device_sign_in, login, login_app, shown_name, start_app_link_login
from .e2ee import EncryptedDMs, KeyChanged
from .instance import Instance, execute_webhook, make_alias
from .instance_gateway import BotGateway, InstanceGateway
from .plugin import EmberPlugin, PluginError, plugin_identity
from .realtime import GAME_EVENT_TYPES, NOTIFICATION_EVENT_TYPES, RealtimeClient
from .scopes import (EMBER_APP_MASK, DEFAULT_OFF, INSTANCE_SCOPES, SCOPE_LABELS, SCOPES, has_scope, scope_bit,
                     scope_mask, scope_names)
from .ember_permissions import (EMBER_ALL_PERMISSIONS, EMBER_CHANNEL_PERMISSIONS, EMBER_EVERYONE_DEFAULT, EMBER_PERMISSION_LABELS,
                                EMBER_PERMISSIONS, ember_permission_bit, ember_permission_mask, ember_permission_names,
                                has_ember_permission, EMBER_MEMBER_DEFAULT, CHANNEL_PERMISSION_NAMES, ROLE_PERMISSION_NAMES,
                                channel_permission_names, role_permission_names, permission_bits, base_permissions,
                                channel_permissions, can_view_channel, effective_channel_permissions,
                                EMBER_PERMISSION_EVENTS, EMBER_PERMISSION_ERRORS, is_earlier_reply)
from .mentions import (channel_mention, mention, mentions_user, message_link, parse_mentions, parse_message_link,
                       plain_text, role_mention)
from .signing import Signer, verify_message

__all__ = ["EmberPlugin", "PluginError", "plugin_identity", "EncryptedDMs", "KeyChanged", "APIError", "ScopeError", "Client", "TransportError", "RealtimeClient", "GAME_EVENT_TYPES", "NOTIFICATION_EVENT_TYPES",
           "login", "login_app", "device_sign_in", "start_app_link_login", "AppLinkLogin", "shown_name", "gift_code",
           "BotClient", "PaymentError", "InvalidBotToken", "MerchantUnavailable", "InvalidPaymentRequest", "BuyerError",
           "OrderConflict", "PaymentInProgress", "NotCancellable", "PaymentNotFound", "PaymentRateLimited", "PaymentTimeout",
           "is_paid", "Instance", "InstanceGateway", "BotGateway", "Ember", "BotProgram", "Signer", "verify_message",
           "execute_webhook", "make_alias", "normalize_origin", "SCOPES", "SCOPE_LABELS", "DEFAULT_OFF", "INSTANCE_SCOPES",
           "EMBER_APP_MASK", "scope_mask", "scope_names", "scope_bit", "has_scope",
           "DMRefused", "DM_REFUSALS", "dm_channel_id", "dm_user_id", "is_dm_event",
           "EMBER_PERMISSIONS", "EMBER_PERMISSION_LABELS", "EMBER_ALL_PERMISSIONS", "EMBER_CHANNEL_PERMISSIONS", "EMBER_EVERYONE_DEFAULT",
           "ember_permission_bit", "ember_permission_mask", "ember_permission_names", "has_ember_permission",
           "EMBER_MEMBER_DEFAULT", "CHANNEL_PERMISSION_NAMES", "ROLE_PERMISSION_NAMES", "channel_permission_names",
           "role_permission_names", "permission_bits", "base_permissions", "channel_permissions", "can_view_channel",
           "effective_channel_permissions", "EMBER_PERMISSION_EVENTS", "EMBER_PERMISSION_ERRORS", "is_earlier_reply",
           "mention", "channel_mention", "role_mention", "parse_mentions", "mentions_user", "plain_text",
           "message_link", "parse_message_link",
           "Homeserver", "HomeserverLogin", "DeviceLogin", "SocialAPI", "discover_homeserver", "parse_address", "format_address",
           "invite_link", "parse_invite_link", "nookara_id", "is_nookara_account", "pkce_pair"]
