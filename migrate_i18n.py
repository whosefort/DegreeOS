"""Разовый перевод сохранённых русских меток и сообщений на ключи английского интерфейса.

Запуск на VPS (один раз, после обновления исходников и перед рестартом приложения):

    docker compose exec -T app python -m migrate_i18n --dry-run
    docker compose exec -T app python -m migrate_i18n

Меняются только подписи файлов и сообщения истории. Статусы, роли, типы проектов,
навыки, оценки ИИ и тексты заявок не трогаются. Скрипт идемпотентен.
Перед запуском сделайте резервную копию базы (см. README).
"""
import argparse
import sqlite3
import sys

import server

LABEL_MAP = {
    'Фрагмент результата': 'Result fragment',
    'Результат работы': 'Work result',
    'Участие': 'Participation',
    'Авторство': 'Authorship',
    'Материал уточнения': 'Clarification material',
}
FILE_NAME_MAP = {
    'Фрагмент работы.txt': 'Work fragment.txt',
}
MESSAGE_EXACT = {
    'Заявка отправлена': 'Application submitted',
}
MESSAGE_PREFIX = {
    'Учебное подтверждение: ': 'Learning confirmation: ',
    'Подтверждено: ': 'Confirmed: ',
    'Причина отказа: ': 'Reason for rejection: ',
    'Вопрос: ': 'Question: ',
}
MESSAGE_PREFIX_COURSE = 'Заявка отправлена: '


def plan(db):
    changes = []
    for old, new in LABEL_MAP.items():
        n = db.execute('select count(*) from files where label=?', (old,)).fetchone()[0]
        if n:
            changes.append(('files.label', old, new, n))
    for old, new in FILE_NAME_MAP.items():
        n = db.execute('select count(*) from files where name=?', (old,)).fetchone()[0]
        if n:
            changes.append(('files.name', old, new, n))
    for old, new in MESSAGE_EXACT.items():
        n = db.execute("select count(*) from events where replace(message,' · ',': ')=?", (old,)).fetchone()[0]
        if n:
            changes.append(('events.message', old, new, n))
    prefixes = list(MESSAGE_PREFIX) + [MESSAGE_PREFIX_COURSE]
    rows = db.execute("select id, replace(message,' · ',': ') message from events where " + ' or '.join("replace(message,' · ',': ') like ?" for _ in prefixes),
                      [p + '%' for p in prefixes]).fetchall()
    if rows:
        changes.append(('events.message (prefixed)', '—', '—', len(rows)))
    return changes


def apply(db):
    for old, new in LABEL_MAP.items():
        db.execute('update files set label=? where label=?', (new, old))
    for old, new in FILE_NAME_MAP.items():
        db.execute('update files set name=? where name=?', (new, old))
    db.execute("update events set message=replace(message,' · ',': ')")
    for old, new in MESSAGE_EXACT.items():
        db.execute('update events set message=? where message=?', (new, old))
    for old, new in MESSAGE_PREFIX.items():
        for row in db.execute('select id, message from events where message like ?', (old + '%',)).fetchall():
            db.execute('update events set message=? where id=?', (new + row[1][len(old):], row[0]))
    for row in db.execute('select id, message from events where message like ?', (MESSAGE_PREFIX_COURSE + '%',)).fetchall():
        db.execute('update events set message=? where id=?',
                   ('Application submitted: ' + row[1][len(MESSAGE_PREFIX_COURSE):], row[0]))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--dry-run', action='store_true', help='показать изменения без записи')
    args = parser.parse_args(argv)
    with sqlite3.connect(server.DB) as db:
        db.row_factory = sqlite3.Row
        changes = plan(db)
        if not changes:
            print('Русских меток и сообщений для перевода не найдено.')
            return 0
        for table, old, new, count in changes:
            print(f'{table}: {old!r} → {new!r} ({count})')
        if args.dry_run:
            print('Режим проверки: изменения не записаны.')
            return 0
        apply(db)
        db.commit()
        print('Готово.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
