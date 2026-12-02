import io
import re
import secrets

import click
from flask import abort, g, redirect, render_template, request, send_file, url_for
from flask.cli import with_appcontext
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy.exc import IntegrityError

from deyan.library import library
from deyan.models import Learner, PersonalProfile
from deyan.routes import authenticated
from ext import db


AVATARS = dict(zip((f'cartoon-{i:02d}' for i in range(1, 11)), (
    '橘子同学', '星星同学', '青柠同学', '云朵同学', '莓果同学',
    '橡果同学', '海风同学', '小太阳', '薄荷同学', '月亮同学',
)))
AVATAR_LIMIT = 1024 * 1024
AVATAR_FORMATS = ('PNG', 'JPEG', 'WEBP')


@click.command('init-personal-profiles')
@with_appcontext
def init_personal_profiles():
    PersonalProfile.__table__.create(db.engine, checkfirst=True)
    click.echo('Learner personal profiles ready.')


def normalize_avatar(upload):
    data = upload.read(AVATAR_LIMIT + 1)
    if len(data) > AVATAR_LIMIT:
        raise ValueError('头像图片不能超过 1 MB。')
    try:
        with Image.open(io.BytesIO(data), formats=AVATAR_FORMATS) as source:
            if max(source.size) > 4096 or getattr(source, 'is_animated', False):
                raise ValueError
            image = ImageOps.exif_transpose(source).convert('RGBA')
            image = ImageOps.fit(image, (256, 256), Image.Resampling.LANCZOS)
            image.info.clear()
            output = io.BytesIO()
            image.save(output, format='WEBP', quality=86)
            return output.getvalue()
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError('请上传有效的 PNG、JPEG 或 WEBP 静态图片，宽和高均不能超过 4096 像素。') from exc


@library.route('/profile/personal', methods=['GET', 'POST'])
@authenticated
def personal_profile():
    panel = request.args.get('panel') == '1'
    profile = g.learner.personal_profile
    values = dict(nickname=g.learner.nickname, username=(profile.username or '') if profile else '',
                  bio=profile.bio if profile else '', avatar=profile.avatar if profile else 'default')

    def page(error='', status=200):
        return render_template('library/personal.html', values=values, avatars=AVATARS,
                               profile_error=error, profile_panel=panel), status

    if request.method == 'GET':
        return page()
    values = {name: request.form.get(name, default).strip() for name, default in values.items()}
    if not 1 <= len(values['nickname']) <= 30 or any(ord(c) < 32 for c in values['nickname']):
        return page('昵称需为 1–30 个字符，不能包含换行或制表符。', 400)
    if values['username'] and not re.fullmatch(r'[A-Za-z0-9_]{3,20}', values['username']):
        return page('用户名可留空，或填写 3–20 位英文字母、数字和下划线。', 400)
    if len(values['bio']) > 140:
        return page('个人简介不能超过 140 个字符。', 400)
    avatar = values['avatar']
    upload = request.files.get('avatar_file')
    image = None
    if upload and upload.filename:
        try:
            image = normalize_avatar(upload)
        except ValueError as exc:
            return page(str(exc), 400)
        avatar = 'custom'
    elif avatar not in AVATARS and avatar not in ('default', 'custom'):
        return page('请选择系统默认头像、卡通头像或上传图片。', 400)

    # Serialize writes for this account without touching the login or learning role.
    db.session.execute(db.select(Learner.id).where(Learner.id == g.learner.id).with_for_update()).scalar_one()
    profile = db.session.get(PersonalProfile, g.learner.id, with_for_update=True, populate_existing=True)
    if avatar == 'custom' and image is None and not (profile and profile.avatar == 'custom' and profile.avatar_version):
        return page('请先选择要上传的头像图片。', 400)
    if profile is None:
        profile = PersonalProfile(learner_id=g.learner.id)
        db.session.add(profile)
    g.learner.nickname = values['nickname']
    profile.username = values['username'].lower() or None
    profile.bio = values['bio']
    profile.avatar = avatar
    if image is not None:
        profile.avatar_image = image
        profile.avatar_version = secrets.token_hex(16)
    elif avatar != 'custom':
        profile.avatar_image = None
        profile.avatar_version = None
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return page('这个用户名已被使用，请换一个。', 409)
    return redirect(url_for('library.personal_profile', panel=1 if panel else None, saved=1))


@library.get('/avatars/<int:learner_id>/<version>.webp')
@authenticated
def custom_avatar(learner_id, version):
    if not re.fullmatch(r'[0-9a-f]{32}', version):
        abort(404)
    image = db.session.scalar(db.select(PersonalProfile.avatar_image).where(
        PersonalProfile.learner_id == learner_id, PersonalProfile.avatar == 'custom',
        PersonalProfile.avatar_version == version))
    if image is None:
        abort(404)
    return send_file(io.BytesIO(image), mimetype='image/webp')
