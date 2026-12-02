"""Local integration connection to the named Deyan schema."""
import configparser
from pathlib import Path

from sqlalchemy.engine import URL

SOURCE = Path.home()/'hd_justice_manage'/'instance'/'config.ini'


def mysql_url():
    cfg = configparser.ConfigParser(interpolation=None)
    with SOURCE.open(encoding='utf-8-sig') as stream:
        cfg.read_file(stream)
    mysql = cfg['MYSQL']
    return URL.create('mysql+pymysql', username=mysql['user'], password=mysql['password'],
                      host=mysql['host'], port=mysql.getint('port', 3306), database='deyan',
                      query={'charset':'utf8mb4'})
