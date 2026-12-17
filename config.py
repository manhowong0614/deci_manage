"""Deci configuration from DECI_* variables and instance/deci.ini."""

import configparser
import os
from pathlib import Path
from urllib.parse import quote

from dotenv import load_dotenv
from sqlalchemy import URL
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parent
DEFAULT_INI = ROOT / "instance" / "deci.ini"
load_dotenv(ROOT / ".env", override=False)


def read_ini(path):
    settings = configparser.ConfigParser(interpolation=None)
    if path.is_file():
        try:
            with path.open(encoding="utf-8-sig") as stream:
                settings.read_file(stream)
        except configparser.Error:
            # Parser exceptions can include lines containing credentials.
            raise RuntimeError(f"配置文件格式错误，请检查 {path}") from None
    return settings


def redis_url(section):
    if "DECI_REDIS_URL" in os.environ:
        return os.environ["DECI_REDIS_URL"].strip()
    host = section.get("host", "").strip()
    if not host:
        return ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    username = quote(section.get("username", ""), safe="")
    password = quote(section.get("password", ""), safe="")
    auth = f"{username}:{password}@" if username or password else ""
    port, index = int(section.get("port", 6379)), int(section.get("db", 0))
    if index < 0 or not 0 < port <= 65535:
        raise RuntimeError("请检查 [REDIS] 中的 port 和 db。")
    # The same connection caches JSON and binary recordings.
    return f"redis://{auth}{host}:{port}/{index}"


def oss_config_path():
    return Path(os.getenv("DECI_COURSE_OSS_CONFIG") or DEFAULT_INI).expanduser()


def service_settings():
    settings = read_ini(DEFAULT_INI)
    main = settings["MAIN"] if "MAIN" in settings else {}
    redis = settings["REDIS"] if "REDIS" in settings else {}
    env = os.getenv("DECI_ENV", main.get("env", "production"))
    return {
        "SECRET_KEY": os.getenv("DECI_SECRET_KEY", main.get("secret_key", "")),
        "DECI_ENV": env.strip().lower(),
        "SESSION_COOKIE_SECURE": env != "development",
        "DEBUG": settings.getboolean("MAIN", "debug", fallback=False),
        "SQLALCHEMY_ECHO": settings.getboolean("MAIN", "sql_echo", fallback=False),
        "DECI_PUBLIC_URL": main.get("url", "").strip().rstrip("/"),
        "DECI_REDIS_URL": redis_url(redis),
        "DECI_CACHE_NAMESPACE": os.getenv("DECI_CACHE_NAMESPACE", redis.get("namespace", "default")).strip(),
        "DECI_COURSE_OSS_CONFIG": str(oss_config_path()),
    }


def application_database_url(value):
    """Keep the retired shared schema accessible only to the migration tool."""
    url = make_url(value)
    if url.get_backend_name() in {"mysql", "mariadb"} and (url.database or "").strip().casefold() == "deyan":
        raise RuntimeError("得词已迁至独立库，禁止连接旧库 deyan。请检查 MySQL 配置和 DECI_DATABASE_URL。")
    return url


def database_url():
    if os.getenv("DECI_DATABASE_URL"):
        return os.environ["DECI_DATABASE_URL"]
    source = Path(os.getenv("DECI_MYSQL_CONFIG") or DEFAULT_INI).expanduser()
    if os.getenv("DECI_MYSQL_CONFIG") and not source.is_file():
        raise RuntimeError("DECI_MYSQL_CONFIG 指定的配置文件不存在。")
    settings = read_ini(source)
    if source.is_file() and not settings.get("MYSQL", "database", fallback="").strip():
        raise RuntimeError("MySQL 配置缺少 [MYSQL] 段或 database 库名。")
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
    DECI_FAMILY_TEST_IDS = os.getenv("DECI_FAMILY_TEST_IDS", "")
    DECI_CACHE_CATALOG_TTL = int(os.getenv("DECI_CACHE_CATALOG_TTL", "600"))
    DECI_CACHE_COURSE_TTL = int(os.getenv("DECI_CACHE_COURSE_TTL", "120"))
    DECI_CACHE_MEDIA_TTL = int(os.getenv("DECI_CACHE_MEDIA_TTL", "3600"))
    DECI_CDN_ORIGIN = os.getenv("DECI_CDN_ORIGIN", "").strip().rstrip("/")
    DECI_CACHE_WORD_TTL = int(os.getenv("DECI_CACHE_WORD_TTL", "3600"))
    DECI_AUDIO_BASE_URL = os.getenv("DECI_AUDIO_BASE_URL", "").strip()
    DECI_TEXTBOOK_PRONUNCIATION_DIR = os.getenv("DECI_TEXTBOOK_PRONUNCIATION_DIR", "").strip()
    DECI_CONFIG_KEY = os.getenv("DECI_CONFIG_KEY")
    DECI_REMINDER_TEMPLATE = os.getenv("DECI_REMINDER_TEMPLATE", "").strip()
    DECI_REMINDER_DATA = os.getenv("DECI_REMINDER_DATA", "")
    DECI_STATION_PAUSED = os.getenv("DECI_STATION_PAUSED", "").strip().lower() in {"1", "true", "yes"}
    DECI_DAILY_FREE_FROM = os.getenv("DECI_DAILY_FREE_FROM", "2027-01").strip()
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
    MAX_CONTENT_LENGTH = 8 * 1024 * 1024
    TRUST_PROXY_HOPS = int(os.getenv("DECI_TRUST_PROXY_HOPS", "0"))
