"""Проверка сохранённого ответа для стартовой SQL-компетенции Анны."""
import json
import sqlite3
from pathlib import Path
from server import DB

def main():
    uri=Path(DB).resolve().as_uri()+'?mode=ro'
    with sqlite3.connect(uri,uri=True) as db:
        row=db.execute("""SELECT a.id, r.report FROM seeded_cases s
            JOIN apps a ON a.id=s.app LEFT JOIN ai_reports r ON r.app=a.id
            WHERE s.name='anna-sql-v1' AND a.student='anna' AND a.skill='SQL'""").fetchone()
    if not row:
        print('The starting SQL application has not been created yet.')
        return 1
    report=json.loads(row[1] or '{}')
    print(f'Ilya Orlov cabinet → /app/{row[0]}')
    if report.get('provider')!='Closerouter' or not report.get('completion_id'):
        print('No saved Closerouter receipt. Current source:',report.get('source','no assessment'))
        return 1
    for key in ('provider','model','completion_id','received_at','rating','criteria'):
        print(f'{key}: {report[key]}')
    return 0

if __name__=='__main__':
    raise SystemExit(main())
