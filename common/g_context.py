# -*- coding: utf-8 -*-

from contextvars import ContextVar

logid = ContextVar('logid', default=None)
ori_way = ContextVar('ori_way', default=None)
sinfo = ContextVar('sinfo', default=None)
req_handler = ContextVar('req_handler', default=None)
req_start_at = ContextVar('req_start_at', default=None)
