# -*- coding: utf-8 -*-

from enum import Enum


class BaseStatusEnum(Enum):
    ineffective = 0
    effective = 1


class DeviceTypeEnum(Enum):
    MYSQL = 1
    REDIS = 2


class DelayTypeEnum(Enum):
    MINUTES_1 = "delay-1m"
    MINUTES_5 = "delay-5m"
    MINUTES_15 = "delay-15m"
    MINUTES_30 = "delay-30m"
    HOURS_1 = "delay-1h"
    HOURS_12 = "delay-12h"
    DAYS_1 = "delay-1d"

    @classmethod
    def to_ts(cls, delay_type):
        return {
            cls.MINUTES_1: 60,
            cls.MINUTES_5: 300,
            cls.MINUTES_15: 900,
            cls.MINUTES_30: 1800,
            cls.HOURS_1: 3600,
            cls.HOURS_12: 43200,
            cls.DAYS_1: 86400
        }[delay_type]
