"""Independent Deyan configuration; never read legacy settings."""
import configparser
import os
from pathlib import Path
from dotenv import load_dotenv
from sqlalchemy import URL

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / '.env', override=False)
settings = configparser.ConfigParser(interpolation=None)
settings.read(ROOT / 'instance' / 'deyan.ini', encoding='utf-8-sig')


def database_url():
    if os.getenv('DEYAN_DATABASE_URL'):
        return os.environ['DEYAN_DATABASE_URL']
    mysql_config = settings
    if source := os.getenv('DEYAN_MYSQL_CONFIG'):
        mysql_config = configparser.ConfigParser(interpolation=None)
        with Path(source).expanduser().open(encoding='utf-8-sig') as stream:
            mysql_config.read_file(stream)
        if not mysql_config.has_section('MYSQL'):
            raise RuntimeError('指定的 MySQL 配置缺少 [MYSQL] 段。')
    sql = mysql_config['MYSQL'] if mysql_config.has_section('MYSQL') else {}
    return URL.create('mysql+pymysql', username=sql.get('user', 'deyan'), password=sql.get('password', ''),
                      host=sql.get('host', '127.0.0.1'), port=int(sql.get('port', 3306)),
                      database=sql.get('database', 'deyan'), query={'charset': 'utf8mb4'})


def wechat_setting(name):
    return os.getenv('DEYAN_WECHAT_'+name.upper()) or settings.get('WECHAT', name, fallback='').strip()


class Config:
    DECI_AUDIO_BASE_URL = os.getenv("DECI_AUDIO_BASE_URL", "").strip()
    DECI_CONFIG_KEY = os.getenv('DECI_CONFIG_KEY')
    TIMED_EXAM_SECONDS = max(1,min(600,int(os.getenv('DEYAN_TIMED_EXAM_MINUTES','120'))))*60
    WRITING_AI_URL = os.getenv('DEYAN_WRITING_AI_URL','').strip()
    WRITING_AI_KEY = os.getenv('DEYAN_WRITING_AI_KEY','').strip()
    WRITING_AI_MODEL = os.getenv('DEYAN_WRITING_AI_MODEL','').strip()
    WECHAT_ENABLED = wechat_setting('enabled').lower() in ('1', 'true', 'yes', 'on')
    WECHAT_CALLBACK_ENABLED = wechat_setting('callback_enabled').lower() in ('1', 'true', 'yes', 'on')
    WECHAT_APP_ID = wechat_setting('app_id')
    WECHAT_APP_SECRET = wechat_setting('app_secret')
    WECHAT_TOKEN = wechat_setting('token')
    WECHAT_ENCODING_AES_KEY = wechat_setting('encoding_aes_key')
    SECRET_KEY = os.getenv('DEYAN_SECRET_KEY', '')
    SQLALCHEMY_DATABASE_URI = database_url()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {'pool_pre_ping': True, 'pool_recycle': 1800, 'hide_parameters': True,
                                 'connect_args': {'connect_timeout': 8}}
    SESSION_COOKIE_NAME = 'deyan_session'
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = 'Lax'
    SESSION_COOKIE_SECURE = os.getenv('DEYAN_ENV', 'production') != 'development'
    MAX_CONTENT_LENGTH = 8 * 1024 * 1024
    TRUST_PROXY_HOPS = int(os.getenv('DEYAN_TRUST_PROXY_HOPS', '0'))
