"""Интерактивная установка на VPS. Позиционный домен сохраняет режим генерации .env."""
import argparse
import getpass
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import deploy_proxy as proxy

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
    parser.add_argument('--hackathon-passwords', action='store_true', help='Применить пароль хакатона ко всем четырём кабинетам')
    args = parser.parse_args()
    env = Path('.env')
    text = env.read_text() if env.exists() else ''
    settings = dict(line.split('=',1) for line in text.splitlines() if '=' in line)
    values = {}
    if args.hackathon_passwords:
        if args.domain or not env.exists():
            parser.error('Для новой установки запустите ./deploy.sh без аргументов.')
        save(update(text,{'PASSWORD_'+role:'hackathon2026' for role in ('ANNA','STRATEGY','FINANCE','EMPLOYER')}))
        subprocess.run(['docker','compose','up','-d','--build','--no-deps','--wait','app'],check=True)
        print('Пароль хакатона применён ко всем четырём кабинетам.')
        return
    if args.domain:
        if env.exists():
            parser.exit(1,'Файл .env уже существует.\n')
        domain = args.domain.lower()
        if not DOMAIN.fullmatch(domain):
            parser.error('Укажите доменное имя без протокола и пути')
    else:
        listeners, mapped = proxy.inventory()
        kind = proxy.owner(listeners,mapped)
        if proxy.deployed(settings):
            previous=settings.get('DOMAIN','localhost')
            port=settings.get('APP_PORT','8000')
            if confirm('Обнаружена установленная версия. Просто перезапустить её без сборки и изменения настроек?'):
                subprocess.run(['docker','compose','restart'],check=True)
                if proxy.verify(previous,port): return
                if not confirm('Перейти к настройке домена и прокси?'): sys.exit(1)
        configure=False
        use_domain = confirm('Разместить приложение на домене с HTTPS?',settings.get('DOMAIN','') != 'localhost')
        domain = 'localhost'
        external_proxy = False
        port = settings.get('APP_PORT','8000')
        if use_domain:
            current = settings.get('DOMAIN','')
            if not current or current=='localhost': current='degreeos.gateservices.org'
            print('Направьте DNS домена на IP этого VPS и выберите, какой веб-сервер будет принимать HTTPS.')
            while True:
                domain = (input(f'Домен [{current}]: ').strip() or current).lower()
                if DOMAIN.fullmatch(domain):
                    break
                print('Введите полное доменное имя, например passport.example.org.')
            own_id=proxy.output('docker','compose','ps','-q','caddy') if settings else ''
            own_name=proxy.output('docker','inspect','-f','{{.Name}}',own_id).lstrip('/') if own_id else ''
            own_proxy=bool(mapped) and all(line.split()[0]==own_name for line in mapped)
            if kind and not own_proxy:
                print('Обнаружен владелец портов:',kind)
                external_proxy=True
                if kind in ('nginx','caddy'):
                    configure=confirm(f'Настроить {kind} для {domain} и применить конфигурацию?')
                else:
                    print('Настройте домен в панели обнаруженного прокси. Для контейнерного прокси используйте общую сеть с DegreeOS и upstream app:8000.')
            else:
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
            values[name] = 'hackathon2026'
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
    if external_proxy and configure:
        proxy.apply_proxy(kind,domain,port)
    if external_proxy and not configure:
        print(f'Для {domain} настройте HTTPS и проксирование на http://127.0.0.1:{port} с сохранением заголовка Host.')
        print(f'Проверка приложения на VPS: curl -fsS http://127.0.0.1:{port}/healthz')
    else:
        print('Адрес приложения: '+('https://'+domain if use_domain else 'http://localhost:'+port))
    if not proxy.verify(domain,port):
        sys.exit('Контейнеры запущены. Проверьте маршрут домена, сертификат и настройки origin в Cloudflare.')
    if not use_domain:
        print(f'Для доступа с компьютера используйте SSH-туннель: ssh -L {port}:localhost:{port} user@vps')

if __name__ == '__main__':
    try:
        main()
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        sys.exit(f'Ошибка установки: {error}')
    except (KeyboardInterrupt,EOFError):
        sys.exit('Установка прервана.')
