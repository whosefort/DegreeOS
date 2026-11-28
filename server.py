"""Приложение FastAPI. Запуск: python3 server.py"""
import os
from contextlib import contextmanager, asynccontextmanager
import hashlib
import time
import json
from fastapi import FastAPI, Request, BackgroundTasks
from starlette.staticfiles import StaticFiles
from starlette.responses import Response, RedirectResponse
from starlette.datastructures import UploadFile
from starlette.concurrency import run_in_threadpool
import ai_review
import accounts
from i18n import t as _t, lang_of, LANGS, CONTENT_EN, LABELS_EN
import contextvars
CURRENT_LANG=contextvars.ContextVar('lang',default='en')
import html
import re
import secrets
import sqlite3
import random
from pathlib import Path
from datetime import date
from urllib.parse import urlsplit, parse_qs, urlencode

ROOT = Path(__file__).resolve().parent
DB = os.environ.get('PASSPORT_DB', str(ROOT / 'passport.sqlite3'))
ROLES = {'anna':'Марина Тихонова', 'strategy':'Игорь Сенин', 'finance':'Олег Громов', 'employer':'Елена Крылова'}
DEMO_KIND = {'anna':'student', 'strategy':'lecturer', 'finance':'lecturer', 'employer':'employer'}
from competencies import COURSES, SKILLS, TREE, seed_sql, seed_demo_students
CATALOG_QUERY = """SELECT * FROM profiles p WHERE published=1 AND EXISTS
    (SELECT 1 FROM apps WHERE student=p.id AND status=?)"""
PROJECT_EXAMPLE = {
    'kind':'Хакатон','direction':'IT','skill':'SQL','format':'Командная работа',
    'project':'DegreeOS: каталог опубликованных паспортов','period':'Ноябрь 2026',
    'claim':'Проверила условия выборки для каталога: в результат попадает профиль с включённой публикацией и хотя бы одним подтверждением.',
    'others':'В учебном сценарии остальные участники отвечали за интерфейс и развёртывание.',
    'fragment':'server.py, Cabinet.show: SQL-запрос каталога, фильтр published и подзапрос EXISTS.',
    'work_text':CATALOG_QUERY+'\n\nПараметр статуса: Подтверждено.\nКонтроль: опубликованный профиль с подтверждением виден; после отзыва публикации исчезает.',
}
TYPES = ['Предмет ВШБ','Курсовая','Хакатон','Кейс-чемпионат','Другой проект']
TEAM = 'Командная работа'
IND = 'Индивидуальная работа'
PENDING, RETURNED, OK, NO, WAIT = 'На проверке','Нужно уточнение','Подтверждено','Отклонено','Ожидает эксперта'
LEVELS={1:'Beginner',2:'Intermediate',3:'Advanced'}
LEVEL_RU={1:'Начальный',2:'Средний',3:'Сильный'}

@contextmanager
def connect():
    db = sqlite3.connect(DB)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()

def init():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS profiles(id TEXT PRIMARY KEY,name TEXT,program TEXT,email TEXT,published INTEGER);
        CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,role TEXT);
        CREATE TABLE IF NOT EXISTS apps(id INTEGER PRIMARY KEY,student TEXT,skill TEXT,kind TEXT,project TEXT,period TEXT,format TEXT,claim TEXT,others TEXT,fragment TEXT,url TEXT,teacher TEXT,status TEXT,oral INTEGER,oral_question TEXT DEFAULT '',oral_result TEXT DEFAULT '',basis TEXT DEFAULT '',wording TEXT DEFAULT '',checked TEXT DEFAULT '');
        CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,app INTEGER,actor TEXT,message TEXT,at TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS files(id INTEGER PRIMARY KEY,app INTEGER,label TEXT,name TEXT,body BLOB);
        """)
        db.execute("create table if not exists ai_reports(app integer primary key, revision integer, report text)")
        accounts.ensure_schema(db)
        if 'expires' not in {c[1] for c in db.execute('pragma table_info(sessions)')}:
            db.execute('alter table sessions add column expires integer default 0')
        if 'level' not in {c[1] for c in db.execute('pragma table_info(apps)')}:
            db.execute('alter table apps add column level integer')
        if 'error' not in {c[1] for c in db.execute('pragma table_info(ai_reports)')}:
            db.execute('alter table ai_reports add column error text')
        if not db.execute('select 1 from profiles').fetchone():
            db.executemany('insert into profiles values(?,?,?,?,?)', [('anna',ROLES['anna'],'Бакалавриат ВШБ','anna@example.org',0),('lev','Глеб Фомин','Бакалавриат ВШБ','lev@example.org',1)])
            db.execute("""insert into apps(student,skill,kind,project,format,teacher,status,wording,checked,level) values('lev',?,'Курсовая','Модель развития кофейни',?,'finance',?,?,?,2)""",('Финансовое моделирование',IND,OK,'Глеб рассчитал денежный поток кофейни и определил порог безубыточности при росте аренды.','2026-05-18'))

        db.execute('create table if not exists ai_jobs(app integer primary key, token text, started real)')
        seed_app=seed_sql(db)
        seed_demo_students(db)
        for skill, (_, experts) in SKILLS.items():
            if experts:
                waiting=db.execute('select id from apps where status=? and teacher is null and skill=?',(WAIT,skill)).fetchall()
                for row in waiting:
                    teacher=random.choice(experts)
                    db.execute('update apps set teacher=?,status=? where id=? and status=?',(teacher,PENDING,row['id'],WAIT))

        return seed_app


def e(x): return html.escape(str(x or ''), quote=True)
def C(text,lang='en'): return CONTENT_EN.get(text,text) if lang=='en' else text
def options(items, selected='', lang='en'): return ''.join(f'<option value="{e(v)}" {"selected" if v==selected else ""}>{e(C(v,lang))}</option>' for v in items)
def field(label,name,typ='text',required=True,value=''):
    attrs={'email':'autocomplete="email" inputmode="email"', 'url':'inputmode="url" placeholder="https://…"','search':'placeholder="Имя или фамилия" enterkeyhint="search"'}.get(typ,'')
    return f'<label>{label}<input {attrs} type="{typ}"  name="{name}" value="{e(value)}" {"required" if required else ""}></label>'
def area(label,name,value='',required=True):
    hints={'claim':'Describe the task, your decision and the result.', 'question':'Clarify one action or decision by the student.',
           'basis':'Materials and answers that established authorship', 'wording':'Enter the observed action and the scope of work.',
           'reason':'Explain to the student which criterion is still not confirmed.',
           'reply':'Answer the teacher’s question and say where it can be checked.'}
    hint=f'<small class="field-hint">{_t(hints[name],CURRENT_LANG.get())}</small>' if name in hints else ''
    return f'<label>{label}{hint}<textarea name="{name}" {"required" if required else ""}>{e(value)}</textarea></label>'
def form(action,body): return f'<form method="post" enctype="multipart/form-data" action="{action}">{body}</form>'
ICON_PATHS = {
    'add':'M12 5v14M5 12h14', 'arrow':'M5 12h14m-6-6 6 6-6 6',
    'mail':'M3 5h18v14H3z M3 6l9 7 9-7', 'external':'M14 4h6v6m0-6L10 14m1-9H5v14h14v-6',
    'check':'m4 12 5 5L20 6', 'close':'m6 6 12 12M18 6 6 18',
    'message':'M3 4h18v12H9l-6 5z', 'save':'M4 3h13l3 3v15H4z M8 3v6h8V3 M8 21v-7h8v7',
    'search':'M16 16l5 5 M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0',
    'download':'M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4',
    'exit':'M10 4H4v16h6m-1-8h12m-5-5 5 5-5 5',
    'send':'m3 4 19 8-19 8 3-8z M6 12h16',
    'student':'m2 9 10-5 10 5-10 5z M6 11v5q6 5 12 0v-5',
    'teacher':'M4 3h16v12H4z M12 15v5m-5 1 5-3 5 3',
    'briefcase':'M3 7h18v13H3z M8 7V4h8v3 M3 12q9 5 18 0',
}
def icon(name):
    return f'<svg class="icon" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="{ICON_PATHS[name]}"/></svg>'

def button(label,symbol,variant='primary'):
    return f'<button class="action {variant}">{icon(symbol)}{label}</button>'

def link(url,label):
    if url=='/new': symbol,variant='add','primary'
    elif url.startswith('mailto:'): symbol,variant='mail','secondary'
    elif url.startswith('/'): symbol,variant='arrow','secondary'
    else: symbol,variant='external','secondary'
    return f'<a class="button action {variant}" href="{e(url)}">{icon(symbol)}{label}</a>'

STATUS_EN={PENDING:'Pending review',RETURNED:'Needs clarification',OK:'Confirmed',NO:'Rejected',WAIT:'Waiting for expert'}
def meta(*parts):
    """Мета-строка без точек-разделителей: части разделены отступом."""
    items=[str(part) for part in parts if part not in (None,'')]
    return '<span class="meta">'+''.join(f'<span>{e(item)}</span>' for item in items)+'</span>'

def level_label(value,lang='en'):
    if value not in LEVELS: return ''
    return LEVELS[value] if lang=='en' else LEVEL_RU[value]
def level_badge(value,lang='en'):
    return f'<span class="badge level">{e(level_label(value,lang))}</span>' if value in LEVELS else ''
def badge(s,lang='en'): return f'<span class="badge" data-state="{e(s)}">{e(STATUS_EN.get(s,s) if lang=="en" else s)}</span>'
def upload(label,name): return field(label,name,'file',False)
def intro(title,sub=''): return f'<h1>{title}</h1><p class="sub">{sub}</p>'
def passport(db,p,sidebar='',lang='en',focus=()):
    T=lambda key,*a: _t(key,lang,*a)
    rows=list(db.execute('select skill,project,kind,format,checked,teacher,wording,level from apps where student=? and status=? order by skill,checked desc,id desc',(p['id'],OK)).fetchall())
    focus=[skill for skill in focus if skill in SKILLS]
    rows.sort(key=lambda row:(row['skill'] not in focus,row['skill'],row['checked'] or ''))
    skills=list(dict.fromkeys(row['skill'] for row in rows))
    best={}
    for row in rows:
        if row['level'] in LEVELS: best[row['skill']]=max(best.get(row['skill'],0),row['level'])
    initials=''.join(word[0] for word in p['name'].split()[:2])
    def mark(skill):
        cls=' is-focus' if skill in focus else ''
        lvl=f'<span class="lv">{e(level_label(best.get(skill),lang))}</span>' if best.get(skill) else ''
        return f'<li class="{cls.strip()}"><i class="ss"></i><span class="nm">{e(C(skill,lang))}</span>{lvl}</li>'
    marks=''.join(mark(skill) for skill in skills)
    match=(f'<p class="pp-match">{T("Matched by skill")}: '+', '.join(e(C(skill,lang)) for skill in focus if skill in skills)+'</p>') if focus else ''
    card=f"""<section class="pp"><div class="pp-cover"><span>{T("Higher School of Business")}</span><b>DegreeOS</b></div>
    <div class="pp-page"><div class="pp-top"><span>{T("Passport of Competencies")}</span><span class="mono">{T("HSE University")}</span></div>
    <div class="pp-id"><div class="photo" aria-hidden="true"><span>{e(initials)}</span></div>
    <dl class="pp-f"><div class="w"><dt>{T("Passport owner")}</dt><dd class="name">{e(p['name'])}</dd></div>
    <div class="w"><dt>{T("Study programme")}</dt><dd>{e(p['program'])}</dd></div></dl></div>
    {match}<ul class="pp-skills">{marks}</ul><div class="mrz" aria-hidden="true">DEGREEOS&lt;HSE&lt;GSB&lt;&lt;SKILLS&lt;PASSPORT&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;</div></div></section>"""
    out=f'<div class="ledger"><h2>{T("Confirmed skills")} <em>'+str(len(skills))+'</em></h2>'
    last=None
    for r in rows:
        if last!=r['skill']:
            out+=f'<h2 class="skill-name">{e(C(r["skill"],lang))} {level_badge(best.get(r["skill"]),lang)}</h2>'
        last=r['skill']
        out+=f'<article class="record"><div class="seal" aria-hidden="true"><b>✓</b>ВШБ</div><div><blockquote>{e(r["wording"])}</blockquote><p>'+meta(C(r["project"],lang),C(r["kind"],lang),C(r["format"],lang))+'</p><small>'+meta(ROLES[r["teacher"]],r["checked"],level_label(r["level"],lang))+'</small></div></article>'
    if not rows:
        out+=f'<div class="empty"><b>{T("No confirmations yet")}</b><p>{T("After review, the description of the action confirmed by your lecturer will appear here.")}</p></div>'
    return '<div class="spread">'+out+'</div><div class="side">'+card+sidebar+'</div></div>'

def cover_pages(lang):
    if lang=='en':
        return [
        ('Passport of Competencies','<h1 class="lp-title">Passport<br>of Competencies</h1><p class="lp-lead">DegreeOS is a passport of competencies: each skill is confirmed by a concrete action of the student and checked by a lecturer, not by a list of courses.</p>'),
        ('Overview','<h3>What is DegreeOS</h3><p>A student describes a personal action in a course or project and attaches material: a file, a text fragment or a link.</p><p>A lecturer checks the criterion and the materials and confirms the skill. Employers see only the final wording the lecturer approved.</p>'),
        ('How to confirm a skill','<h3>How to confirm a skill</h3><ol class="pp-steps"><li>Describe the personal action and the decision you made.</li><li>Attach a file, a text fragment or a link. A link is optional.</li><li>A lecturer checks the materials. They may ask a clarifying question, run an oral check, confirm or reject the application.</li><li>After confirmation, the wording appears in your passport.</li></ol>'),
        ('What the passport gives you','<h3>What the passport gives you</h3><ul class="pp-plus"><li>Employers find students by confirmed skills.</li><li>Several confirmations of one skill are grouped under one heading.</li><li>The student controls publishing. If it is switched off, the direct passport link stops working.</li></ul>'),
        ]
    return [
        ('Паспорт компетенций','<h1 class="lp-title">Паспорт<br>компетенций</h1><p class="lp-lead">DegreeOS — паспорт, в котором навыки подтверждены конкретными действиями студента и проверкой преподавателя, а не списком курсов.</p>'),
        ('О сервисе','<h3>Что такое DegreeOS</h3><p>Студент ВШБ описывает личное действие в учебе или проекте и прикладывает материал: файл, фрагмент текста или ссылку.</p><p>Преподаватель проверяет критерий и материалы и подтверждает навык. Работодатель видит только итоговую формулировку, которую преподаватель утвердил.</p>'),
        ('Как подтвердить','<h3>Как подтвердить навык</h3><ol class="pp-steps"><li>Опишите личное действие и решение, которое вы приняли.</li><li>Приложите файл, фрагмент текста или ссылку. Ссылка необязательна.</li><li>Преподаватель проверит материалы. Он может задать уточнение, провести устную проверку, подтвердить или отклонить заявку.</li><li>После подтверждения формулировка появится в паспорте.</li></ol>'),
        ('Что даёт паспорт','<h3>Что даёт паспорт</h3><ul class="pp-plus"><li>Работодатели находят студентов по подтверждённым навыкам.</li><li>Несколько подтверждений одного навыка собираются под одним заголовком.</li><li>Публикацией управляет студент. Если её отключить, прямая ссылка на паспорт перестаёт открываться.</li></ul>'),
        ]
def login_book(cta='',lang='en'):
    T=lambda key,*a: _t(key,lang,*a)
    pages=cover_pages(lang)
    n=len(pages)
    cover=f'<small class="cover-kicker">{T("Higher School of Business, HSE University")}</small>'+pages[0][1]+f'<div class="cover-foot"><span>DegreeOS</span><span class="cover-mark" aria-hidden="true">ВШБ</span></div>'+cta
    leaves=[f'<div class="leaf" data-leaf="0" role="group" aria-roledescription="{T("Page")}" aria-label="1 {T("of")} {n}"><div class="leaf-face leaf-front book-cover">{cover}</div><div class="leaf-face leaf-back"><div class="paper paper-back"><span class="pn">1</span></div></div></div>']
    for i,(title,body) in enumerate(pages[1:],start=1):
        leaves.append(
            f'<div class="leaf" data-leaf="{i}" role="group" aria-roledescription="{T("Page")}" aria-label="{i+1} {T("of")} {n}: {e(title)}">'
            f'<div class="leaf-face leaf-front"><div class="paper"><div class="paper-top"><span>{T("Higher School of Business, HSE University")}</span><span>{i+1} / {n}</span></div>'
            f'<h2>{e(title)}</h2><div class="paper-body">{body}</div><div class="paper-foot"><span>DegreeOS</span><span>{i+1}</span></div></div></div>'
            f'<div class="leaf-face leaf-back"><div class="paper paper-back"><span class="pn">{i+1}</span></div></div></div>')
    dots=''.join(f'<button type="button" class="book-dot" data-go="{i}" aria-label="{T("Page")} {i+1}: {e(t)}"></button>' for i,(t,_) in enumerate(pages))
    ctrl=('<nav class="book-ctrl" aria-label="'+T('Navigation')+'">'
          f'<button type="button" class="book-btn" data-prev aria-label="{T("Previous page")}" disabled>{icon("arrow")}</button>'
          f'<div class="book-dots">{dots}</div>'
          f'<button type="button" class="book-btn" data-next aria-label="{T("Next page")}">{icon("arrow")}</button>'
          f'<span class="book-count" aria-live="polite">1 {T("of")} {n}</span></nav>')
    return (f'<section class="book" data-book><div class="book-stage" tabindex="0" aria-label="{T("Flip the pages with the arrow keys")}">'
            f'<div class="book-body">{"".join(leaves)}</div></div>{ctrl}</section><script src="/book.js"></script>')

class Problem(Exception):
    def __init__(self,status,msg): self.status,self.msg=status,msg

def production():
    return os.getenv('PASSPORT_MODE','demo') == 'production'

def credential(role):
    return os.getenv('PASSWORD_'+role.upper(), '' if production() else 'hackathon2026')

def session_key(token, role, scope=None):
    if scope is None:
        scope = credential(role) if production() else 'local-demo'
    return hashlib.sha256(f'{scope}:{token}'.encode()).hexdigest()

def account_scope(db, role):
    row = db.execute('select password_hash from accounts where id=?', (role,)).fetchone()
    return row['password_hash'] if row else None

class Cabinet:
    def __init__(self, request):
        self.token=request.cookies.get('sid','')
        self.role=None
        self.account_kind=None
        self.db_name=None
        self.path=request.url.path
        self.q=request.query_params
        self.files={}
        self.fields={}
        self.lang=lang_of(request.cookies.get('lang'))
    def T(self,key,*args): return _t(key,self.lang,*args)
    def display_name(self):
        if self.role in ROLES: return ROLES[self.role]
        row=self.db_name
        return row or ''
    def kind(self):
        if self.role in DEMO_KIND: return DEMO_KIND[self.role]
        if self.role and self.role.startswith('u_'): return self.account_kind
        return None

    def sendbody(self,code,body,ctype='text/html; charset=utf-8',headers=()):
        return Response(body,code,headers={'Content-Type':ctype,'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',**dict(headers)})
    def page(self,title,body,status=200):
        T=self.T
        nav={'student':[('/',T('My passport')),('/apps',T('My applications'))],'employer':[('/',T('Student catalogue'))]}.get(self.kind(),[('/',T('My reviews'))])
        section='/apps' if self.kind()=='student' and (self.path in ('/apps','/new') or self.path.startswith('/app/')) else '/'
        nav=nav+[('/skills',T('Competency tree'))]
        if self.path=='/skills': section='/skills'
        menu=''.join(f'<a href="{u}" aria-current="{("page" if u==section else "false")}">{t}</a>' for u,t in nav) if self.role else ''
        role_label={'student':T('Student'),'employer':T('Employer')}.get(self.kind(),T('Lecturer'))
        who=f'<small>{T("Higher School of Business, HSE University")}</small>'
        if not self.role:
            who+=link('/login',T('Log in'))
        if self.role:
            name=self.display_name()
            initials=''.join(w[0] for w in name.split()[:2])
            who=f'<span class="av">{e(initials)}</span><div>{e(name)}<small>{role_label}</small></div>'+form('/logout',button(T('Log out'),'exit','quiet'))
        lang_switch=('<nav class="lang" aria-label="'+T('Language')+'">'
            +''.join(f'<a href="/lang?set={code}&amp;next={e(self.path)}" hreflang="{code}" lang="{code}" aria-current="{"true" if code==self.lang else "false"}">{label}</a>' for code,label in [('en','EN'),('ru','RU')])
            +'</nav>')
        who=lang_switch+who
        return self.sendbody(status,f'<!doctype html><html lang="{self.lang}"><meta charset=utf-8><meta name=viewport content="width=device-width, initial-scale=1"><title>{e(title)}: {T("Passport of Competencies")}</title><link rel=stylesheet href="/style.css"><script defer src="/controls.js"></script><header class="bar"><a class="brand" href="/"><i aria-hidden="true">◈</i>DegreeOS</a><nav class="views">{menu}</nav><aside class="who">{who}</aside></header><main>{body}</main></html>')
    def landing_page(self):
        cta='<p class="lp-cta">'+link('/login',self.T('Log in to your cabinet'))+'</p>'
        return self.page(self.T('Passport of Competencies'),'<div class="landing">'+login_book(cta,self.lang)+'</div>')
    def login_page(self,role=None,error=False):
        T=self.T
        notice=f'<p role="alert">{T("Wrong password. Try again.")}</p>' if error else ''
        if role and role not in DEMO_KIND: raise Problem(400,T('Unknown role'))
        if role:
            name=ROLES[role]
            fields=(f'<input type="hidden" name="role" value="{role}">'
                    f'<p class="demo-picked"><b>{e(name)}</b></p>'
                    f'<label>{T("Password")}<input type="password" name="password" autocomplete="current-password" required></label>'
                    +notice+button(T('Log in'),'arrow'))
            panel=(f'<h2>{T("Demo cabinet")}</h2><p class="sub">{T("Pilot password for all cabinets:")} <code>hackathon2026</code></p>'
                   +form('/login',fields)+f'<p><a href="/login">{T("Back to sign in")}</a></p>')
        else:
            fields=(f'<label>{T("Email")}<input type="email" name="email" autocomplete="email" required></label>'
                    f'<label>{T("Password")}<input type="password" name="password" autocomplete="current-password" required></label>'
                    +notice+button(T('Log in'),'arrow'))
            chips=''.join(f'<a class="demo-chip" href="/login?role={key}">{e(ROLES[key])}: {e(T(label))}</a>' for key,label in [
                ('anna',T('Student')),('strategy',T('Lecturer')),('finance',T('Lecturer')),('employer',T('Employer'))])
            note='' if production() else f'<p class="demo-note">{T("Pilot password for all cabinets:")} <code>hackathon2026</code></p>'
            panel=(f'<h2>{T("Sign in to DegreeOS")}</h2><p class="sub">{T("Sign in with your email and password.")}</p>'
                   +form('/login',fields)
                   +f'<p class="sub"><a href="/register">{T("Create an account")}</a></p>'
                   +f'<div class="demo"><p class="demo-title">{T("Demo cabinets")}</p><nav class="demo-list" aria-label="{T("Demo cabinets")}">'+chips+'</nav>'+note+'</div>')
        return self.page(T('Sign in'),'<div class="login">'+login_book('',self.lang)+'<section>'+panel+'</section></div>',403 if error else 200)
    def register_page(self,error=''):
        T=self.T
        kinds=[('student',T('Student')),('lecturer',T('Lecturer')),('employer',T('Employer'))]
        picks=''.join(f'<label class="role-pick"><input type="radio" name="kind" value="{key}" required><i class="role-icon">{icon("student" if key=="student" else "briefcase" if key=="employer" else "teacher")}</i><span class="rp-text"><strong>{label}</strong></span></label>' for key,label in kinds)
        notice=f'<p role="alert">{e(T(error))}</p>' if error else ''
        fields=(f'<label>{T("Full name")}<input name="name" autocomplete="name" required></label>'
                f'<label>{T("Email")}<input type="email" name="email" autocomplete="email" required></label>'
                f'<fieldset class="role-picks"><legend>{T("Role")}</legend>{picks}</fieldset>'
                f'<label>{T("Password")}<input type="password" name="password" autocomplete="new-password" minlength="8" required></label>'
                f'<label>{T("Repeat password")}<input type="password" name="confirm" autocomplete="new-password" minlength="8" required></label>'
                +notice+button(T('Create account'),'arrow'))
        panel=(f'<h2>{T("Create an account")}</h2><p class="sub">{T("Sign up with your own email. Demo cabinets are listed on the sign-in page.")}</p>'
               +form('/register',fields)+f'<p><a href="/login">{T("Back to sign in")}</a></p>')
        return self.page(T('Create an account'),'<div class="login">'+login_book('',self.lang)+'<section>'+panel+'</section></div>')
    def val(self,k,required=True):
        s=self.fields.get(k,'').strip()
        if required and not s: raise Problem(400,self.T('Enter the required fields'))
        return s
    def access(self,db,i):
        a=db.execute('select * from apps where id=?',(i,)).fetchone()
        if not self.role or not a or self.role not in (a['student'],a['teacher']): raise Problem(403,self.T('No access to this application'))
        return a
    def savefiles(self,db,i,labels):
        for key,label in labels.items():
            if key in self.files:
                name,body=self.files[key]
                if not body: raise Problem(400,self.T('Uploaded file is empty'))
                db.execute('insert into files(app,label,name,body) values(?,?,?,?)',(i,label,name,body))
    def _start_session(self,db,role,scope=None):
        token=secrets.token_urlsafe(32)
        db.execute('delete from sessions where token=?',(self._session_sig() if self.role else '',))
        db.execute('delete from sessions where expires<=?',(time.time(),))
        db.execute('insert into sessions(token,role,expires) values(?,?,?)',(session_key(token,role,scope),role,int(time.time())+43200))
        return '/',token
    def _session_sig(self):
        scope=None if self.role in ROLES else account_scope(self._db,self.role)
        return session_key(self.token,self.role,scope)
    def change(self,db,path):
        v=self.val
        self._db=db
        if path=='/login':
            email=v('email',False)
            if email:
                row=accounts.authenticate(db,email,v('password',False))
                if not row: raise Problem(403,self.T('Wrong password. Try again.'))
                return self._start_session(db,row['id'],row['password_hash'])
            role=v('role')
            if role not in ROLES: raise Problem(400,self.T('Unknown role'))
            if not secrets.compare_digest(v('password',False).encode(),credential(role).encode()):
                raise Problem(403,self.T('Wrong password. Try again.'))
            return self._start_session(db,role)
        if path=='/register':
            name,email,kind=v('name',False),v('email',False),v('kind',False)
            password,confirm=v('password',False),v('confirm',False)
            error=accounts.validate(name,email,kind,password,confirm)
            if error: raise Problem(400,error)
            if accounts.find_by_email(db,email): raise Problem(400,'An account with this email already exists')
            account_id=accounts.register(db,name,email,kind,password)
            if kind=='student':
                db.execute('insert into profiles values(?,?,?,?,?)',(account_id,name.strip(),self.T('Study programme'),email.strip().lower(),0))
            row=db.execute('select password_hash from accounts where id=?',(account_id,)).fetchone()
            return self._start_session(db,account_id,row['password_hash'])
        if path=='/logout':
            db.execute('delete from sessions where token=?',(self._session_sig() if self.role else '',))
            return '/','expired'
        if path=='/settings' and self.kind()=='student':
            email=v('email')
            if not re.fullmatch(r'[^\s@?#&]+@[^\s@?#&]+\.[^\s@?#&]+',email): raise Problem(400,self.T('Check the email'))
            db.execute('update profiles set email=?,published=? where id=?',(email,int('published' in self.fields),self.role))
            return ('/',)
        if path=='/new' and self.kind()=='student':
            kind,skill,fmt=v('kind'),v('skill'),v('format')
            course=v('course',False)
            direction=v('direction',False)
            if direction and skill not in TREE.get(direction,{}): raise Problem(400,self.T('Skill is not part of the selected direction'))
            if kind not in TYPES or skill not in SKILLS or fmt not in [TEAM,IND] or (kind in COURSES and skill not in COURSES[kind].get(course,[])): raise Problem(400,self.T('Check the project type and skill'))
            url=v('url',False)
            if url:
                try:
                    parsed=urlsplit(url)
                    valid=parsed.scheme in ('http','https') and parsed.hostname
                except ValueError:
                    valid=False
                if not valid: raise Problem(400,self.T('Use HTTP(S) link'))
            excerpt=v('work_text',False)
            if not url and not excerpt and 'work' not in self.files: raise Problem(400,self.T('Attach a file, paste a fragment or add a link'))
            if 'period_from' in self.fields or 'period_to' in self.fields:
                start,end=v('period_from'),v('period_to')
                if not all(re.fullmatch(r'[0-9]{4}-(0[1-9]|1[0-2])',m) for m in (start,end)) or start>end:
                    raise Problem(400,self.T('Check the start and end of the work period'))
                period=start if start==end else start+' — '+end
            else: period=v('period')
            experts=SKILLS[skill][1]
            teacher=random.choice(experts) if experts else None
            i=db.execute('insert into apps(student,skill,kind,project,period,format,claim,others,fragment,url,teacher,status,oral) values(?,?,?,?,?,?,?,?,?,?,?,?,?)',(self.role,skill,kind,v('project'),period,fmt,v('claim'),v('others') if fmt==TEAM else '',v('fragment'),url,teacher,PENDING if teacher else WAIT,int(random.random()<0.1))).lastrowid
            if excerpt:
                db.execute('insert into files(app,label,name,body) values(?,?,?,?)',(i,'Result fragment','Work fragment.txt',excerpt.encode()))
            self.savefiles(db,i,{'work':'Work result','participation':'Participation','authorship':'Authorship'})
            db.execute('insert into events(app,actor,message) values(?,?,?)',(i,self.role,'Application submitted'+(': '+course if course else '')))
            return (f'/app/{i}',)
        m=re.fullmatch(r'/app/(\d+)/(reply|ask|approve|reject|oral)',path)
        if not m: raise Problem(403,self.T('Action is not available'))
        i,op=m.groups()
        a=self.access(db,i)
        if op=='reply' and self.role==a['student'] and a['status']==RETURNED:
            message=v('reply')
            self.savefiles(db,i,{'extra':'Clarification material'})
            status=PENDING
        elif self.role==a['teacher'] and a['status']==PENDING:
            if op=='oral':
                db.execute('update apps set oral=1,oral_question=?,oral_result=? where id=?',(v('question'),v('result',False),i))
                return (f'/app/{i}',)
            if op=='approve':
                level=v('level',False)
                if level not in ('1','2','3'): raise Problem(400,self.T('Choose a level from 1 to 3'))
                db.execute('update apps set basis=?,wording=?,checked=?,level=? where id=?',(v('basis'),v('wording'),date.today().isoformat(),int(level),i))
                status,message=OK,'Confirmed: '+v('wording')
            elif op=='reject': status,message=NO,'Reason for rejection: '+v('reason')
            elif op=='ask': status,message=RETURNED,'Question: '+v('question')
            else: raise Problem(409,self.T('Action is not available'))
        else: raise Problem(409,self.T('Action is not available'))
        db.execute('update apps set status=? where id=?',(status,i))
        db.execute('insert into events(app,actor,message) values(?,?,?)',(i,self.role,message))
        return (f'/app/{i}',)
    def show(self,db,path):
        if path in ['/style.css','/form.js','/controls.js','/book.js']:
            return self.sendbody(200,(ROOT/path[1:]).read_bytes(),'text/css' if path.endswith('css') else 'text/javascript; charset=utf-8')
        if not self.role:
            if path=='/login': return self.login_page(self.q.get('role'))
            if path=='/register': return self.register_page()
            if path!='/': raise Problem(403,self.T('Log in to a demo cabinet'))
            return self.landing_page()
        if path=='/skills':
            branches=''
            for direction,skills in TREE.items():
                entries=''
                for name,(criterion,_) in skills.items():
                    choose=link('/new?'+urlencode({'skill':name}),self.T('Apply')) if self.kind()=='student' else ''
                    entries+=f'<li><h3>{e(C(name,self.lang))}</h3><p>{e(C(criterion,self.lang))}</p>{choose}</li>'
                branches+=f'<details class="branch"><summary>{e(C(direction,self.lang))} <span class="count">{len(skills)}</span></summary><ul>{entries}</ul></details>'
            return self.page(self.T('Competency tree'),intro(self.T('Competency tree'),self.T('Choose a direction to see its skills and review criteria.'))+branches)
        if path=='/' and self.kind()=='student':
            p=db.execute('select * from profiles where id=?',(self.role,)).fetchone()
            settings=field(self.T('Contact email'),'email','email',value=p['email'])+f'<label><input type=checkbox name=published {"checked" if p["published"] else ""}> {self.T("Show my passport to employers")}</label>'+button(self.T('Save settings'),'save','secondary')
            counts={row['status']:row['total'] for row in db.execute('select status,count(*) total from apps where student=? group by status',(self.role,))}
            progress='<div class="progress">'+''.join(f'<div><b>{n}</b><span>{label}</span></div>' for n,label in [
                (counts.get(OK,0),self.T('Confirmed')),(counts.get(PENDING,0)+counts.get(WAIT,0),self.T('Pending review')),(counts.get(RETURNED,0),self.T('Needs clarification'))])+'</div>'
            return self.page(self.T('My passport'),'<div class="titlebar">'+intro(self.T('My passport'))+link('/new',self.T('Confirm a skill'))+'</div>'+progress+student_path(db,self.role,self.lang)+passport(db,p,'<article><h2>'+self.T('Publishing')+'</h2>'+form('/settings',settings)+'</article>',self.lang))
        if path=='/new' and self.kind()=='student': return self.page(self.T('Confirm a skill'),new_form(self.q.get('skill',''),self.lang))
        if (path=='/apps' and self.kind()=='student') or (path=='/' and self.kind()=='lecturer'):
            student=self.kind()=='student'
            title=self.T('My applications') if student else self.T('My reviews')
            col='student' if student else 'teacher'
            rows=db.execute('select * from apps where '+col+'=? order by id desc',(self.role,)).fetchall()
            cards=grouped_apps(rows,self.lang)
            return self.page(title,intro(title)+(link('/new',self.T('Confirm a skill')) if student else '')+('' if student else review_queue(db,self.role,self.lang))+(cards or '<article>'+self.T('No applications yet.')+'</article>'))
        if self.kind()=='employer' and (path=='/' or path.startswith('/passport/')):
            sql=CATALOG_QUERY
            if path!='/':
                p=db.execute(sql+' and id=?',(OK,path.split('/')[-1])).fetchone()
                if not p: raise Problem(404,self.T('Passport is not available'))
                return self.page(self.T('Passport of Competencies'),intro(e(p['name']),e(p['program']))+passport(db,p,link('mailto:'+p['email'],self.T('Message the student')),self.lang,self.q.getlist('skill')))
            name=self.q.get('name','')
            picked=[x for x in self.q.getlist('skill') if x in SKILLS]
            fit=employer_fit(db,picked,self.lang)
            checks=''.join(f'<label class="check-skill"><input type="checkbox" name="skill" value="{e(k)}"{" checked" if k in picked else ""}> {e(C(k,self.lang))}</label>' for k in SKILLS)
            filters=('<form method=get>'+field(self.T('Search by name'),'name','search',required=False,value=name)
                     +f'<fieldset class="skill-picks"><legend>{self.T("Confirmed skill")}</legend>'+checks+'</fieldset>'
                     +button(self.T('Search'),'search')+(' <a href="/">'+self.T('Reset filters')+'</a>' if name or picked else '')+'</form>')
            cards=''
            for p in db.execute(sql,(OK,)):
                skills=[r[0] for r in db.execute('select distinct skill from apps where student=? and status=?',(p['id'],OK))]
                if name.casefold() in p['name'].casefold() and all(k in skills for k in picked):
                    cards+=f'<article><h2>{e(p["name"])}</h2><p>'+meta(p["program"],', '.join(C(k,self.lang) for k in skills))+'</p>'+link('/passport/'+p['id']+('?'+urlencode([('skill',k) for k in picked]) if picked else ''),self.T('Open passport'))+' '+link('mailto:'+p['email'],self.T('Message the student'))+'</article>'
            return self.page(self.T('Catalogue'),intro(self.T('Student catalogue'))+'<div class="catalog"><article>'+filters+'</article><section>'+fit+(cards or '<article>'+self.T('Nothing matches your search. No published passports.')+'</article>')+'</section></div>')
        if re.fullmatch(r'/file/\d+',path):
            i=path.split('/')[-1]
            row=db.execute('select app from files where id=?',(i,)).fetchone()
            if not row: raise Problem(404,self.T('File is not available'))
            self.access(db,row[0])
            f=db.execute('select body,name from files where id=?',(i,)).fetchone()
            from urllib.parse import quote
            return self.sendbody(200,f['body'],'application/octet-stream',[('Content-Disposition',"attachment; filename*=UTF-8''"+quote(f['name'],safe=''))])
        if re.fullmatch(r'/app/\d+',path):
            a=self.access(db,path.split('/')[-1])
            return self.page(a['skill'],review(db,a,self.role,self.lang))
        raise Problem(404,self.T('Page not found'))

def actor_name(db,actor):
    if actor in ROLES: return ROLES[actor]
    row=db.execute('select name from profiles where id=?',(actor,)).fetchone() or db.execute('select name from accounts where id=?',(actor,)).fetchone()
    return row['name'] if row else actor

def grouped_apps(rows,lang='en'):
    """Заявки одного студента, сгруппированные по навыку."""
    groups={}
    for row in rows: groups.setdefault(row['skill'],[]).append(row)
    if not groups: return ''
    out=''
    for skill,items in groups.items():
        out+=f'<section class="app-group"><h2>{e(C(skill,lang))} <em>{len(items)}</em></h2>'
        for a in items:
            lvl=level_badge(a['level'],lang) if a['status']==OK else ''
            out+=f'<a class="row" href="/app/{a["id"]}">{badge(a["status"],lang)}{lvl}<h3>{e(a["project"])}</h3><small>'+meta(C(a["kind"],lang),C(a["format"],lang),a["period"] or '')+'</small></a>'
        out+='</section>'
    return out

def student_path(db,student,lang='en'):
    T=lambda key,*a: _t(key,lang,*a)
    done={r[0] for r in db.execute('select distinct skill from apps where student=? and status=?',(student,OK))}
    rows=''
    for direction,skills in TREE.items():
        total=len(skills); got=sum(1 for name in skills if name in done)
        pct=round(100*got/total)
        nxt=next((name for name in skills if name not in done),None)
        action=link('/new?'+urlencode({'skill':nxt}),T('Apply for «{}»',C(nxt,lang))) if nxt else f'<small>{T("All skills in this direction are confirmed")}</small>'
        rows+=f'<li class="path-row"><div class="path-head"><b>{e(C(direction,lang))}</b><span>{got} {T("of")} {total}</span></div><div class="path-bar" role="progressbar" aria-label="{e(C(direction,lang))}" aria-valuemin="0" aria-valuemax="{total}" aria-valuenow="{got}"><i style="width:{pct}%"></i></div>{action}</li>'
    return f'<section class="path"><h2>{T("Skill path")}</h2><p class="sub">{T("Each confirmed action moves the bar forward. The next step is suggested automatically.")}</p><ul>'+rows+'</ul></section>'

def review_queue(db,teacher,lang='en'):
    T=lambda key,*a: _t(key,lang,*a)
    rows=db.execute("select a.id,a.skill,a.student,p.name student_name,(select min(at) from events where app=a.id) submitted from apps a left join profiles p on p.id=a.student where a.teacher=? and a.status=? order by submitted, a.id",(teacher,PENDING)).fetchall()
    if not rows: return f'<section class="queue-sum"><h2>{T("Review queue")}</h2><p class="sub">{T("All applications are processed.")}</p></section>'
    items=''.join(f'<li><a href="/app/{r["id"]}">{e(r["skill"])}</a><small>'+meta(r["student_name"] or r["student"],f'{T("submitted")} {r["submitted"] or "—"} {T("UTC")}')+'</small></li>' for r in rows[:5])
    return (f'<section class="queue-sum"><div class="queue-head"><div><h2>{T("Review queue")}</h2><p class="sub">{T("Applications wait for your decision. Start with the oldest.")}</p></div>'
            f'<div class="queue-count"><b>{len(rows)}</b><span>{T("waiting for review")}</span></div></div>'
            f'<ol class="queue-list">{items}</ol>'
            +link(f'/app/{rows[0]["id"]}',T('Open the oldest application'))+'</section>')

def employer_fit(db,skills,lang='en'):
    T=lambda key,*a: _t(key,lang,*a)
    if not skills: return ''
    placeholders=','.join('?' for _ in skills)
    rows=db.execute(f"""select p.name,max(a.checked) last from profiles p join apps a on a.student=p.id
        where p.published=1 and a.status=? and a.skill in ({placeholders})
        group by p.id having count(distinct a.skill)=? order by last desc""",(OK,*skills,len(skills))).fetchall()
    title=', '.join(C(k,lang) for k in skills)
    if not rows: return f'<section class="fit"><h2>{e(title)}</h2><p class="sub">{T("No published confirmations of this skill yet.")}</p></section>'
    latest=rows[0]['last'] or '—'
    return (f'<section class="fit"><div class="fit-head"><div><h2>{e(title)}</h2><p class="sub">{T("Students with a confirmed skill:")} {len(rows)}</p></div>'
            f'<div class="fit-count"><b>{len(rows)}</b><span>{T("in catalogue")}</span></div></div>'
            f'<p class="fit-note">{T("Latest confirmation:")} {e(latest)}</p></section>')

def new_form(selected='',lang='en'):
    import json
    T=lambda key,*a: _t(key,lang,*a)
    labels={k:C(k,lang) for k in list(TREE)+list(SKILLS)+list(COURSES)+TYPES+[TEAM,IND]}
    labels.update({v[0]:C(v[0],lang) for v in SKILLS.values()})
    data=e(json.dumps({'example':PROJECT_EXAMPLE,'selected':selected if selected in SKILLS else '', 'tree':{k:list(v) for k,v in TREE.items()},'courses':COURSES,'skills':{k:v[0] for k,v in SKILLS.items()},'labels':labels},ensure_ascii=False))
    body=(f'<details class="prefill"><summary>{T("Prefill from the DegreeOS project")}</summary><p>{T("Anna’s student application based on the live catalogue query. Check your own contribution before sending. Prefill replaces the text fields of the application.")}</p>'
          f'<button type="button" id="prefill">{T("Fill in the SQL example")}</button></details>')
    body+=f'<div id=config data-catalog="{data}"></div><fieldset><legend>{T("Participation")}</legend><label>{T("Project type")}<select name=kind>{options(TYPES)}</select></label><label id=course>{T("Subject or course topic")}<select name=course></select></label>'
    body+=field(T('Project name'),'project')+('<div class="period">'+field(T('Start of work'),'period_from','month')+field(T('End of work'),'period_to','month')+'</div>')+f'<label>{T("Work format")}<select name=format>'+options([IND,TEAM])+'</select></label>'+upload(T('Participation confirmation: optional'),'participation')
    body+=f'</fieldset><fieldset><legend>{T("Personal contribution")}</legend><label>{T("Direction")}<select name=direction></select></label><label>{T("Skill")}<select name=skill></select></label><p class=criterion id=criterion></p>'+area(T('What did you personally do, what decision did you make and what came out of it?'),'claim')+'<div id=team>'+area(T('Which parts were other participants responsible for?'),'others')+'</div>'
    body+=f'</fieldset><fieldset><legend>{T("Proof of the skill")}</legend><p>{T("Paste a fragment of your work, upload a file or give a link. The whole form is up to 16 MB.")}</p>'+upload(T('Result file'),'work')+area(T('Fragment of the work result'),'work_text',required=False)+field(T('Result link: optional'),'url','url',False)+field(T('Where is your contribution visible? Name the slides, sheet, section or commit'),'fragment')+upload(T('History of versions or other authorship material: optional'),'authorship')+'</fieldset>'+button(T('Send for review'),'send')
    return intro(T('Confirm a skill'),T('Each skill needs its own application. One project can be reused.'))+'<article>'+form('/new',body)+'</article><script src="/form.js"></script>'

HISTORY_PREFIXES=['Confirmed: ','Reason for rejection: ','Question: ','Clarification: ']
def history_text(message,lang='en'):
    message=message.replace(' · ',': ')
    if lang=='en': return message
    for prefix in HISTORY_PREFIXES:
        if message.startswith(prefix): return _t(prefix,lang)+message[len(prefix):]
    return _t(message,lang)

def review(db,a,role,lang='en'):
    T=lambda key,*a: _t(key,lang,*a)
    i=a['id']
    teacher=role==a['teacher']
    files=db.execute('select id,label,name from files where app=? order by id',(i,)).fetchall()
    b=badge(a['status'],lang)+level_badge(a['level'],lang)+intro(e(a['skill']),meta(a['project'],C(a['kind'],lang),C(a['format'],lang),a['period']))
    b+=f'<article><h2>{T("Criterion")}</h2><p class=criterion>'+e(C(SKILLS[a['skill']][0],lang))+f'</p><h3>{T("Student statement")}</h3><p>'+e(a['claim'])+'</p>'
    if a['others']: b+=f'<h3>{T("Contributions of other participants")}</h3><p>'+e(a['others'])+'</p>'
    b+=f'<h3>{T("Evidence")}</h3><p>{T("Evidence fragment: ")}'+e(a['fragment'])+'</p>'
    if a['url']: b+=link(a['url'],T('Open the result of the work'))
    for f in files: b+=f'<p>{e(T(f["label"]))}: <a class="download" href="/file/{f["id"]}">{icon("download")}{T("Download")} {e(f["name"])}</a></p>'
    b+='</article>'
    pending=teacher and review_pending(db,i)
    if teacher:
        busy=' disabled' if pending else ''
        status=T('The model is checking the materials…') if pending else ''
        b+=f'<section id="analysis" data-pending="{int(bool(pending))}"><h2>{T("AI review of the materials")}</h2><form method="post" action="/app/{i}/analyze"><button class="action primary"{busy}>{T("Run AI review")}</button><p role="status" aria-live="polite">{status}</p></form>'
    row=db.execute('select report,error from ai_reports where app=?',(i,)).fetchone() if teacher else None
    report=row['report'] if row else None
    ai_error=json.loads(row['error']) if row and row['error'] else None
    if report:
        data=json.loads(report)
        b+=f'<details open><summary>{T("Preliminary AI review: ")}'+e(data['rating'])+'</summary>'
        action=data.get('action','clarify')
        actions={'approve':('Confirm','check'),'clarify':('Request clarification','message'),'reject':('Reject','close')}
        if action not in actions: action='clarify'
        label,symbol=actions[action]
        b+=f'<div class="ai-recommendation" data-action="{action}">{icon(symbol)}<div><small>{T("Suggested action")}</small><strong>{T(label)}</strong></div></div>'
        if data.get('level') in LEVELS:
            b+=f'<p>{T("AI suggests level")}: <b>'+e(level_label(data['level'],lang))+'</b></p>'
        if data.get('provider'):
            b+='<p><b>'+e(data['provider'])+'</b> '+meta(data['model'])+'<br>'+T('Response received ')+e(data['received_at'])+'<br>'+T('Response ID: ')+e(data['completion_id'])+'</p>'
        elif data.get('source'): b+='<small>'+T('Source: ')+e(data['source'])+'</small>'
        for key,label in ai_review.LABELS.items():
            if data.get(key): b+='<h3>'+(LABELS_EN.get(label,label) if lang=='en' else label)+'</h3><p>'+e(data[key])+'</p>'
        b+='</details>'
    if teacher and ai_error:
        missing=''.join(f'<li>{e(item)}</li>' for item in ai_error.get('missing') or [])
        b+='<div class="ai-error" id="analysis-error" role="alert"><b>'+T('The review could not be completed')+'</b><p>'+e(T('The AI provider did not respond in time. Run the review again in a moment.') if ai_error.get('code')=='timeout' or 'APITimeoutError' in ai_error.get('message','') else T(ai_error.get('message','')))+'</p>'
        if missing: b+='<p>'+T('Missing or invalid fields')+':</p><ul>'+missing+'</ul>'
        b+='</div>'
    elif teacher and not report:
        b+=f'<details><summary>{T("Preliminary AI review: Demo example")}</summary><p><b>{T("Not enough data.")}</b> '+T('Compare the elements of the criterion with the fragment «{}». The content of the materials has not been checked automatically.',a['fragment'])+'</p>'
        if a['url']: b+=f'<p>{T("The link cannot be reviewed automatically in demo mode. Open it manually.")}</p>'
        labels={f['label'] for f in files}
        if 'Participation' in labels: b+=f'<p>{T("A participation confirmation is attached. Check the name and project in the document.")}</p>'
        if a['format']==TEAM: b+=f'<p>{T("A team result does not by itself establish who made which decisions. Until verified, the claim about personal contribution is based on the student’s account.")}</p>'
        if labels & {'Authorship','Clarification material'}: b+=f'<p>{T("Compare the attached authorship material with the fragment named above.")}</p>'
        b+=f'<p>{T("Which change in the work can be linked to your decision?")}</p></details>'
    if teacher: b+='</section>'
    b+=f'<article><h2>{T("Application history")}</h2><small>{T("Lecturer: ")}'+e(ROLES.get(a['teacher'],T('Waiting for expert')))+'</small>'
    for r in db.execute('select * from events where app=? order by id',(i,)):
        b+=f'<p><b>{e(actor_name(db,r["actor"]))}</b> '+meta(f'{r["at"]} {T("UTC")}')+f'<br>{e(history_text(r["message"],lang))}</p>'
    b+='</article>'
    symbols={'oral':'save','ask':'message','approve':'check','reject':'close','reply':'send'}
    variants={'oral':'secondary','ask':'secondary','approve':'success','reject':'danger','reply':'primary'}
    def action(op,fields,title): return form(f'/app/{i}/{op}',fields+button(title,symbols[op],variants[op]))
    if role==a['student'] and a['status']==RETURNED: b+='<article>'+action('reply',area(T('Reply to the teacher'),'reply')+upload(T('Next material'),'extra'),T('Send the reply'))+'</article>'
    if teacher:
        if a['oral']: b+=f'<article><b>{T("Marked for oral check")}</b><p>'+e(a['oral_question'])+'</p><p>'+e(a['oral_result'])+'</p></article>'
        if a['basis']: b+=f'<article><h3>{T("Basis of confirmation")}</h3>'+e(a['basis'])+'</article>'
        if a['status']==PENDING:
            ai_level=None
            ai_row=db.execute('select report from ai_reports where app=?',(i,)).fetchone()
            if ai_row and ai_row['report']:
                try: ai_level=json.loads(ai_row['report']).get('level')
                except ValueError: ai_level=None
            if ai_level not in LEVELS: ai_level=2
            level_select=('<label>'+T('Skill level')+'<select name=level required>'+''.join(
                f'<option value="{k}"{" selected" if k==ai_level else ""}>{k}: {e(level_label(k,lang))}</option>' for k in sorted(LEVELS))+'</select>'
                +f'<small class="field-hint">{T("AI suggests: {}").format(e(level_label(ai_level,lang)))}</small></label>')
            for title,op,fields,submit_label in [
                (T('Oral check'),'oral',field(T('Question for the interview'),'question',value=a['oral_question'])+area(T('Interview result'),'result',a['oral_result'],False),T('Save mark')),
                (T('Request clarification'),'ask',area(T('Questions for the student'),'question'),T('Request clarification')),
                (T('Confirm'),'approve',level_select+area(T('Internal note: basis for checking personal contribution'),'basis')+area(T('Public wording: what action and what scope is confirmed'),'wording'),T('Confirm')),
                (T('Reject'),'reject',area(T('Reason for the student'),'reason'),T('Reject'))]:
                b+=f'<details class="decision {variants[op]}"><summary>{icon(symbols[op])}{title}</summary>'+action(op,fields,submit_label)+'</details>'
    return b

@asynccontextmanager
async def lifespan(app):
    mode=os.getenv('PASSPORT_MODE','demo')
    if mode not in ('demo','production'):
        raise RuntimeError('Неизвестный PASSPORT_MODE')
    if production():
        passwords=[credential(role) for role in ROLES]
        custom=[p for p in passwords if p!='hackathon2026']
        if len(set(custom))!=len(custom) or any(len(p)<20 for p in custom):
            raise RuntimeError('Используйте пароль хакатона или индивидуальные пароли длиной от 20 символов')
    seed_app=init()
    if ai_review.enabled():
        with connect() as db:
            saved=db.execute('select revision,report from ai_reports where app=?',(seed_app,)).fetchone()
        if saved and not json.loads(saved['report'] or '{}').get('completion_id'):
            await run_in_threadpool(analyze,seed_app,saved['revision'])
    yield

app=FastAPI(title='Паспорт компетенций', lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

app.mount('/fonts',StaticFiles(directory=ROOT/'fonts'),name='fonts')

AI_JOB_TTL = 180

def review_pending(db,i):
    return db.execute('select 1 from ai_jobs where app=? and started>=?',(i,time.time()-AI_JOB_TTL)).fetchone()

def reserve_review(db,i):
    token=secrets.token_hex(16)
    db.execute('delete from ai_jobs where app=? and started<?',(i,time.time()-AI_JOB_TTL))
    if db.execute('insert or ignore into ai_jobs values(?,?,?)',(i,token,time.time())).rowcount:
        return token
    return None

def analyze(i,revision):
    with connect() as db:
        token=reserve_review(db,i)
    if not token:
        return 'busy'
    return run_review(i,revision,token)

def run_review(i,revision,token):
    try:
        return generate_report(i,revision,token)
    finally:
        with connect() as db: db.execute('delete from ai_jobs where app=? and token=?',(i,token))

def generate_report(i,revision,token):
    with connect() as db:
        a=db.execute('select * from apps where id=?',(i,)).fetchone()
        evidence=[dict(row) for row in db.execute('select label,name,substr(body,1,8000) as excerpt from files where app=? order by id desc limit 8',(i,))]
        messages=[row[0] for row in db.execute('select message from events where app=? order by id desc limit 8',(i,))]
    if not a: return 'missing'
    error=None
    try:
        if ai_review.enabled():
            report=ai_review.analyze_application(dict(a),SKILLS[a['skill']][0],evidence,messages)
        else:
            report=ai_review.local_assessment(dict(a),SKILLS[a['skill']][0],evidence)
    except ai_review.ReviewError as exc:
        report=None
        error=json.dumps({'message':exc.message,'missing':exc.missing,'code':exc.code},ensure_ascii=False)
    with connect() as db:
        if report:
            report['source']=ai_review.CLOSEROUTER_MODEL if os.getenv('CLOSEROUTER_API_KEY') else os.getenv('AI_MODEL','')
            changed=db.execute('update ai_reports set report=?,error=NULL where app=? and revision=? and exists(select 1 from ai_jobs where app=? and token=?)',
                               (json.dumps(report,ensure_ascii=False),i,revision,i,token)).rowcount
            return 'ready' if changed else 'stale'
        changed=db.execute('update ai_reports set error=? where app=? and revision=? and exists(select 1 from ai_jobs where app=? and token=?)',
                           (error,i,revision,i,token)).rowcount
        return 'failed' if changed else 'stale'

@app.get('/healthz')
def health():
    with connect() as db: db.execute('select id from apps limit 1').fetchone()
    return {'status':'ok'}

def dispatch(request,cabinet,tasks):
    path=request.url.path
    CURRENT_LANG.set(cabinet.lang)
    if path=='/lang':
        target=cabinet.q.get('next','/')
        if not target.startswith('/') or target.startswith('//'): target='/'
        response=RedirectResponse(target,303)
        response.set_cookie('lang',lang_of(cabinet.q.get('set')),max_age=31536000,samesite='lax',httponly=False,path='/')
        response.headers['Cache-Control']='no-store'
        return response
    try:
        with connect() as db:
            if request.method=='POST': db.execute('begin immediate')
            if cabinet.token:
                for role in list(ROLES)+[r[0] for r in db.execute('select id from accounts')]:
                    scope=None if role in ROLES else account_scope(db,role)
                    if scope is None and role not in ROLES: continue
                    if db.execute('select 1 from sessions where token=? and role=? and expires>?',(session_key(cabinet.token,role,scope),role,time.time())).fetchone():
                        cabinet.role=role
                        if role not in ROLES:
                            acc=db.execute('select kind,name from accounts where id=?',(role,)).fetchone()
                            cabinet.account_kind=acc['kind']
                            cabinet.db_name=acc['name']
                        break
            if request.method=='GET': return cabinet.show(db,path)
            if path.endswith('/analyze'):
                i=path.split('/')[2]
                a=cabinet.access(db,i)
                if cabinet.role!=a['teacher']: raise Problem(403,cabinet.T('Only the assigned teacher can run the review'))
                db.execute('insert or ignore into ai_reports(app,revision) values(?,0)',(i,))
                revision=db.execute('select revision from ai_reports where app=?',(i,)).fetchone()[0]
                token=reserve_review(db,i)
                if token:
                    db.execute('update ai_reports set error=NULL where app=?',(i,))
                    tasks.add_task(run_review,i,revision,token)
            else:
                result=cabinet.change(db,path)
            if path=='/new' or path.endswith('/reply'):
                i=int(result[0].split('/')[-1])
                revision=db.execute('select max(id) from events where app=?',(i,)).fetchone()[0]
                db.execute('insert or replace into ai_reports(app,revision,report,error) values(?,?,NULL,NULL)',(i,revision))
                tasks.add_task(analyze,i,revision)
        if path.endswith('/analyze'):
            return RedirectResponse(f'/app/{i}#analysis',303)
        response=RedirectResponse(result[0],303,headers={'Cache-Control':'no-store'})
        if len(result)>1:
            if path=='/logout': response.delete_cookie('sid')
            else: response.set_cookie('sid',result[1],max_age=43200,httponly=True,secure=production(),samesite='strict')
        return response
    except Problem as ex:
        if request.headers.get('x-degreeos-form')=='1':
            return Response(ex.msg,status_code=ex.status,media_type='text/plain')
        if path=='/login' and ex.status==403:
            return cabinet.login_page(cabinet.fields.get('role') or None,error=True)
        if path=='/register' and ex.status==400:
            return cabinet.register_page(ex.msg)
        return cabinet.page(cabinet.T('Message'),intro(e(ex.msg))+link('/',cabinet.T('Back to the cabinet')),ex.status)

def read_page(request:Request):
    return dispatch(request,Cabinet(request),None)

async def submit(request:Request, background_tasks:BackgroundTasks):
    cabinet=Cabinet(request)
    origin=request.headers.get('origin')
    if origin and urlsplit(origin).netloc!=request.headers.get('host'):
        return cabinet.page('Ошибка','Запрос запрещён',403)
    size=request.headers.get('content-length','')
    if not size.isdecimal(): return cabinet.page('Ошибка','Требуется размер формы',411)
    if int(size)>16*1024*1024: return cabinet.page('Ошибка','Размер формы превышает 16 МБ',413)
    async with request.form(max_files=4,max_fields=32) as fields:
        for key,value in fields.multi_items():
            if isinstance(value,UploadFile):
                if value.filename: cabinet.files[key]=(value.filename,await value.read())
            else: cabinet.fields[key]=value
    return await run_in_threadpool(dispatch,request,cabinet,background_tasks)

for path in ['/lang','/','/login','/register','/skills','/apps','/new','/app/{app_id:int}','/file/{file_id:int}','/passport/{student}','/style.css','/form.js','/controls.js','/book.js']:
    app.add_api_route(path,read_page,methods=['GET'])
for path in ['/login','/register','/logout','/settings','/new','/app/{app_id:int}/{action}']:
    app.add_api_route(path,submit,methods=['POST'])

if __name__=='__main__':
    import uvicorn
    uvicorn.run(app,host='127.0.0.1',port=int(os.environ.get('PORT',8000)))
