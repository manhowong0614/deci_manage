# -*- coding: utf-8 -*-

import os
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from common.utils.hashlib import md5_text


PERM_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'instance', 'secrets', 'http-certs')


def _write_to_disk(file_dir, file_content):
    with open(file_dir, 'w') as fd:
        fd.write(file_content)


class HttpClient(object):
    """Http client class for send request"""

    @staticmethod
    def curl_req(method, url, *args, **kwargs):
        method = method.lower()
        if not hasattr(requests, method):
            raise ValueError(f"method: {method} is not allowed!")

        try_count = kwargs.pop("try_count", 2)
        with requests.session() as s:
            retry = Retry(try_count, backoff_factor=0.1)
            s.mount('http://', HTTPAdapter(max_retries=retry))
            s.mount('https://', HTTPAdapter(max_retries=retry))
            HttpClient.ext_params(kwargs)
            return getattr(s, method)(url, *args, **kwargs)

    @staticmethod
    def ext_params(kwargs):
        if "byte_cert" in kwargs:
            os.makedirs(PERM_DIR, exist_ok=True)
            _cert, _key = kwargs.pop("byte_cert")
            md5_cert_dir = os.path.join(PERM_DIR, f"{md5_text(_cert).hexdigest()}.cert")
            md5_key_dir = os.path.join(PERM_DIR, f"{md5_text(_key).hexdigest()}.key")
            kwargs['cert'] = (md5_cert_dir, md5_key_dir)
            if not os.path.exists(md5_cert_dir):
                _write_to_disk(md5_cert_dir, _cert)
            if not os.path.exists(md5_key_dir):
                _write_to_disk(md5_key_dir, _key)

    @staticmethod
    def get(url, *args, **kwargs):
        return HttpClient.curl_req("get", url, *args, **kwargs)

    @staticmethod
    def post(url, *args, **kwargs):
        return HttpClient.curl_req("post", url, *args, **kwargs)

    @staticmethod
    def put(url, *args, **kwargs):
        return HttpClient.curl_req("put", url, *args, **kwargs)

    @staticmethod
    def delete(url, *args, **kwargs):
        return HttpClient.curl_req("delete", url, *args, **kwargs)

    @staticmethod
    def patch(url, *args, **kwargs):
        return HttpClient.curl_req("patch", url, *args, **kwargs)

    @staticmethod
    def head(url, *args, **kwargs):
        return HttpClient.curl_req("head", url, *args, **kwargs)

    @staticmethod
    def options(url, *args, **kwargs):
        return HttpClient.curl_req("options", url, *args, **kwargs)
