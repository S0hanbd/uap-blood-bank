import hashlib

from django.conf import settings
from django.core.cache import cache


def make_key(scope, value):
    digest = hashlib.sha256(f'{settings.SECRET_KEY}:{value}'.encode()).hexdigest()
    return f'{scope}:{digest}'


def over_limit(key, limit):
    return cache.get(key, 0) >= limit


def record(key, seconds):
    # shortcut: adding and incrementing the counter is not atomic.
    if not cache.add(key, 1, timeout=seconds):
        cache.incr(key)
        # incr() resets the expiry to the 5-minute default, so set the window again.
        cache.touch(key, seconds)


def client_ip(request):
    forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if settings.TRUST_X_FORWARDED_FOR and forwarded_for:
        return forwarded_for.rsplit(',', 1)[-1].strip()
    return request.META.get('REMOTE_ADDR')