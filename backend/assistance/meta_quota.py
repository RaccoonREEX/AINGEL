"""Shared provider-call limits. Redis failure and missing account both fail closed."""

from contextvars import ContextVar
from uuid import uuid4

from django.conf import settings
from django.core.cache import caches


class MetaQuotaError(Exception):
    pass


_account = ContextVar("aingel_provider_account", default=None)


def bind_account(user):
    _account.set(user.pk if user is not None and getattr(user, "is_authenticated", False) else None)


class ProviderQuotaAccountMiddleware:
    """Bind the authenticated session for this request, and never leak it to another one."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = _account.set(None)
        try:
            bind_account(getattr(request, "user", None))
            return self.get_response(request)
        finally:
            _account.reset(token)


_RESERVE = """
local clock = redis.call('TIME')
local now = tonumber(clock[1]) * 1000000 + tonumber(clock[2])
local windows = {60000000, 86400000000, 60000000, 86400000000}
local ttl = {61, 86401, 61, 86401}
for i = 1, 4 do redis.call('ZREMRANGEBYSCORE', KEYS[i], '-inf', now - windows[i]) end
for i = 1, 4 do
  if redis.call('ZCARD', KEYS[i]) >= tonumber(ARGV[i]) then
    if i <= 2 then return -1 else return -2 end
  end
end
for i = 1, 4 do
  redis.call('ZADD', KEYS[i], now, ARGV[5])
  redis.call('EXPIRE', KEYS[i], ttl[i])
end
return 1
"""


def reserve_meta_call(account=None):
    """Reserve one provider operation, globally and per authenticated account."""
    if not settings.PRODUCTION:
        return
    account = account if account is not None else _account.get()
    if account is None:
        raise MetaQuotaError("provider_account_required")
    try:
        cache = caches["meta_quota"]
        keys = [cache.make_key(name) for name in (
            "aingel:meta-quota:minute", "aingel:meta-quota:day",
            f"aingel:meta-quota:account:{account}:minute", f"aingel:meta-quota:account:{account}:day",
        )]
        client = cache._cache.get_client(keys[0], write=True)
        result = client.eval(_RESERVE, 4, *keys,
                             settings.AINGEL_META_LIMIT_PER_MINUTE, settings.AINGEL_META_LIMIT_PER_DAY,
                             settings.AINGEL_PROVIDER_USER_LIMIT_PER_MINUTE,
                             settings.AINGEL_PROVIDER_USER_LIMIT_PER_DAY, uuid4().hex)
    except Exception:
        raise MetaQuotaError("provider_quota_unavailable") from None
    if result == -2:
        raise MetaQuotaError("provider_account_quota_exceeded")
    if result != 1:
        raise MetaQuotaError("provider_quota_exceeded")
