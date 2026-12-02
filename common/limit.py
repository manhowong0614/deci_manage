# -*- coding: utf-8 -*-

import types
from functools import wraps
from cachetools import TTLCache

request_rate_cache = TTLCache(maxsize=5000, ttl=0.5)


def is_too_quickly(key):
    """ 请求速率是否过快"""
    ret = key in request_rate_cache
    request_rate_cache.setdefault(key, 1)
    return ret


class Profiled:
    def __init__(self, func):
        wraps(func)(self)

    def __call__(self, *args, **kwargs):
        return self.__wrapped__(*args, **kwargs)

    def __get__(self, instance, cls):
        if instance is None:
            return self
        else:
            return types.MethodType(self, instance)
