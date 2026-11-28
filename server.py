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
ROLES = {'anna':'Анна Соколова', 'strategy':'Мария Волкова', 'finance':'Илья Орлов', 'employer':'Работодатель'}
from competencies import COURSES, SKILLS, TREE, seed_sql
CATALOG_QUERY = """SELECT * FROM profiles p WHERE published=1 AND EXISTS
    (SELECT 1 FROM apps WHERE student=p.id AND status=?)"""
PROJECT_EXAMPLE = {
    'kind':'Хакатон','direction':'IT','skill':'SQL','format':'Командная работа',
    'project':'DegreeOS · каталог опубликованных паспортов','period':'Ноябрь 2026',
    'claim':'Проверила условия выборки для каталога: в результат попадает профиль с включённой публикацией и хотя бы одним подтверждением.',
    'others':'В учебном сценарии остальные участники отвечали за интерфейс и развёртывание.',
    'fragment':'server.py, Cabinet.show: SQL-запрос каталога, фильтр published и подзапрос EXISTS.',
    'work_text':CATALOG_QUERY+'\n\nПараметр статуса: Подтверждено.\nКонтроль: опубликованный профиль с подтверждением виден; после отзыва публикации исчезает.',
}
TYPES = ['Предмет ВШБ','Курсовая','Хакатон','Кейс-чемпионат','Другой проект']
TEAM = 'Командная работа'
IND = 'Индивидуальная работа'
PENDING, RETURNED, OK, NO, WAIT = 'На проверке','Нужно уточнение','Подтверждено','Отклонено','Ожидает эксперта'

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
        if 'expires' not in {c[1] for c in db.execute('pragma table_info(sessions)')}:
            db.execute('alter table sessions add column expires integer default 0')
        if not db.execute('select 1 from profiles').fetchone():
            db.executemany('insert into profiles values(?,?,?,?,?)', [('anna',ROLES['anna'],'Бакалавриат ВШБ','anna@example.org',0),('lev','Лев Миронов','Бакалавриат ВШБ','lev@example.org',1)])
            db.execute("""insert into apps(student,skill,kind,project,format,teacher,status,wording,checked) values('lev',?,'Курсовая','Модель развития кофейни',?,'finance',?,?,?)""",('Финансовое моделирование',IND,OK,'Лев рассчитал денежный поток кофейни и определил порог безубыточности при росте аренды.','2026-05-18'))

        db.execute('create table if not exists ai_jobs(app integer primary key, token text, started real)')
        seed_app=seed_sql(db)
        for skill, (_, experts) in SKILLS.items():
            if experts:
                waiting=db.execute('select id from apps where status=? and teacher is null and skill=?',(WAIT,skill)).fetchall()
                for row in waiting:
                    teacher=random.choice(experts)
                    db.execute('update apps set teacher=?,status=? where id=? and status=?',(teacher,PENDING,row['id'],WAIT))

        return seed_app


def e(x): return html.escape(str(x or ''), quote=True)
def options(items, selected=''): return ''.join(f'<option {"selected" if v==selected else ""}>{e(v)}</option>' for v in items)
def field(label,name,typ='text',required=True,value=''):
    attrs={'email':'autocomplete="email" inputmode="email"', 'url':'inputmode="url" placeholder="https://…"','search':'placeholder="Имя или фамилия" enterkeyhint="search"'}.get(typ,'')
    return f'<label>{label}<input {attrs} type="{typ}"  name="{name}" value="{e(value)}" {"required" if required else ""}></label>'
def area(label,name,value='',required=True):
    hints={'claim':'Опишите задачу, своё решение и результат.', 'question':'Уточните одно действие или решение студента.',
           'basis':'Какие материалы или ответы позволили установить авторство?', 'wording':'Укажите наблюдаемое действие и объём работы.',
           'reason':'Объясните студенту, какой критерий остался неподтверждённым.',
           'reply':'Ответьте на вопрос преподавателя и укажите, где это можно проверить.'}
    hint=f'<small class="field-hint">{hints[name]}</small>' if name in hints else ''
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

def badge(s): return f'<span class="badge" data-state="{e(s)}">{e(s)}</span>'
def upload(label,name): return field(label,name,'file',False)
def intro(title,sub=''): return f'<h1>{title}</h1><p class="sub">{sub}</p>'
def passport(db,p,sidebar=''):
    rows=db.execute('select skill,project,kind,format,checked,teacher,wording from apps where student=? and status=? order by skill,checked desc,id desc',(p['id'],OK)).fetchall()
    skills=list(dict.fromkeys(row['skill'] for row in rows))
    initials=''.join(word[0] for word in p['name'].split()[:2])
    marks=''.join(f'<li><i class="ss"></i><span class="nm">{e(skill)}</span></li>' for skill in skills)
    card=f"""<section class="pp"><div class="pp-cover"><span>Высшая школа бизнеса</span><b>DegreeOS</b></div>
    <div class="pp-page"><div class="pp-top"><span>Паспорт компетенций</span><span class="mono">НИУ ВШЭ</span></div>
    <div class="pp-id"><div class="photo" aria-hidden="true"><span>{e(initials)}</span></div>
    <dl class="pp-f"><div class="w"><dt>Владелец паспорта</dt><dd class="name">{e(p['name'])}</dd></div>
    <div class="w"><dt>Образовательная программа</dt><dd>{e(p['program'])}</dd></div></dl></div>
    <ul class="pp-skills">{marks}</ul><div class="mrz" aria-hidden="true">DEGREEOS&lt;HSE&lt;GSB&lt;&lt;SKILLS&lt;PASSPORT&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;&lt;</div></div></section>"""
    out='<div class="ledger"><h2>Подтверждённые навыки <em>'+str(len(skills))+'</em></h2>'
    last=None
    for r in rows:
        if last!=r['skill']: out+=f'<h2 class="skill-name">{e(r["skill"])}</h2>'
        last=r['skill']
        out+=f'<article class="record"><div class="seal" aria-hidden="true"><b>✓</b>ВШБ</div><div><blockquote>{e(r["wording"])}</blockquote><p>{e(r["project"])} · {e(r["kind"])} · {e(r["format"])}</p><small>{e(ROLES[r["teacher"]])} · {e(r["checked"])}</small></div></article>'
    if not rows:
        out+='<div class="empty"><b>Пока нет подтверждений</b><p>После проверки здесь появится описание действия, которое подтвердил преподаватель.</p></div>'
    return '<div class="spread">'+out+'</div><div class="side">'+card+sidebar+'</div></div>'

LOGIN_PAGES=[
    ('Паспорт компетенций','<h1 class="lp-title">Паспорт<br>компетенций</h1><p class="lp-lead">DegreeOS — паспорт, в котором навыки подтверждены конкретными действиями студента и проверкой преподавателя, а не списком курсов.</p>'),
    ('О сервисе','<h3>Что такое DegreeOS</h3><p>Студент ВШБ описывает личное действие в учебе или проекте и прикладывает материал: файл, фрагмент текста или ссылку.</p><p>Преподаватель проверяет критерий и материалы и подтверждает навык. Работодатель видит только итоговую формулировку, которую преподаватель утвердил.</p>'),
    ('Как подтвердить','<h3>Как подтвердить навык</h3><ol class="pp-steps"><li>Опишите личное действие и решение, которое вы приняли.</li><li>Приложите файл, фрагмент текста или ссылку. Ссылка необязательна.</li><li>Преподаватель проверит материалы. Он может задать уточнение, провести устную проверку, подтвердить или отклонить заявку.</li><li>После подтверждения формулировка появится в паспорте.</li></ol>'),
    ('Что даёт паспорт','<h3>Что даёт паспорт</h3><ul class="pp-plus"><li>Работодатели находят студентов по подтверждённым навыкам.</li><li>Несколько подтверждений одного навыка собираются под одним заголовком.</li><li>Публикацией управляет студент. Если её отключить, прямая ссылка на паспорт перестаёт открываться.</li></ul>'),
]
def login_book(cta=''):
    leaves=''.join(f'<div class="lp-leaf pp-leaf{" is-active" if i==0 else ""}" role="group" aria-roledescription="страница" aria-label="{i+1} из {len(LOGIN_PAGES)}: {e(t)}">{b}</div>' for i,(t,b) in enumerate(LOGIN_PAGES))
    dots=''.join(f'<button type="button" class="pp-dot" data-go="{i}" aria-label="Страница {i+1}: {e(t)}"></button>' for i,(t,_) in enumerate(LOGIN_PAGES))
    ctrl=('<nav class="pp-ctrl lp-ctrl" aria-label="Листание">'
          f'<button type="button" class="pp-btn" data-prev aria-label="Предыдущая страница" disabled>{icon("arrow")}</button>'
          f'<div class="pp-dots">{dots}</div>'
          f'<button type="button" class="pp-btn" data-next aria-label="Следующая страница">{icon("arrow")}</button>'
          f'<span class="pp-count" aria-live="polite">1 из {len(LOGIN_PAGES)}</span></nav>')
    return f'<section class="front front-book" data-book><small>НИУ ВШЭ · Высшая школа бизнеса</small><div class="pp-stage lp-stage" tabindex="0" aria-label="Описание сервиса, листайте стрелками">{leaves}</div>{ctrl}<div class="lp-foot"><footer>DegreeOS</footer><div class="front-mark" aria-hidden="true">ВШБ</div></div>{cta}</section><script src="/book.js"></script>'


class Problem(Exception):
    def __init__(self,status,msg): self.status,self.msg=status,msg

def production():
    return os.getenv('PASSPORT_MODE','demo') == 'production'

def credential(role):
    return os.getenv('PASSWORD_'+role.upper(), '' if production() else 'hackathon2026')

def session_key(token, role):
    scope = credential(role) if production() else 'local-demo'
    return hashlib.sha256(f'{scope}:{token}'.encode()).hexdigest()

class Cabinet:
    def __init__(self, request):
        self.token=request.cookies.get('sid','')
        self.role=None
        self.path=request.url.path
        self.q=request.query_params
        self.files={}
        self.fields={}

    def sendbody(self,code,body,ctype='text/html; charset=utf-8',headers=()):
        return Response(body,code,headers={'Content-Type':ctype,'Cache-Control':'no-store','X-Content-Type-Options':'nosniff',**dict(headers)})
    def page(self,title,body,status=200):
        nav={'anna':[('/','Мой паспорт'),('/apps','Мои заявки')],'employer':[('/','Каталог студентов')]}.get(self.role,[('/','Мои проверки')])
        section='/apps' if self.role=='anna' and (self.path in ('/apps','/new') or self.path.startswith('/app/')) else '/'
        nav=nav+[('/skills','Дерево компетенций')]
        if self.path=='/skills': section='/skills'
        menu=''.join(f'<a href="{u}" aria-current="{("page" if u==section else "false")}">{t}</a>' for u,t in nav) if self.role else ''
        role_label={'anna':'Студент','employer':'Работодатель'}.get(self.role,'Преподаватель')
        who='<small>Высшая школа бизнеса · НИУ ВШЭ</small>'
        if self.role:
            initials=''.join(w[0] for w in ROLES[self.role].split()[:2])
            who=f'<span class="av">{e(initials)}</span><div>{e(ROLES[self.role])}<small>{role_label}</small></div>'+form('/logout',button('Выйти','exit','quiet'))
        return self.sendbody(status,f'<!doctype html><html lang="ru"><meta charset=utf-8><meta name=viewport content="width=device-width, initial-scale=1"><title>{e(title)} · Паспорт компетенций</title><link rel=stylesheet href="/style.css"><script defer src="/controls.js"></script><script defer src="/book.js"></script><header class="bar"><a class="brand" href="/"><i aria-hidden="true">◈</i>DegreeOS</a><nav class="views">{menu}</nav><aside class="who">{who}</aside></header><main>{body}</main></html>')
    def landing_page(self):
        cta='<p class="lp-cta">'+link('/login','Войти в кабинет')+'</p>'
        return self.page('Паспорт компетенций','<div class="landing">'+login_book(cta)+'</div>')
    def login_page(self,role=None,error=False):
        accounts={'anna':('Студент','Анна Соколова · Бакалавриат ВШБ'),
                  'strategy':('Преподаватель','Мария Волкова · Стратегия'),
                  'finance':('Преподаватель','Илья Орлов · Финансы и SQL'),
                  'employer':('Работодатель','Каталог опубликованных паспортов')}
        if role and role not in accounts: raise Problem(400,'Неизвестная роль')
        picks=''.join(f'<label class="role-pick"><input type="radio" name="role" value="{key}"{" checked" if key==role else ""} required><i class="role-icon">{icon("student" if key=="anna" else "briefcase" if key=="employer" else "teacher")}</i><span class="rp-text"><strong>{label}</strong><small>{desc}</small></span></label>'
                      for key,(label,desc) in accounts.items())
        notice='<p role="alert">Неверный пароль. Попробуйте ещё раз.</p>' if error else ''
        fields=f'<fieldset class="role-picks"><legend>Кабинет</legend>{picks}</fieldset><label>Пароль<input type="password" name="password" autocomplete="current-password" required></label>'+notice+button('Войти','arrow')
        demo_names={'anna':'Анна · студент','strategy':'Мария · стратегия','finance':'Илья · финансы и SQL','employer':'Работодатель'}
        chips=''.join(f'<a class="demo-chip" href="/login?role={key}">{e(name)}</a>' for key,name in demo_names.items())
        note='' if production() else '<p class="demo-note">Пилотный пароль для всех кабинетов: <code>hackathon2026</code></p>'
        panel=('<h2>Вход в DegreeOS</h2><p class="sub">Выберите кабинет и введите пароль.</p>'+form('/login',fields)
               +'<div class="demo"><p class="demo-title">Демо-кабинеты</p><nav class="demo-list" aria-label="Демо-кабинеты">'+chips+'</nav>'+note+'</div>')
        return self.page('Вход','<div class="login">'+login_book()+'<section>'+panel+'</section></div>',403 if error else 200)
    def val(self,k,required=True):
        s=self.fields.get(k,'').strip()
        if required and not s: raise Problem(400,'Заполните обязательные поля')
        return s
    def access(self,db,i):
        a=db.execute('select * from apps where id=?',(i,)).fetchone()
        if not self.role or not a or self.role not in (a['student'],a['teacher']): raise Problem(403,'Нет доступа к заявке')
        return a
    def savefiles(self,db,i,labels):
        for key,label in labels.items():
            if key in self.files:
                name,body=self.files[key]
                if not body: raise Problem(400,'Приложенный файл пуст')
                db.execute('insert into files(app,label,name,body) values(?,?,?,?)',(i,label,name,body))
    def change(self,db,path):
        v=self.val
        if path=='/login':
            role=v('role')
            if role not in ROLES: raise Problem(400,'Неизвестная роль')
            if not secrets.compare_digest(v('password',False).encode(),credential(role).encode()):
                raise Problem(403,'Неверный пароль')
            token=secrets.token_urlsafe(32)
            db.execute('delete from sessions where token=?',(session_key(self.token,self.role) if self.role else '',))
            db.execute('delete from sessions where expires<=?',(time.time(),))
            db.execute('insert into sessions(token,role,expires) values(?,?,?)',(session_key(token,role),role,int(time.time())+43200))
            return '/',token
        if path=='/logout':
            db.execute('delete from sessions where token=?',(session_key(self.token,self.role) if self.role else '',))
            return '/','expired'
        if path=='/settings' and self.role=='anna':
            email=v('email')
            if not re.fullmatch(r'[^\s@?#&]+@[^\s@?#&]+\.[^\s@?#&]+',email): raise Problem(400,'Проверьте email')
            db.execute('update profiles set email=?,published=? where id=?',(email,int('published' in self.fields),self.role))
            return ('/',)
        if path=='/new' and self.role=='anna':
            kind,skill,fmt=v('kind'),v('skill'),v('format')
            course=v('course',False)
            direction=v('direction',False)
            if direction and skill not in TREE.get(direction,{}): raise Problem(400,'Навык не входит в выбранное направление')
            if kind not in TYPES or skill not in SKILLS or fmt not in [TEAM,IND] or (kind in COURSES and skill not in COURSES[kind].get(course,[])): raise Problem(400,'Проверьте тип проекта и навык')
            url=v('url',False)
            if url:
                try:
                    parsed=urlsplit(url)
                    valid=parsed.scheme in ('http','https') and parsed.hostname
                except ValueError:
                    valid=False
                if not valid: raise Problem(400,'Укажите HTTP(S)-ссылку')
            excerpt=v('work_text',False)
            if not url and not excerpt and 'work' not in self.files: raise Problem(400,'Приложите файл, вставьте фрагмент работы или укажите ссылку')
            if 'period_from' in self.fields or 'period_to' in self.fields:
                start,end=v('period_from'),v('period_to')
                if not all(re.fullmatch(r'[0-9]{4}-(0[1-9]|1[0-2])',m) for m in (start,end)) or start>end:
                    raise Problem(400,'Проверьте начало и окончание периода работы')
                period=start if start==end else start+' — '+end
            else: period=v('period')
            experts=SKILLS[skill][1]
            teacher=random.choice(experts) if experts else None
            i=db.execute('insert into apps(student,skill,kind,project,period,format,claim,others,fragment,url,teacher,status,oral) values(?,?,?,?,?,?,?,?,?,?,?,?,?)',(self.role,skill,kind,v('project'),period,fmt,v('claim'),v('others') if fmt==TEAM else '',v('fragment'),url,teacher,PENDING if teacher else WAIT,int(random.random()<0.1))).lastrowid
            if excerpt:
                db.execute('insert into files(app,label,name,body) values(?,?,?,?)',(i,'Фрагмент результата','Фрагмент работы.txt',excerpt.encode()))
            self.savefiles(db,i,{'work':'Результат работы','participation':'Участие','authorship':'Авторство'})
            db.execute('insert into events(app,actor,message) values(?,?,?)',(i,self.role,'Заявка отправлена'+(' · '+course if course else '')))
            return (f'/app/{i}',)
        m=re.fullmatch(r'/app/(\d+)/(reply|ask|approve|reject|oral)',path)
        if not m: raise Problem(403,'Действие недоступно')
        i,op=m.groups()
        a=self.access(db,i)
        if op=='reply' and self.role==a['student'] and a['status']==RETURNED:
            message=v('reply')
            self.savefiles(db,i,{'extra':'Материал уточнения'})
            status=PENDING
        elif self.role==a['teacher'] and a['status']==PENDING:
            if op=='oral':
                db.execute('update apps set oral=1,oral_question=?,oral_result=? where id=?',(v('question'),v('result',False),i))
                return (f'/app/{i}',)
            if op=='approve':
                db.execute('update apps set basis=?,wording=?,checked=? where id=?',(v('basis'),v('wording'),date.today().isoformat(),i))
                status,message=OK,'Подтверждено · '+v('wording')
            elif op=='reject': status,message=NO,'Причина отказа · '+v('reason')
            elif op=='ask': status,message=RETURNED,'Вопрос · '+v('question')
            else: raise Problem(409,'Действие недоступно')
        else: raise Problem(409,'Действие недоступно')
        db.execute('update apps set status=? where id=?',(status,i))
        db.execute('insert into events(app,actor,message) values(?,?,?)',(i,self.role,message))
        return (f'/app/{i}',)
    def show(self,db,path):
        if path in ['/style.css','/form.js','/controls.js','/book.js']:
            return self.sendbody(200,(ROOT/path[1:]).read_bytes(),'text/css' if path.endswith('css') else 'text/javascript; charset=utf-8')
        if not self.role:
            if path=='/login': return self.login_page(self.q.get('role'))
            if path!='/': raise Problem(403,'Войдите в демонстрационный кабинет')
            return self.landing_page()
        if path=='/skills':
            branches=''
            for direction,skills in TREE.items():
                entries=''
                for name,(criterion,_) in skills.items():
                    choose=link('/new?'+urlencode({'skill':name}),'Подать заявку') if self.role=='anna' else ''
                    entries+=f'<li><h3>{e(name)}</h3><p>{e(criterion)}</p>{choose}</li>'
                branches+=f'<details class="branch"><summary>{e(direction)} · {len(skills)}</summary><ul>{entries}</ul></details>'
            return self.page('Дерево компетенций',intro('Дерево компетенций','Выберите направление, чтобы посмотреть навыки и критерии проверки.')+branches)
        if path=='/' and self.role=='anna':
            p=db.execute('select * from profiles where id=?',(self.role,)).fetchone()
            settings=field('Контактный email','email','email',value=p['email'])+f'<label><input type=checkbox name=published {"checked" if p["published"] else ""}> Показывать мой паспорт работодателям</label>'+button('Сохранить настройки','save','secondary')
            counts={row['status']:row['total'] for row in db.execute('select status,count(*) total from apps where student=? group by status',(self.role,))}
            progress='<div class="progress">'+''.join(f'<div><b>{n}</b><span>{label}</span></div>' for n,label in [
                (counts.get(OK,0),'Подтверждено'),(counts.get(PENDING,0)+counts.get(WAIT,0),'На рассмотрении'),(counts.get(RETURNED,0),'На уточнении')])+'</div>'
            return self.page('Мой паспорт','<div class="titlebar">'+intro('Мой паспорт')+link('/new','Подтвердить навык')+'</div>'+progress+student_path(db,self.role)+passport(db,p,'<article><h2>Публикация паспорта</h2>'+form('/settings',settings)+'</article>'))
        if path=='/new' and self.role=='anna': return self.page('Подтвердить навык',new_form(self.q.get('skill','')))
        if (path=='/apps' and self.role=='anna') or (path=='/' and self.role in ['strategy','finance']):
            student=self.role=='anna'
            title='Мои заявки' if student else 'Мои проверки'
            col='student' if student else 'teacher'
            rows=db.execute('select * from apps where '+col+'=? order by id desc',(self.role,)).fetchall()
            cards=''.join(f'<a class="row" href="/app/{a["id"]}">{badge(a["status"])}<h2>{e(a["skill"])}</h2>{e(a["project"])} · {e(a["format"])} →</a>' for a in rows)
            return self.page(title,intro(title)+(link('/new','Подтвердить навык') if student else '')+('' if student else review_queue(db,self.role))+(cards or '<article>Заявок пока нет.</article>'))
        if self.role=='employer' and (path=='/' or path.startswith('/passport/')):
            sql=CATALOG_QUERY
            if path!='/':
                p=db.execute(sql+' and id=?',(OK,path.split('/')[-1])).fetchone()
                if not p: raise Problem(404,'Паспорт недоступен')
                return self.page('Паспорт',intro(e(p['name']),e(p['program']))+passport(db,p,link('mailto:'+p['email'],'Написать студенту')))
            name,skill=self.q.get('name',''),self.q.get('skill','')
            fit=employer_fit(db,skill)
            filters='<form method=get>'+field('Поиск по имени','name','search',required=False,value=name)+'<label>Подтверждённый навык<select name=skill><option value="">Все навыки</option>'+options(SKILLS,skill)+'</select></label>'+button('Найти','search')+(' <a href="/">Сбросить фильтры</a>' if name or skill else '')+'</form>'
            cards=''
            for p in db.execute(sql,(OK,)):
                skills=[r[0] for r in db.execute('select distinct skill from apps where student=? and status=?',(p['id'],OK))]
                if name.casefold() in p['name'].casefold() and (not skill or skill in skills):
                    cards+=f'<article><h2>{e(p["name"])}</h2><p>{e(p["program"])} · {e(", ".join(skills))}</p>'+link('/passport/'+p['id'],'Открыть паспорт')+' '+link('mailto:'+p['email'],'Написать студенту')+'</article>'
            return self.page('Каталог',intro('Каталог студентов')+'<div class="catalog"><article>'+filters+'</article><section>'+fit+(cards or '<article>По вашему запросу нет опубликованных паспортов.</article>')+'</section></div>')
        if re.fullmatch(r'/file/\d+',path):
            i=path.split('/')[-1]
            row=db.execute('select app from files where id=?',(i,)).fetchone()
            if not row: raise Problem(404,'Файл недоступен')
            self.access(db,row[0])
            f=db.execute('select body,name from files where id=?',(i,)).fetchone()
            from urllib.parse import quote
            return self.sendbody(200,f['body'],'application/octet-stream',[('Content-Disposition',"attachment; filename*=UTF-8''"+quote(f['name'],safe=''))])
        if re.fullmatch(r'/app/\d+',path):
            a=self.access(db,path.split('/')[-1])
            return self.page(a['skill'],review(db,a,self.role))
        raise Problem(404,'Страница недоступна')

def student_path(db,student):
    done={r[0] for r in db.execute('select distinct skill from apps where student=? and status=?',(student,OK))}
    rows=''
    for direction,skills in TREE.items():
        total=len(skills); got=sum(1 for name in skills if name in done)
        pct=round(100*got/total)
        nxt=next((name for name in skills if name not in done),None)
        action=link('/new?'+urlencode({'skill':nxt}),'Подать на «'+nxt+'»') if nxt else '<small>Все навыки направления подтверждены</small>'
        rows+=f'<li class="path-row"><div class="path-head"><b>{e(direction)}</b><span>{got} из {total}</span></div><div class="path-bar" role="progressbar" aria-label="{e(direction)}" aria-valuemin="0" aria-valuemax="{total}" aria-valuenow="{got}"><i style="width:{pct}%"></i></div>{action}</li>'
    return '<section class="path"><h2>Путь по направлениям</h2><p class="sub">Каждое подтверждённое действие продвигает полосу. Следующий шаг предлагается автоматически.</p><ul>'+rows+'</ul></section>'

def review_queue(db,teacher):
    rows=db.execute("select a.id,a.skill,a.student,(select min(at) from events where app=a.id) submitted from apps a where a.teacher=? and a.status=? order by submitted, a.id",(teacher,PENDING)).fetchall()
    if not rows: return '<section class="queue-sum"><h2>Очередь проверки</h2><p class="sub">Все заявки обработаны.</p></section>'
    items=''.join(f'<li><a href="/app/{r["id"]}">{e(r["skill"])}</a><small>{e(ROLES.get(r["student"],r["student"]))} · подана {e(r["submitted"] or "—")} UTC</small></li>' for r in rows[:5])
    return ('<section class="queue-sum"><div class="queue-head"><div><h2>Очередь проверки</h2><p class="sub">Заявки ждут вашего решения. Начните с самой старой.</p></div>'
            f'<div class="queue-count"><b>{len(rows)}</b><span>на проверке</span></div></div>'
            f'<ol class="queue-list">{items}</ol>'
            +link(f'/app/{rows[0]["id"]}','Открыть самую старую заявку')+'</section>')

def employer_fit(db,skill):
    if not skill: return ''
    rows=db.execute('select p.name,max(a.checked) last from profiles p join apps a on a.student=p.id where p.published=1 and a.status=? and a.skill=? group by p.id order by last desc',(OK,skill)).fetchall()
    if not rows: return f'<section class="fit"><h2>{e(skill)}</h2><p class="sub">Пока нет опубликованных подтверждений этого навыка.</p></section>'
    latest=rows[0]['last'] or '—'
    return (f'<section class="fit"><div class="fit-head"><div><h2>{e(skill)}</h2><p class="sub">Студентов с подтверждённым навыком: {len(rows)}</p></div>'
            f'<div class="fit-count"><b>{len(rows)}</b><span>в каталоге</span></div></div>'
            f'<p class="fit-note">Последнее подтверждение: {e(latest)}</p></section>')

def new_form(selected=''):
    import json
    data=e(json.dumps({'example':PROJECT_EXAMPLE,'selected':selected if selected in SKILLS else '', 'tree':{k:list(v) for k,v in TREE.items()},'courses':COURSES,'skills':{k:v[0] for k,v in SKILLS.items()}},ensure_ascii=False))
    body='<details class="prefill"><summary>Предзаполнить по проекту DegreeOS</summary><p>Учебная заявка Анны по коду действующего каталога. Проверьте личный вклад перед отправкой. Предзаполнение заменит текстовые поля заявки.</p><button type="button" id="prefill">Заполнить пример SQL</button></details>'
    body+=f'<div id=config data-catalog="{data}"></div><fieldset><legend>Участие</legend><label>Тип проекта<select name=kind>{options(TYPES)}</select></label><label id=course>Предмет или тема курсовой<select name=course></select></label>'
    body+=field('Название проекта','project')+('<div class="period">'+field('Начало работы','period_from','month')+field('Окончание работы','period_to','month')+'</div>')+'<label>Формат работы<select name=format>'+options([IND,TEAM])+'</select></label>'+upload('Подтверждение участия · по желанию','participation')
    body+='</fieldset><fieldset><legend>Личный вклад</legend><label>Направление<select name=direction></select></label><label>Навык<select name=skill></select></label><p class=criterion id=criterion></p>'+area('Какую задачу выполнили лично вы, какое решение приняли и что получилось?','claim')+'<div id=team>'+area('За какую часть отвечали другие участники?','others')+'</div>'
    body+='</fieldset><fieldset><legend>Доказательство навыка</legend><p>Вставьте фрагмент работы, загрузите файл или укажите ссылку. Общий размер формы до 16 МБ.</p>'+upload('Файл результата','work')+area('Фрагмент результата работы','work_text',required=False)+field('Ссылка на результат · по желанию','url','url',False)+field('Где виден ваш вклад? Укажите слайды, лист, раздел или коммит','fragment')+upload('История версий или другой материал об авторстве · по желанию','authorship')+'</fieldset>'+button('Отправить на проверку','send')
    return intro('Подтвердить навык','Для каждого навыка подайте отдельную заявку. Один проект можно использовать повторно.')+'<article>'+form('/new',body)+'</article><script src="/form.js"></script>'

def review(db,a,role):
    i=a['id']
    teacher=role==a['teacher']
    files=db.execute('select id,label,name from files where app=? order by id',(i,)).fetchall()
    b=badge(a['status'])+intro(e(a['skill']),e(a['project'])+' · '+e(a['kind'])+' · '+e(a['format'])+' · '+e(a['period']))
    b+='<article><h2>Критерий проверки</h2><p class=criterion>'+e(SKILLS[a['skill']][0])+'</p><h3>Заявление студента</h3><p>'+e(a['claim'])+'</p>'
    if a['others']: b+='<h3>Вклад других участников</h3><p>'+e(a['others'])+'</p>'
    b+='<h3>Доказательства</h3><p>Указанный фрагмент · '+e(a['fragment'])+'</p>'
    if a['url']: b+=link(a['url'],'Открыть результат работы')
    for f in files: b+=f'<p>{e(f["label"])} · <a class="download" href="/file/{f["id"]}">{icon("download")}Скачать {e(f["name"])}</a></p>'
    b+='</article>'
    if teacher:
        b+=f'<section id="analysis"><h2>ИИ-разбор материалов</h2><form method="post" action="/app/{i}/analyze"><button class="action primary">Запустить ИИ-разбор</button><p role="status" aria-live="polite"></p></form>'
    report=db.execute('select report from ai_reports where app=?',(i,)).fetchone() if teacher else None
    if report and report['report']:
        data=json.loads(report['report'])
        b+='<details><summary>Предварительный разбор ИИ · '+e(data['rating'])+'</summary>'
        if data.get('provider'):
            b+='<p><b>'+e(data['provider'])+'</b> · '+e(data['model'])+'<br>Ответ получен '+e(data['received_at'])+'<br>ID ответа: '+e(data['completion_id'])+'</p>'
        elif data.get('source'): b+='<small>Источник · '+e(data['source'])+'</small>'
        for key,label in ai_review.LABELS.items():
            if data[key]: b+='<h3>'+label+'</h3><p>'+e(data[key])+'</p>'
        b+='</details>'
    elif teacher:
        b+='<details><summary>Предварительный разбор ИИ · Демопример</summary><p><b>Недостаточно данных.</b> Сверьте элементы критерия с указанным фрагментом «'+e(a['fragment'])+'». Содержание материалов автоматически не проверено.</p>'
        if a['url']: b+='<p>Ссылка недоступна для автоматического разбора в деморежиме. Откройте её вручную.</p>'
        labels={f['label'] for f in files}
        if 'Участие' in labels: b+='<p>Приложено подтверждение участия. Проверьте имя и проект в документе.</p>'
        if a['format']==TEAM: b+='<p>Командный результат сам по себе не устанавливает авторство решений. До сверки заявление о личном вкладе известно со слов студента.</p>'
        if labels & {'Авторство','Материал уточнения'}: b+='<p>Сопоставьте приложенный материал об авторстве с указанным фрагментом.</p>'
        b+='<p>Какое изменение в работе можно связать с вашим решением?</p></details>'
    if teacher: b+='</section>'
    b+='<article><h2>История заявки</h2><small>Преподаватель · '+e(ROLES.get(a['teacher'],WAIT))+'</small>'
    for r in db.execute('select * from events where app=? order by id',(i,)):
        b+=f'<p><b>{e(ROLES.get(r["actor"],r["actor"]))}</b> · {e(r["at"])} UTC<br>{e(r["message"])}</p>'
    b+='</article>'
    symbols={'oral':'save','ask':'message','approve':'check','reject':'close','reply':'send'}
    variants={'oral':'secondary','ask':'secondary','approve':'success','reject':'danger','reply':'primary'}
    def action(op,fields,title): return form(f'/app/{i}/{op}',fields+button(title,symbols[op],variants[op]))
    if role==a['student'] and a['status']==RETURNED: b+='<article>'+action('reply',area('Ответ преподавателю','reply')+upload('Дополнительный материал','extra'),'Отправить уточнение')+'</article>'
    if teacher:
        if a['oral']: b+='<article><b>Отмечено для устной проверки</b><p>'+e(a['oral_question'])+'</p><p>'+e(a['oral_result'])+'</p></article>'
        if a['basis']: b+='<article><h3>Основание подтверждения</h3>'+e(a['basis'])+'</article>'
        if a['status']==PENDING:
            for title,op,fields,submit_label in [
                ('Устная проверка','oral',field('Вопрос для беседы','question',value=a['oral_question'])+area('Итог беседы','result',a['oral_result'],False),'Сохранить отметку'),
                ('Запросить уточнение','ask',area('Вопрос студенту','question'),'Запросить уточнение'),
                ('Подтвердить','approve',area('Внутренняя заметка · основание проверки личного вклада','basis')+area('Публичная формулировка · какое действие и в каком объёме подтверждено','wording'),'Подтвердить'),
                ('Отклонить','reject',area('Причина для студента','reason'),'Отклонить')]:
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

def analyze(i,revision):
    if not ai_review.enabled(): return
    token=secrets.token_hex(16)
    with connect() as db:
        db.execute('delete from ai_jobs where app=? and started<?',(i,time.time()-180))
        if not db.execute('insert or ignore into ai_jobs values(?,?,?)',(i,token,time.time())).rowcount:
            return 'busy'
    try:
        return generate_report(i,revision,token)
    finally:
        with connect() as db: db.execute('delete from ai_jobs where app=? and token=?',(i,token))

def generate_report(i,revision,token):
    with connect() as db:
        a=db.execute('select skill,format,claim,others,fragment,url from apps where id=?',(i,)).fetchone()
        evidence=[dict(row) for row in db.execute('select label,name,substr(body,1,8000) as excerpt from files where app=? order by id desc limit 8',(i,))]
        messages=[row[0] for row in db.execute('select message from events where app=? order by id desc limit 8',(i,))]
    report=ai_review.analyze_application(dict(a),SKILLS[a['skill']][0],evidence,messages)
    if report:
        report['source']=ai_review.CLOSEROUTER_MODEL if os.getenv('CLOSEROUTER_API_KEY') else os.getenv('AI_MODEL','')
        with connect() as db:
            changed=db.execute('update ai_reports set report=? where app=? and revision=? and exists(select 1 from ai_jobs where app=? and token=?)',(json.dumps(report,ensure_ascii=False),i,revision,i,token)).rowcount
            return 'ready' if changed else 'stale'
    return 'failed'

@app.get('/healthz')
def health():
    with connect() as db: db.execute('select id from apps limit 1').fetchone()
    return {'status':'ok'}

def dispatch(request,cabinet,tasks):
    path=request.url.path
    try:
        with connect() as db:
            if request.method=='POST': db.execute('begin immediate')
            if cabinet.token:
                for role in ROLES:
                    if db.execute('select 1 from sessions where token=? and role=? and expires>?',(session_key(cabinet.token,role),role,time.time())).fetchone():
                        cabinet.role=role
                        break
            if request.method=='GET': return cabinet.show(db,path)
            if path.endswith('/analyze'):
                i=path.split('/')[2]
                a=cabinet.access(db,i)
                if cabinet.role!=a['teacher']: raise Problem(403,'Разбор доступен назначенному преподавателю')
                if not ai_review.enabled(): raise Problem(503,'ИИ-сервис не настроен. Укажите API-ключ в настройках сервера.')
                db.execute('insert or ignore into ai_reports values(?,0,NULL)',(i,))
                revision=db.execute('select revision from ai_reports where app=?',(i,)).fetchone()[0]
            else:
                result=cabinet.change(db,path)
            if path=='/new' or path.endswith('/reply'):
                i=int(result[0].split('/')[-1])
                revision=db.execute('select max(id) from events where app=?',(i,)).fetchone()[0]
                db.execute('insert or replace into ai_reports values(?,?,NULL)',(i,revision))
                tasks.add_task(analyze,i,revision)
        if path.endswith('/analyze'):
            outcome=analyze(i,revision)
            if outcome=='busy': raise Problem(409,'Разбор уже выполняется. Обновите результат через несколько секунд.')
            if outcome=='stale': raise Problem(409,'Материалы изменились. Запустите разбор ещё раз.')
            if outcome!='ready': raise Problem(502,'Не удалось получить заключение модели. Можно повторить попытку.')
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
            return cabinet.login_page(cabinet.val('role'),error=True)
        return cabinet.page('Сообщение',intro(e(ex.msg))+link('/','В кабинет'),ex.status)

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

for path in ['/','/login','/skills','/apps','/new','/app/{app_id:int}','/file/{file_id:int}','/passport/{student}','/style.css','/form.js','/controls.js','/book.js']:
    app.add_api_route(path,read_page,methods=['GET'])
for path in ['/login','/logout','/settings','/new','/app/{app_id:int}/{action}']:
    app.add_api_route(path,submit,methods=['POST'])

if __name__=='__main__':
    import uvicorn
    uvicorn.run(app,host='127.0.0.1',port=int(os.environ.get('PORT',8000)))
