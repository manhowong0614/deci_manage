import random
import string


def gen_nonce_str(length=32):
    """指定位数随机字符串"""

    char = string.ascii_letters + string.digits
    return "".join(random.choice(char) for _ in range(length))


def dict_slice(dict_data, start, end):
    """dict切片"""

    keys = dict_data.keys()
    ret = {}
    for k in list(keys)[start:end]:
        ret[k] = dict_data[k]
    return ret
