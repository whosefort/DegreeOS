"""Сквозной HTTP-сценарий с отдельными cookie и временной базой."""
from fastapi.testclient import TestClient
import tempfile
from unittest.mock import patch
import unittest
from pathlib import Path
from urllib.parse import urlencode
import server

class Scenario(unittest.TestCase):
    def test_passport(self):
        with tempfile.TemporaryDirectory() as tmp:
            old=server.DB
            self.addCleanup(setattr,server,'DB',old)
            server.DB=str(Path(tmp)/'test.db')
            self.enterContext(patch.dict('os.environ',{'PASSPORT_MODE':'demo','AI_API_KEY':'','CLOSEROUTER_API_KEY':''}))
            client=self.enterContext(TestClient(server.app,follow_redirects=False))
            cookies={}
            def request(role,path,data=None,files=None,status=200):
                client.cookies.clear()
                if role in cookies: client.cookies.set('sid',cookies[role])
                if data is None: res=client.get(path)
                else: res=client.post(path,data=data,files=files)
                self.assertEqual(res.status_code,status,res.text)
                if 'sid' in res.cookies: cookies[role]=res.cookies['sid']
                return res.headers.get('Location') or res.text
            for role in server.ROLES: request(role,'/login',dict(role=role,password="hackathon2026"),status=303)
            settings=dict(email='anna@example.org',published='on')
            request('anna','/settings',settings,status=303)
            skill='Конкурентный анализ'
            catalog='/?'+urlencode(dict(name='марина',skill=skill))
            data=dict(skill=skill,kind='Кейс-чемпионат',project='Выход на новый рынок',period='май 2026',format=server.TEAM,claim='Выбрала конкурентов и сравнила тарифы',others='Коллеги оценили спрос',fragment='Слайды 5–7')
            app=request('anna','/new',data,{'work':('slides.txt','Слайд 5: Таблица сравнения тарифов'),'participation':('certificate.txt','Марина: финалист')},303)
            self.assertNotIn('Open passport',request('employer',catalog))
            import re
            work_url=re.search(r'href="(/file/\d+)"',request('strategy',app)).group(1)
            self.assertIn('Таблица',request('strategy',work_url))
            request('finance',app,status=403)
            request('employer',work_url,status=403)
            question='Почему исключены крупнейшие игроки?'
            request('strategy',app+'/ask',dict(question=question),status=303)
            self.assertIn(question,request('anna',app))
            request('anna',app+'/reply',dict(reply='Выбрала компании с тем же сегментом клиентов'),{'extra':('history.txt','История правок Анны')},303)
            self.assertIn('history.txt',request('strategy',app))
            wording='Марина сравнила тарифы пяти конкурентов и предложила изменить стартовый пакет.'
            request('strategy',app+'/approve',dict(basis='Сверены автор и история изменений',wording=wording,level='2'),status=303)
            self.assertIn('Open passport',request('employer',catalog))
            page=request('employer','/passport/anna')
            for s in [wording,'mailto:anna@example.org','Intermediate']: self.assertIn(s,page)
            focused=request('employer','/passport/anna?'+urlencode([('skill',skill)]))
            for value in ['Matched by skill',server.C(skill,'en'),'Intermediate']: self.assertIn(value,focused)
            for s in [question,'history.txt','Сверены автор']: self.assertNotIn(s,page)
            request('employer',app,status=403)
            request('employer','/file/3',status=403)
            request('anna','/settings',dict(email=settings['email']),status=303)
            request('employer','/passport/anna',status=404)
            self.assertNotIn('Open passport',request('employer',catalog))

    def test_waiting_and_final_decisions_after_restart(self):
        folder=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(server,'DB',str(Path(folder)/'database')))
        self.enterContext(patch.dict('os.environ',{'PASSPORT_MODE':'demo','AI_API_KEY':'','CLOSEROUTER_API_KEY':''}))
        skill='Визуализация данных'
        data=dict(skill=skill,kind='Хакатон',project='График',period='Май',format=server.IND,
                  claim='Выбрала график',fragment='Лист 1',url='https://example.org/result')
        with TestClient(server.app,follow_redirects=False) as client:
            client.post('/login',data={'role':'anna','password':'hackathon2026'})
            for missing in ('claim','fragment','url'):
                with self.subTest(missing=missing):
                    self.assertEqual(client.post('/new',data={**data,missing:''}).status_code,400)
            self.assertEqual(client.post('/new',data={**data,'url':'https://[invalid'}).status_code,400)
            self.assertEqual(client.post('/new',data={**data,'kind':'Предмет ВШБ','course':'Корпоративные финансы'}).status_code,400)
            self.assertEqual(client.post('/new',data={**data,'format':server.TEAM}).status_code,400)
            app=client.post('/new',data=data).headers['location']
            self.assertIn(server.WAIT,client.get(app).text)
            client.post('/login',data={'role':'finance','password':'hackathon2026'})
            self.assertEqual(client.get(app).status_code,403)
        criterion=server.SKILLS[skill][0]
        with patch.dict(server.SKILLS,{skill:(criterion,['finance'])}), TestClient(server.app,follow_redirects=False) as client:
            client.post('/login',data={'role':'finance','password':'hackathon2026'})
            self.assertIn(server.PENDING,client.get(app).text)
            for action,fields in [('ask',{'question':''}),('approve',{'basis':'проверка','wording':'','level':'2'}),('reject',{'reason':''})]:
                self.assertEqual(client.post(app+'/'+action,data=fields).status_code,400)
            self.assertEqual(client.post(app+'/approve',data={'wording':'итог','basis':'заметка'}).status_code,400)
            self.assertEqual(client.post(app+'/reject',data={'reason':'Нет шкалы'}).status_code,303)
            self.assertEqual(client.post(app+'/approve',data={'wording':'итог','basis':'заметка'}).status_code,409)
        with TestClient(server.app,follow_redirects=False) as client:
            client.post('/login',data={'role':'anna','password':'hackathon2026'})
            page=client.get(app).text
            for value in (server.NO,'Нет шкалы',server.ROLES['finance']): self.assertIn(value,page)
            self.assertEqual(client.post(app+'/reply',data={'reply':'пояснение'}).status_code,409)
            client.post('/logout')
            self.assertEqual(client.get(app).status_code,403)

    def test_seed_and_taxonomy(self):
        folder=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(server,'DB',str(Path(folder)/'db')))
        self.enterContext(patch.dict('os.environ',{'PASSPORT_MODE':'demo','CLOSEROUTER_API_KEY':'','AI_API_KEY':''}))
        with TestClient(server.app) as client:
            app=server.init()
            client.post('/login',data={'role':'anna','password':'hackathon2026'})
            tree=client.get('/skills').text
            for name in ('IT','SQL','Python','Application architecture','Finance'): self.assertIn(name,tree)
            client.cookies.set('lang','ru')
            self.assertIn('Архитектура приложений',client.get('/skills').text)
            client.cookies.set('lang','en')
            self.assertIn('SQL',client.get('/').text)
            with server.connect() as db:
                self.assertEqual(db.execute('select count(*) from apps where student=? and skill=?',('anna','SQL')).fetchone()[0],1)
                query=db.execute('select body from files where app=? and name=?',(app,'orders.sql')).fetchone()[0].decode()
                self.assertEqual([tuple(row) for row in db.execute(query)],[('сайт',2,1500),('приложение',1,800)])
            client.post('/login',data={'role':'finance','password':'hackathon2026'})
            self.assertIn('Codex: разбор контрольного запроса',client.get(f'/app/{app}').text)
        report=dict(completion_id='test-receipt',provider='Closerouter',model='test',received_at='2026-05-18',criteria='Запрос проверен',rating='Частично',authorship='Нет истории',reason='Учебный пример',recommendation='Сверить автора',question='')
        with patch.dict('os.environ',{'CLOSEROUTER_API_KEY':'test'}), patch('ai_review.analyze_application',return_value=report) as provider:
            with TestClient(server.app): pass
            with TestClient(server.app): pass
            provider.assert_called_once()
            self.assertIn(b'GROUP BY',next(item['excerpt'] for item in provider.call_args.args[2] if item['name']=='orders.sql'))

    def test_vps_and_provider(self):
        import json
        import httpx2 as httpx
        settings={'PASSPORT_MODE':'production','CLOSEROUTER_API_KEY':'test'}
        for role in server.ROLES: settings['PASSWORD_'+role.upper()]='hackathon2026'
        self.enterContext(patch.dict('os.environ',settings))
        folder=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(server,'DB',str(Path(folder)/'db')))
        with patch('ai_review.enabled',return_value=False):
            client=self.enterContext(TestClient(server.app,base_url='https://testserver',follow_redirects=False))
        self.assertEqual(client.get('/healthz').json(),{'status':'ok'})
        front=client.get('/').text
        self.assertEqual(front.count('type="password"'),0)
        self.assertIn('href="/login"',front)
        for role in server.ROLES:
            self.assertIn('href="/login?role='+role+'"',client.get('/login').text)
            selected=client.get('/login',params={'role':role})
            self.assertEqual(selected.text.count('type="password"'),1)
            self.assertIn('name="role" value="'+role+'"',selected.text)
            self.assertIn(server.ROLES[role],selected.text)
            self.assertNotIn('sid',client.cookies)
        wrong=client.post('/login',data={'role':'finance','password':'wrong'})
        self.assertIn(server.ROLES['finance'],wrong.text)
        self.assertNotIn('sid',client.cookies)
        self.assertEqual(client.post('/login',data={'role':'strategy'}).status_code,403)
        response=client.post('/login',data={'role':'anna','password':settings['PASSWORD_ANNA']})
        self.assertIn('Secure',response.headers['set-cookie'])
        data=dict(skill='Конкурентный анализ',kind='Хакатон',format=server.IND,project='Тарифы',period='май',claim='Сравнила тарифы',fragment='таблица',url='https://example.org/work')
        assessment=dict(action='approve',rating='Частично',level=2,criteria='Сравнение тарифов',authorship='Со слов студента',reason='Нет истории',recommendation='Проверить автора',question='')
        calls=[]
        def respond(request):
            calls.append(request)
            return httpx.Response(200,json={'id':'test','created':1,'model':'deepseek/deepseek-v4.1-flash-1017','object':'chat.completion','choices':[{'index':0,'finish_reason':'stop','message':{'role':'assistant','content':json.dumps(assessment)}}]})
        def timeout(request):
            raise httpx.ReadTimeout('timeout',request=request)
        with patch.object(httpx.HTTPTransport,'handle_request',side_effect=respond):
            first=client.post('/new',data=data,files={'work':('sample.txt','Тарифы')})
        self.assertEqual(len(calls),1)
        self.assertEqual(str(calls[0].url),'https://api.closerouter.dev/v1/chat/completions')
        self.assertEqual(calls[0].headers['Authorization'],'Bearer test')
        self.assertEqual(json.loads(calls[0].content)['model'],'deepseek/deepseek-v4.1-flash-1017')
        with patch.object(httpx.HTTPTransport,'handle_request',side_effect=timeout):
            second=client.post('/new',data=data)
        for response in [first,second]: self.assertEqual(response.status_code,303)
        client.post('/login',data={'role':'strategy','password':settings['PASSWORD_STRATEGY']})
        teacher_page=client.get(first.headers['location']).text
        for value in ['Preliminary AI review: Частично','Closerouter','deepseek/deepseek-v4.1-flash-1017','Response ID: test','Response received','data-action="approve"']:
            self.assertIn(value,teacher_page)
        manual=first.headers['location']+'/analyze'
        app_id=int(first.headers['location'].split('/')[-1])
        with server.connect() as db:
            token=server.reserve_review(db,app_id)
        self.assertIn('data-pending="1"',client.get(first.headers['location']).text)
        with patch('ai_review.analyze_application') as duplicate:
            self.assertEqual(client.post(manual).status_code,303)
            duplicate.assert_not_called()
        with server.connect() as db:
            db.execute('delete from ai_jobs where app=? and token=?',(app_id,token))
        retries=[]
        def retry_once(request):
            retries.append(request)
            if len(retries)==1: return timeout(request)
            return respond(request)
        with patch.object(httpx.HTTPTransport,'handle_request',side_effect=retry_once):
            before=len(calls)
            self.assertEqual(client.post(manual).status_code,303)
            self.assertEqual(len(calls),before+1)
            self.assertEqual(len(retries),2)
        with patch.object(httpx.HTTPTransport,'handle_request',side_effect=timeout):
            self.assertEqual(client.post(manual).status_code,303)
        page=client.get(first.headers['location']).text
        self.assertIn('Response ID: test',page)
        self.assertIn('The AI provider did not respond in time.',page)
        client.cookies.set('lang','ru')
        self.assertIn('ИИ-провайдер не ответил вовремя',client.get(first.headers['location']).text)
        client.cookies.delete('lang')
        self.assertIn('could not be completed',client.get(second.headers['location']).text)
        with patch('ai_review.extract_json',side_effect=server.ai_review.ReviewError('bad_json','Invalid JSON')):
            with patch.object(httpx.HTTPTransport,'handle_request',side_effect=respond):
                self.assertEqual(client.post(manual).status_code,303)
        page=client.get(first.headers['location']).text
        self.assertIn('data-pending="0"',page)
        self.assertIn('Invalid JSON',page)
        self.assertIn('Response ID: test',page)
        for role in ['anna','finance','employer']:
            client.post('/login',data={'role':role,'password':'hackathon2026'})
            self.assertEqual(client.post(manual).status_code,403)

class AiFormatTests(unittest.TestCase):
    def test_accepts_fenced_json_and_requires_level(self):
        import json as _json
        import ai_review
        data={'rating':'Убедительно','level':3,'criteria':'c','authorship':'a','reason':'r','recommendation':'rec','question':''}
        fenced='Вот результат:\n```json\n'+_json.dumps(data,ensure_ascii=False)+'\n```'
        self.assertEqual(ai_review.extract_json(fenced)['level'],3)
        wrapped='<think>{"level": 1}</think>\n{}\n'+_json.dumps(data)+'\nГотово.'
        self.assertEqual(ai_review.validate(ai_review.extract_json(wrapped))['level'],3)
        self.assertEqual(ai_review.extract_json(_json.dumps(data)+'\nГотово.')['level'],3)

        self.assertEqual(ai_review.validate(data)['level'],3)
        with self.assertRaises(ai_review.ReviewError) as ctx:
            ai_review.validate({k:v for k,v in data.items() if k!='level'})
        self.assertIn('level',ctx.exception.missing)
        with self.assertRaises(ai_review.ReviewError):
            ai_review.extract_json('no json here')

    def test_rejects_ambiguous_or_invalid_json(self):
        import ai_review
        for content in ('{"level":1,"level":2}', '{'*65, '['*2000+'{'+']'*2000, '{"level":'):
            with self.subTest(content=content[:40]), self.assertRaises(ai_review.ReviewError):
                ai_review.extract_json(content)
        report=dict(rating='Частично',level=2,criteria='Valid',authorship='Author',
                    reason='Reason',recommendation='Check')
        for change in ({'level':'2'},{'criteria':'  '},{'extra':'unexpected'}):
            with self.subTest(change=change), self.assertRaises(ai_review.ReviewError):
                ai_review.validate({**report,**change})

    def test_local_assessment_reads_demo_materials(self):
        import ai_review
        report=ai_review.local_assessment(
            {'claim':'Описала действие и решение подробно, проверила результат на двух наборах данных.'},
            'Критерий',
            [{'label':'Work result','name':'proof.txt','excerpt':'проверка результата на данных'.encode()}])
        self.assertIn(report['level'],(1,2,3))
        self.assertEqual(report['rating'],'Убедительно')
        self.assertIn('Локальная проверка',report['source'])


class LevelAndGroupingTests(unittest.TestCase):
    def test_analyze_demo_app_and_level_in_passport(self):
        folder=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(server,'DB',str(Path(folder)/'db')))
        with TestClient(server.app) as client:
            server.init()
            with server.connect() as db:
                app=db.execute('select id from apps where status=? and teacher=? limit 1',(server.PENDING,'finance')).fetchone()[0]
            client.post('/login',data={'role':'finance','password':'hackathon2026'})
            page=client.get(f'/app/{app}').text
            self.assertIn('name=level',page)
            self.assertIn('AI suggests:',page)
            result=client.post(f'/app/{app}/analyze')
            self.assertEqual(result.status_code,200)
            self.assertIn('/app/'+str(app),str(result.url))
            refreshed=client.get(f'/app/{app}').text
            self.assertIn('AI suggests level',refreshed)
            self.assertNotIn('could not be completed',refreshed)
            with server.connect() as db:
                row=db.execute('select report from ai_reports where app=?',(app,)).fetchone()
            self.assertIn('"level"',row['report'])

    def test_student_list_groups_by_skill(self):
        folder=self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(server,'DB',str(Path(folder)/'db')))
        with TestClient(server.app) as client:
            server.init()
            client.post('/login',data={'role':'anna','password':'hackathon2026'})
            page=client.get('/apps').text
            self.assertIn('class="app-group"',page)

if __name__=='__main__': unittest.main()
