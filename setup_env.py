"""Интерактивная установка на VPS. Позиционный домен сохраняет режим генерации .env."""
import argparse
import getpass
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile

DOMAIN = re.compile(r'(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}')
LOCAL_FILES = 'compose.yaml:compose.local.yaml'

def confirm(prompt, default=True):
    while True:
        answer = input(prompt + (' [Да/нет] ' if default else ' [да/Нет] ')).strip().lower()
        if not answer:
            return default
        if answer in ('да','д','y','yes'):
            return True
        if answer in ('нет','н','n','no'):
            return False
        print('Введите «да» или «нет».')

def update(text, values):
    lines = []
    for line in text.splitlines():
        name = line.partition('=')[0].strip()
        if name in values:
            line = name + '=' + values[name]
        lines.append(line)
    existing = {line.partition('=')[0].strip() for line in lines}
    lines.extend(k+'='+v for k,v in values.items() if k not in existing)
    return '\n'.join(lines)+'\n'

def save(text):
    with tempfile.NamedTemporaryFile(mode='w',dir='.',delete=False) as f:
        f.write(text)
    os.replace(f.name,'.env')

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('domain', nargs='?')
    args = parser.parse_args()
    env = Path('.env')
    text = env.read_text() if env.exists() else ''
    settings = dict(line.split('=',1) for line in text.splitlines() if '=' in line)
    values = {}
    if args.domain:
        if env.exists():
            parser.exit(1,'Файл .env уже существует.\n')
        domain = args.domain.lower()
        if not DOMAIN.fullmatch(domain):
            parser.error('Укажите доменное имя без протокола и пути')
    else:
        use_domain = confirm('Разместить приложение на домене с HTTPS?',settings.get('DOMAIN','') != 'localhost')
        domain = 'localhost'
        external_proxy = False
        port = settings.get('APP_PORT','8000')
        if use_domain:
            current = settings.get('DOMAIN','')
            print('Направьте DNS домена на IP этого VPS и выберите, какой веб-сервер будет принимать HTTPS.')
            while True:
                domain = (input(f'Домен [{current}]: ').strip() or current).lower()
                if DOMAIN.fullmatch(domain):
                    break
                print('Введите полное доменное имя, например passport.example.org.')
            external_proxy = confirm('Использовать существующий HTTPS-прокси на VPS (например, если 80/443 уже заняты)?',
                                     settings.get('COMPOSE_FILE') == LOCAL_FILES)
        if external_proxy or not use_domain:
            while True:
                port = input(f'Свободный порт приложения на 127.0.0.1 [{port}]: ').strip() or port
                if port.isascii() and port.isdecimal() and 1 <= int(port) <= 65535:
                    break
                port = '8000'
                print('Введите номер порта от 1 до 65535.')
            values['APP_PORT'] = port
        values['COMPOSE_FILE'] = LOCAL_FILES if external_proxy or not use_domain else 'compose.yaml'
        key = getpass.getpass('API-ключ Closerouter (Enter — сохранить текущий или пропустить): ').strip()
        if key:
            if not re.fullmatch(r"[!-~]+",key) or "'" in key or chr(92) in key:
                parser.error('Ключ содержит неподдерживаемые символы')
            values['CLOSEROUTER_API_KEY'] = "'"+key+"'"
    values['DOMAIN'] = domain
    for role in ('ANNA','STRATEGY','FINANCE','EMPLOYER'):
        name = 'PASSWORD_'+role
        if not settings.get(name):
            values[name] = secrets.token_urlsafe(32)
    if 'CLOSEROUTER_API_KEY' not in settings:
        values.setdefault('CLOSEROUTER_API_KEY','')
    save(update(text,values))
    print('Настройки и пароли кабинетов сохранены в .env с правами 600.')
    if args.domain or not confirm('Собрать и запустить приложение сейчас?'):
        print('Для запуска выполните docker compose up -d --build --remove-orphans.')
        return
    cmd = ['docker','compose','up','-d','--build','--remove-orphans','--wait']
    try:
        subprocess.run(cmd,check=True)
        if external_proxy or not use_domain:
            # A proxy from a previous domain deployment may still be running.
            subprocess.run(['docker','compose','--profile','public-domain','stop','caddy'],check=True)
    except (OSError,subprocess.CalledProcessError):
        sys.exit('Запуск не завершён. См. сообщение Docker выше. Если порт 80 или 443 занят, повторите ./deploy.sh и выберите существующий HTTPS-прокси. Если занят порт приложения, укажите другой свободный порт.')
    if external_proxy:
        print(f'Для {domain} настройте HTTPS и проксирование на http://127.0.0.1:{port} с сохранением заголовка Host.')
        print(f'Проверка приложения на VPS: curl -fsS http://127.0.0.1:{port}/healthz')
    else:
        print('Адрес приложения: '+('https://'+domain if use_domain else 'http://localhost:'+port))
    if not use_domain:
        print(f'Для доступа с компьютера используйте SSH-туннель: ssh -L {port}:localhost:{port} user@vps')

if __name__ == '__main__':
    try:
        main()
    except (KeyboardInterrupt,EOFError):
        sys.exit('Установка прервана.')
