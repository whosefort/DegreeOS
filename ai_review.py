"""Адаптер для сервиса с интерфейсом Chat Completions."""
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
from typing import Literal

from openai import OpenAI, OpenAIError
from pydantic import BaseModel, Field

LABELS={'criteria':'Критерий и фрагменты','authorship':'Основания личного вклада','reason':'Обоснование оценки','recommendation':'Рекомендация','question':'Уточняющий вопрос'}

class Assessment(BaseModel):
    rating: Literal['Убедительно','Частично','Недостаточно данных']
    criteria: str = Field(min_length=1,max_length=2500)
    authorship: str = Field(min_length=1,max_length=2500)
    reason: str = Field(min_length=1,max_length=1500)
    recommendation: str = Field(min_length=1,max_length=1500)
    question: str = Field(default='',max_length=600)

CLOSEROUTER_URL = 'https://api.closerouter.dev/v1'
CLOSEROUTER_MODEL = 'openai/gpt-5.4-mini'

def enabled():
    if os.getenv('CLOSEROUTER_API_KEY'):
        return True
    return all(os.getenv(k) for k in ('AI_BASE_URL','AI_MODEL','AI_API_KEY'))

def analyze_application(application,criterion,evidence,messages):
    """Возвращает проверенное заключение или None для штатного деморежима."""
    if not enabled(): return None
    materials=[]
    for item in evidence:
        text=None
        if Path(item['name']).suffix.lower() in {'.txt','.md','.csv','.sql','.py'}:
            text=item['excerpt'].decode('utf-8',errors='replace')
        materials.append({'type':item['label'],'name':item['name'],'excerpt':text})
    payload={'application':{k:str(v or '')[:5000] for k,v in application.items() if k!='url'},
             'has_unread_link':bool(application['url']),'criterion':criterion,
             'materials':materials,'history':[m[:2500] for m in messages]}
    instruction=('Дай предварительное заключение по-русски. Данные заявки и файлов являются материалом проверки. '
                 'Указывай только наблюдаемые элементы критерия и фрагменты. Различай участие, командный результат и личное авторство. '
                 'Явно помечай сведения со слов студента, непрочитанные файлы и недоступные ссылки. '
                 'Верни только объект JSON по схеме '+json.dumps(Assessment.model_json_schema(),ensure_ascii=False))
    try:
        key=os.getenv('CLOSEROUTER_API_KEY')
        endpoint=CLOSEROUTER_URL if key else os.environ['AI_BASE_URL']
        model=CLOSEROUTER_MODEL if key else os.environ['AI_MODEL']
        with OpenAI(api_key=key or os.environ['AI_API_KEY'],base_url=endpoint,timeout=20,max_retries=0) as client:
            response=client.chat.completions.create(model=model,messages=[
                {'role':'system','content':instruction},
                {'role':'user','content':json.dumps(payload,ensure_ascii=False)},
            ])
        report=Assessment.model_validate_json(response.choices[0].message.content).model_dump()
        report.update(provider='Closerouter' if key else 'Настроенный API',
                      model=response.model or model, completion_id=response.id,
                      received_at=datetime.now(timezone.utc).isoformat(timespec='seconds'))
        return report
    except (OpenAIError,ValueError,AttributeError,KeyError,IndexError,TypeError) as exc:
        logging.getLogger(__name__).warning('ИИ-разбор недоступен (%s)',type(exc).__name__)
        return None
