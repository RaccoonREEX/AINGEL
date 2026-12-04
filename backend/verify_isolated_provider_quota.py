"""Run only against the explicitly named, disposable Redis test container."""
import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

assert os.environ.get("AINGEL_ISOLATED_QUOTA_REDIS") == "redis://aingel-provider-test-redis:6379/15"
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
import django
django.setup()
from django.test import override_settings
from assistance.meta_quota import MetaQuotaError, reserve_meta_call

prefix = "isolated-test-" + uuid4().hex
cache = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"},
         "meta_quota": {"BACKEND": "django.core.cache.backends.redis.RedisCache",
                        "LOCATION": os.environ["AINGEL_ISOLATED_QUOTA_REDIS"], "KEY_PREFIX": prefix}}

def attempt(account):
    try:
        reserve_meta_call(account=account)
        return "ok"
    except MetaQuotaError as exc:
        return str(exc)

with override_settings(PRODUCTION=True, CACHES=cache, AINGEL_META_LIMIT_PER_MINUTE=10,
                       AINGEL_META_LIMIT_PER_DAY=100, AINGEL_PROVIDER_USER_LIMIT_PER_MINUTE=3,
                       AINGEL_PROVIDER_USER_LIMIT_PER_DAY=50):
    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(attempt, [101] * 16))
    assert results.count("ok") == 3, results
    assert results.count("provider_account_quota_exceeded") == 13, results
    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(attempt, range(200, 216)))
    assert results.count("ok") == 7, results
    assert results.count("provider_quota_exceeded") == 9, results
    assert attempt(999) == "provider_quota_exceeded"
    print("PASS: atomic per-account quota, global quota, isolation and no over-admission")

bad_cache = dict(cache)
bad_cache["meta_quota"] = {**cache["meta_quota"], "LOCATION": "redis://unavailable-quota-test:6379/15"}
with override_settings(PRODUCTION=True, CACHES=bad_cache):
    assert attempt(1) == "provider_quota_unavailable"
    print("PASS: Redis failure denies provider calls")
