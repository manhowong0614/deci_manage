"""Initialize Deci tables and issue a token for a dedicated local frontend tester."""
import os
from pathlib import Path
import sys
import secrets
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
sys.path.append(str(next(Path.home().glob('.cache/codex-runtimes/*/dependencies/python/lib/python*/site-packages'))))
from app import create_app
from config import database_url
from sqlalchemy.engine import make_url
from sqlalchemy import text
from deci.api import signer
from deyan.accounts import new_learner
from ext import db
os.umask(0o077)
folder=root/'instance'
key=folder/'deci-mysql-local.secret'
if not key.exists():
    with key.open('x') as out:
        out.write(secrets.token_urlsafe(48))
url=make_url(database_url())
assert url.get_backend_name()=='mysql' and url.database=='deyan'
app=create_app({'SECRET_KEY':key.read_text(),'SQLALCHEMY_DATABASE_URI':url})
result=app.test_cli_runner().invoke(args=['init-deci'])
if result.exit_code: raise RuntimeError('init-deci failed') from result.exception
print(result.output.strip())
with app.app_context():
    # A new unique test identity avoids signing in as a pre-existing real account.
    user=new_learner('得词前端联调','student',email='deci-frontend-'+secrets.token_hex(8)+'@localhost.invalid')
    token=signer().dumps(dict(role='learner',id=user.id))
    db.session.commit()
    (folder/'deci-local-token.txt').write_text(token+'\n')
    print('Dedicated frontend test token refreshed')
