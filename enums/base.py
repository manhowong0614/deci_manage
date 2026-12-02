from enum import Enum
from typing import List


class BaseEnum(Enum):
    @classmethod
    def reverse(cls, raw=False):
        if raw:
            reverse = dict((i.value, i) for i in cls)
        else:
            reverse = dict((i.value, i.name) for i in cls)
        return reverse

    @classmethod
    def to_mapper(cls, val):
        for i in cls:
            if i.value == val:
                return i

    @classmethod
    def to_dict(cls, lower=False):
        """转为字典

        Args:
            lower (bool, optional): [是否转小写]. Defaults to False.

        Returns:
            [type]: [description]
        """
        if lower:
            return dict((i.name.lower(), i.value) for i in cls)
        return dict((i.name, i.value) for i in cls)

    @classmethod
    def to_list(cls):
        _list = [
            {
                "id": value,
                "name": cls.t(value)
            } for value in cls.values()
        ]
        return _list

    @classmethod
    def values(cls) -> List:
        """返回所有value

        Returns:
            [type]: [description]
        """

        return [i.value for i in cls]

    @classmethod
    def names(cls, lower=False) -> List:
        """返回所有keys

        Args:
            lower (bool, optional): [是否转小写]. Defaults to False.

        Returns:
            List: [description]
        """
        if lower:
            return [i.name.lower() for i in cls]
        return [i.name for i in cls]
