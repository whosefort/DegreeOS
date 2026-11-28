"""Направления, критерии и профили участвующих экспертов."""
TREE = {
    'IT': {
        'SQL': ('Составить запрос, объяснить фильтры и группировку, сверить результат на контрольных данных.', ['finance']),
        'Python': ('Написать воспроизводимую обработку данных, показать тестовый вход и объяснить обработку пропусков.', []),
        'Архитектура приложений': ('Показать границы компонентов, поток данных и обосновать выбор архитектуры с учётом ограничений.', []),
    },
    'Стратегия и маркетинг': {
        'Конкурентный анализ': ('Обосновать выбор конкурентов, сравнить их по значимым параметрам и показать влияние сравнения на рекомендацию.', ['strategy']),
        'Исследование аудитории': ('Объяснить выбор респондентов, выделить закономерности и обосновать продуктовое решение.', ['strategy']),
        'Позиционирование продукта': ('Выделить сегмент, сформулировать ценностное предложение и подтвердить отличие от альтернатив.', ['strategy']),
    },
    'Финансы': {
        'Финансовое моделирование': ('Построить модель денежных потоков, объяснить допущения и проверить чувствительность результата.', ['finance']),
        'Юнит-экономика': ('Рассчитать доходы и переменные затраты на единицу и определить условия окупаемости.', ['finance']),
    },
    'Аналитика данных': {
        'Визуализация данных': ('Выбрать подходящий график, обозначить единицы измерения и сформулировать вывод.', []),
        'Планирование эксперимента': ('Сформулировать гипотезу, определить метрику и объяснить выбор контрольной группы.', []),
    },
}

SKILLS = {name: spec for branch in TREE.values() for name,spec in branch.items()}
COURSES = {
    'Предмет ВШБ': {'Стратегический менеджмент':['Конкурентный анализ','Исследование аудитории'],
                   'Корпоративные финансы':['Финансовое моделирование'],
                   'Прикладная аналитика':['SQL','Python','Визуализация данных']},
    'Курсовая': {'Стратегия выхода на рынок':['Конкурентный анализ','Исследование аудитории'],
                'Оценка инвестиционного проекта':['Финансовое моделирование','Юнит-экономика']},
}

SQL_WORK = """-- Контрольная выборка. Суммы в рублях.
WITH orders(channel, status, amount) AS (
  VALUES ('сайт','оплачен',1200), ('сайт','возврат',1200),
         ('приложение','оплачен',800), ('сайт','оплачен',300)
)
SELECT channel, COUNT(*) AS paid_orders, SUM(amount) AS revenue
FROM orders
WHERE status = 'оплачен'
GROUP BY channel
ORDER BY revenue DESC;
"""

def seed_sql(db):
    """Один воспроизводимый учебный кейс, в том числе при обновлении старой БД."""
    import json
    db.execute('create table if not exists seeded_cases(name text primary key, app integer not null)')
    row=db.execute("select app from seeded_cases where name='anna-sql-v1'").fetchone()
    if row: return row[0]
    wording='Марина сгруппировала оплаченные заказы по каналам и сверила количество и выручку на четырёх контрольных строках.'
    fragment='orders.sql: WHERE, GROUP BY и контрольная выборка VALUES; вывод — в проверка.txt.'
    app=db.execute("""insert into apps(student,skill,kind,project,period,format,claim,others,fragment,url,teacher,status,basis,wording,checked,level)
        values('anna','SQL','Предмет ВШБ','Выручка по каналам','май 2026','Индивидуальная работа',?,'',?,'','finance','Подтверждено',?,?,'2026-05-18',2)""",
        ('Отобрала оплаченные заказы, посчитала количество и сумму по каналам и проверила расчёт вручную.',fragment,
         'Учебная запись: на разборе студентка объяснила фильтр и воспроизвела обе суммы.',wording)).lastrowid
    for name,data in [('orders.sql',SQL_WORK),('проверка.txt','Сайт: 1200 + 300 = 1500, два заказа. Приложение: 800, один заказ. Строка возврата исключена.')]:
        db.execute('insert into files(app,label,name,body) values(?,?,?,?)',(app,'Результат работы',name,data.encode()))
    revision=db.execute('insert into events(app,actor,message) values(?,?,?)',(app,'finance','Learning confirmation · '+wording)).lastrowid
    report=dict(source='Codex · разбор контрольного запроса', rating='Частично', level=2,
                criteria='WHERE сохраняет три оплаченные строки из четырёх. GROUP BY разделяет каналы. При выполнении в SQLite запрос вернул сайт — 2 заказа и 1500 ₽, приложение — 1 заказ и 800 ₽. Обе строки совпали с ручной сверкой.',
                authorship='Файлы позволяют воспроизвести вычисление. В самих файлах нет истории изменений или подписи автора. Личный вклад известен из заявления и учебной заметки преподавателя.',
                reason='Запрос решает задачу суммы оплаченных заказов. Для чистой выручки при возврате ранее оплаченного заказа такой фильтр был бы недостаточен.',
                recommendation='В публичной формулировке сохранить ограничение «оплаченные заказы» и размер контрольной выборки.',
                question='Как изменится расчёт, если возврат связан с ранее учтённой оплатой?')
    db.execute('insert into ai_reports(app,revision,report) values(?,?,?)',(app,revision,json.dumps(report,ensure_ascii=False)))
    db.execute('insert into seeded_cases values(?,?)',('anna-sql-v1',app))
    return app


DEMO_STUDENTS = [
    # id, имя, программа, email, опубликован, подтверждённые навыки (навык, проект, формулировка, преподаватель)
    ('semga','Полина Береговая','Бакалавриат ВШБ','semga@example.org',1,[
        ('SQL','Каналы выручки за квартал','Написала запрос с группировкой по каналам и сверила его с контрольными данными.','finance',3),
        ('Python','Очистка выгрузки продаж','Подготовила воспроизводимую обработку выгрузки и объяснила обработку пропусков.','finance',2),
    ], ('Визуализация данных','Дашборд продаж','На разборе объяснила выбор графика и единицы измерения.','finance')),
    ('osetr','Артём Зуев','Бакалавриат ВШБ','osetr@example.org',1,[
        ('Конкурентный анализ','Выход на рынок доставки','Сравнила пять конкурентов по цене, охвату и каналам и обосновала выбор трёх.','strategy',3),
        ('Исследование аудитории','Интервью с покупателями','Провёл пять интервью и выделил два сегмента с разными мотивами покупки.','strategy',2),
    ], ('Позиционирование продукта','Позиционирование подписки','Выделил сегмент и сформулировал ценностное предложение, сверил его с альтернативами.','strategy')),
    ('lesh','Тимур Ахметов','Бакалавриат ВШБ','lesh@example.org',0,[
        ('Юнит-экономика','Экономика кофейни','Рассчитал выручку и переменные затраты на единицу и условия окупаемости.','finance',2),
    ], ('Финансовое моделирование','Модель кофейни','Построил модель денежных потоков и проверил чувствительность к аренде.','finance')),
    ('kefal','Вероника Ладина','Бакалавриат ВШБ','kefal@example.org',1,[
        ('Визуализация данных','Графики динамики продаж','Выбрала график для динамики и подписала единицы измерения.','strategy',1),
    ], ('Исследование аудитории','Опрос участников хакатона','Опросила 30 участников и выделила закономерность в выборе тарифа.','strategy')),
]


def seed_demo_students(db):
    """Демо-студенты с подтверждениями и заявками на проверке. Один раз, по флагу в seeded_cases."""
    db.execute('create table if not exists seeded_cases(name text primary key, app integer not null)')
    if db.execute("select 1 from seeded_cases where name='demo-students-v1'").fetchone(): return
    for sid,name,program,email,published,confirmed,pending in DEMO_STUDENTS:
        if db.execute('select 1 from profiles where id=?',(sid,)).fetchone(): continue
        db.execute('insert into profiles values(?,?,?,?,?)',(sid,name,program,email,published))
        for skill,project,wording,teacher,level in confirmed:
            app=db.execute("""insert into apps(student,skill,kind,project,period,format,claim,others,fragment,url,teacher,status,basis,wording,checked,level)
                values(?,?,'Курсовая',?,'2026',?,?,'','','',?,'Подтверждено','Проверено по материалам.',?,'2026-05-18',?)""",
                (sid,skill,project,'Индивидуальная работа',wording,teacher,wording,level)).lastrowid
            body=(wording+'\n\nПроект: '+project+'. Материал проверен преподавателем.\nКонтроль: результат сверен с исходными данными и повторён на втором наборе.').encode()
            db.execute('insert into files(app,label,name,body) values(?,?,?,?)',(app,'Work result',project+'.txt',body))
            db.execute('insert into events(app,actor,message) values(?,?,?)',(app,teacher,'Подтверждено · '+wording))
        skill,project,claim,teacher=pending
        app=db.execute("""insert into apps(student,skill,kind,project,period,format,claim,others,fragment,url,teacher,status,oral)
            values(?,?,'Курсовая',?,'2026','Индивидуальная работа',?,'','','',?,'На проверке',0)""",
            (sid,skill,project,claim,teacher)).lastrowid
        body=(claim+'\n\nПроект: '+project+'.\nЧто проверял преподаватель: соответствие критерию и личный вклад.\nРезультат: подготовлен отчёт и приложены исходные данные.').encode()
        db.execute('insert into files(app,label,name,body) values(?,?,?,?)',(app,'Work result',project+'.txt',body))
        db.execute('insert into events(app,actor,message) values(?,?,?)',(app,sid,'Application submitted'))
    db.execute("insert into seeded_cases values('demo-students-v1',0)")
