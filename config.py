"""Deci configuration from DECI_* variables and instance/deci.ini."""

import configparser
import os
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import URL

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env", override=False)


def database_url():
    if os.getenv("DECI_DATABASE_URL"):
        return os.environ["DECI_DATABASE_URL"]
    settings = configparser.ConfigParser(interpolation=None)
    source = Path(os.getenv("DECI_MYSQL_CONFIG", str(ROOT / "instance" / "deci.ini"))).expanduser()
    if os.getenv("DECI_MYSQL_CONFIG") and not source.is_file():
        raise RuntimeError("DECI_MYSQL_CONFIG 指定的配置文件不存在。")
    if source.is_file():
        with source.open(encoding="utf-8-sig") as stream:
            settings.read_file(stream)
        if not settings.has_section("MYSQL"):
            raise RuntimeError("MySQL 配置缺少 [MYSQL] 段。")
    sql = settings["MYSQL"] if settings.has_section("MYSQL") else {}
    return URL.create(
        "mysql+pymysql",
        username=sql.get("user", "deci"),
        password=sql.get("password", ""),
        host=sql.get("host", "127.0.0.1"),
        port=int(sql.get("port", 3306)),
        database=sql.get("database", "deci"),
        query={"charset": "utf8mb4"},
    )


class Config:
    DECI_REDIS_URL = os.getenv("DECI_REDIS_URL", "").strip()
    DECI_CACHE_NAMESPACE = os.getenv("DECI_CACHE_NAMESPACE", "default").strip()
    DECI_CACHE_CATALOG_TTL = int(os.getenv("DECI_CACHE_CATALOG_TTL", "600"))
    DECI_CACHE_WORD_TTL = int(os.getenv("DECI_CACHE_WORD_TTL", "3600"))
    DECI_AUDIO_BASE_URL = os.getenv("DECI_AUDIO_BASE_URL", "").strip()
    DECI_TEXTBOOK_PRONUNCIATION_DIR = os.getenv("DECI_TEXTBOOK_PRONUNCIATION_DIR", "").strip()
    DECI_CONFIG_KEY = os.getenv("DECI_CONFIG_KEY")
    DECI_REMINDER_TEMPLATE = os.getenv("DECI_REMINDER_TEMPLATE", "").strip()
    DECI_REMINDER_DATA = os.getenv("DECI_REMINDER_DATA", "")
    DECI_STATION_PAUSED = os.getenv("DECI_STATION_PAUSED", "").strip().lower() in {"1", "true", "yes"}
    DECI_DAILY_FREE_FROM = os.getenv("DECI_DAILY_FREE_FROM", "2027-01").strip()
    SECRET_KEY = os.getenv("DECI_SECRET_KEY", "")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
        "pool_recycle": 1800,
        "hide_parameters": True,
        "connect_args": {"connect_timeout": 8},
    }
    SESSION_COOKIE_NAME = "deci_session"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.getenv("DECI_ENV", "production") != "development"
    MAX_CONTENT_LENGTH = 8 * 1024 * 1024
    TRUST_PROXY_HOPS = int(os.getenv("DECI_TRUST_PROXY_HOPS", "0"))
