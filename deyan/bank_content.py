"""Input formats for shared exam papers, their attachments and answer sheets."""
import io
import re
import unicodedata
from pathlib import PurePosixPath
from zipfile import BadZipFile, ZipFile

from deyan.models import BankFile

CATEGORIES = {'exam':'历年真题', 'mock':'模拟卷', 'special':'专项练习'}
RIGHTS = {'personal':'仅限个人学习', 'original':'原创',
          'open':'明确开放许可', 'domain':'公有领域', 'licensed':'已获公开传播授权'}
SECTIONS = {'papers':('exam','mock'), 'specials':('special',)}
SECTION_NAMES = {'specials':'题型专项', 'papers':'真题模拟'}
MAX_QUESTIONS = 160
MIMES = {'pdf':'application/pdf', 'docx':'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
         'txt':'text/plain', 'mp3':'audio/mpeg'}


def check_rights(category, rights, source, public, confirmed, platform=False):
    if category not in CATEGORIES or rights not in RIGHTS or len(source) > 600:
        raise ValueError('请核对资料类别、来源和使用权限。')
    if not public:
        return
    if not confirmed or rights == 'personal' or not source.strip():
        raise ValueError('公开前请填写来源和许可说明，选择公开依据并确认分享权利。')
    if category == 'exam' and (rights == 'original' or (platform and rights not in ('open','domain'))):
        raise ValueError('平台真题须有开放许可或公有领域依据。个人分享真题也可填写已取得的公开传播授权。')


def form_rows(form):
    rows = form.getlist('item_row')
    if len(rows)>MAX_QUESTIONS or len(set(rows))!=len(rows) or any(not re.fullmatch(r'[0-9]{1,5}', row) for row in rows):
        raise ValueError('答题卡题号无效或超过 160 题。')
    return [{field:form.get('item_'+row+'_'+field, '').strip()
             for field in ('type','stem','choices','key','explanation')} for row in rows]


def answer_sheet(form):
    keys = re.sub(r'[\s,，、]+', '', form.get('choice_key','')).upper()
    if len(keys)>MAX_QUESTIONS or not re.fullmatch(r'[A-D?]*',keys):
        raise ValueError('批量选择题支持 A–D，未知答案填写 ?。每份答题卡最多 160 题。')
    questions = [dict(type='choice', stem=f'原卷第 {i} 题', options=list('ABCD'),
                      answer=None if k=='?' else ord(k)-65, explanation='') for i,k in enumerate(keys,1)]
    for row in form_rows(form):
        kind, stem, key = row['type'], row['stem'], row['key']
        if kind not in ('choice','blank','written') or not stem or len(stem)>2000 or len(row['explanation'])>2000 or len(key)>4000:
            raise ValueError('请填写有效题型和题干。题干与解析各限 2000 字，参考答案限 4000 字。')
        q = dict(type=kind,stem=stem,explanation=row['explanation'])
        if kind == 'choice':
            options = [line.strip() for line in row['choices'].splitlines() if line.strip()]
            if not 2 <= len(options) <= 12 or any(len(option)>1000 for option in options):
                raise ValueError('每道选择题需有 2–12 个选项，每项最多 1000 字。')
            letter = key.upper()
            if letter and (not re.fullmatch('[A-L]',letter) or ord(letter)-65>=len(options)):
                raise ValueError('选择题答案填写对应选项的字母，或留空供自行核对。')
            q.update(options=options, answer=ord(letter)-65 if letter else None)
        elif kind == 'blank':
            q['accepted'] = [v.strip() for v in key.split('|') if v.strip()]
        else:
            q['reference'] = key
        questions.append(q)
    if len(questions)>MAX_QUESTIONS:
        raise ValueError('每份答题卡最多 160 题。')
    return questions or [dict(type='written',stem='请按原题题号填写你的作答。',reference='',explanation='')]


def is_graded(q):
    kind = q.get('type','choice')
    return (kind=='choice' and q.get('answer') is not None) or (kind=='blank' and bool(q.get('accepted')))


def normalize_answer(value):
    return ' '.join(unicodedata.normalize('NFKC',value).split()).casefold()


def mark(q, value):
    if not is_graded(q):
        return None
    if q.get('type','choice') == 'choice':
        return value == q['answer']
    return normalize_answer(value) in {normalize_answer(answer) for answer in q['accepted']}


LISTENING_AUDIO = {'audio':'整卷录音','audio1':'第一节录音','audio2':'第二节录音'}


def upload_file(upload, slot):
    if not upload or not upload.filename:
        return None
    name = PurePosixPath(upload.filename.replace('\\','/')).name.strip()
    ext = name.rsplit('.',1)[-1].lower()
    if len(name)>150 or any(ord(ch)<32 for ch in name) or ext not in (('mp3',) if slot in LISTENING_AUDIO else ('pdf','docx','txt')):
        raise ValueError('原题支持 PDF、DOCX 和 UTF-8 TXT，听力支持 MP3。文件名最多 150 字。')
    data = upload.stream.read(6*1024*1024+1)
    if not data or len(data)>6*1024*1024:
        raise ValueError('附件不能为空，每个文件最多 6 MB。')
    valid = True
    if ext == 'pdf':
        valid = data.startswith(b'%PDF-')
    elif ext == 'docx':
        try:
            with ZipFile(io.BytesIO(data)) as archive:
                names = set(archive.namelist())
                valid = {'[Content_Types].xml','word/document.xml'} <= names and 'word/vbaProject.bin' not in names
        except BadZipFile:
            valid = False
    elif ext == 'mp3':
        valid = data.startswith(b'ID3') or (len(data)>1 and data[0]==255 and data[1]&224==224)
    else:
        try:
            valid = '\0' not in data.decode('utf-8-sig')
        except UnicodeDecodeError:
            valid = False
    if not valid:
        raise ValueError('文件内容与所选格式不符，请重新选择。')
    return BankFile(slot=slot,name=name,mime=MIMES[ext],data=data)
