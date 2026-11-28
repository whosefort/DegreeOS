"""Проверки VPS и настройка прокси на хосте Ubuntu."""
import getpass
import grp
import http.client
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

def output(*cmd):
    return subprocess.check_output(cmd, text=True).strip()

def inventory():
    listeners = output('ss', '-H', '-ltnp', '( sport = :80 or sport = :443 )')
    bindings = output('docker','ps','--format','{{.Names}}\t{{.Ports}}')
    mapped = [line for line in bindings.splitlines() if re.search(r':(?:80|443)->',line)]
    print('Слушатели портов 80/443:', listeners or 'нет', sep='\n')
    if mapped:
        print('Публикации Docker:', *mapped, sep='\n')
    return listeners, mapped

def owner(listeners, mapped):
    if mapped:
        return 'docker'
    names=set(re.findall(r'"([^"]+)"',listeners))
    if names == {'nginx'}: return 'nginx'
    if names == {'caddy'}: return 'caddy'
    return 'unknown' if listeners else ''

def deployed(settings):
    if not settings: return False
    services=['app']
    if settings.get('COMPOSE_FILE','compose.yaml')=='compose.yaml':
        services.append('caddy')
    for service in services:
        cid=output('docker','compose','ps','-aq',service)
        if not cid: return False
        state=output('docker','inspect','-f','{{.State.Status}}',cid)
        if state not in ('running','exited'): return False
    return True

def healthy(url, domain=None):
    cmd=['curl','--silent','--fail','--max-time','5']
    if domain:
        # Origin CA certificates may be trusted by Cloudflare only.
        cmd.extend(['--noproxy','*','--insecure','--resolve',f'{domain}:443:127.0.0.1'])
    try:
        return json.loads(output(*cmd,url)) == {'status':'ok'}
    except (subprocess.CalledProcessError,ValueError):
        return False

def verify(domain,port):
    local=domain=='localhost'
    url=f'http://127.0.0.1:{port}/healthz' if local else f'https://{domain}/healthz'
    for attempt in range(6):
        if healthy(url):
            print('Проверка пройдена:',url)
            return True
        if attempt<5: time.sleep(2)
    if not local:
        print('HTTPS через локальный прокси:', 'работает' if healthy(url,domain) else 'нет ответа DegreeOS')
    print('Не удалось подтвердить готовность:',url)
    return False

def replace(path,text):
    with tempfile.NamedTemporaryFile(dir=path.parent,mode='w',delete=False) as tmp:
        tmp.write(text)
    os.chmod(tmp.name,path.stat().st_mode & 0o777 if path.exists() else 0o644)
    os.replace(tmp.name,path)

def request_origin_certificate(domain, csr, token):
    connection=http.client.HTTPSConnection('api.cloudflare.com',timeout=30)
    try:
        payload={'hostnames':[domain], 'csr':csr, 'request_type':'origin-rsa', 'requested_validity':5475}
        connection.request('POST','/client/v4/certificates',body=json.dumps(payload),
                           headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
        response=connection.getresponse()
        body=response.read()
        if response.status not in (200,201):
            raise RuntimeError(f'Cloudflare Origin CA: HTTP {response.status}. Проверьте токен и разрешение SSL and Certificates: Edit для зоны.')
        try:
            result=json.loads(body)
            if result['success'] and isinstance(result['result']['certificate'],str):
                return result['result']['certificate']
        except (ValueError,KeyError,TypeError):
            pass
        raise RuntimeError('Cloudflare вернул ответ без сертификата.')
    finally:
        connection.close()

def issue_origin_certificate(domain,cert,key):
    if cert.exists():
        raise RuntimeError(f'Для существующего {cert} отсутствует закрытый ключ. Восстановите соответствующий ключ в {key}.')
    answer=input(f'Выпустить и установить Cloudflare Origin CA для {domain}? [Да/нет] ').strip().lower()
    if answer not in ('','да','д','yes','y'):
        raise RuntimeError('Выпуск сертификата отменён.')
    token=os.getenv('CLOUDFLARE_API_TOKEN') or getpass.getpass('Cloudflare API token (зона → SSL and Certificates → Edit): ').strip()
    if not token:
        raise RuntimeError('Для выпуска нужен Cloudflare API token.')
    group=grp.getgrnam('caddy').gr_gid
    cert.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cert.parent) as tmp:
        staged_key=Path(tmp)/'origin.key'
        staged_cert=Path(tmp)/'origin.pem'
        if not key.exists():
            subprocess.run(['openssl','genpkey','-algorithm','RSA','-pkeyopt','rsa_keygen_bits:2048','-out',str(staged_key)],check=True,stderr=subprocess.PIPE)
            os.chown(staged_key,-1,group)
            staged_key.chmod(0o640)
            os.link(staged_key,key)
        csr=output('openssl','req','-new','-key',str(key),'-subj','/CN='+domain)
        staged_cert.write_text(request_origin_certificate(domain,csr,token))
        subprocess.run(['openssl','verify','-partial_chain','-trusted',str(staged_cert),'-verify_hostname',domain,str(staged_cert)],check=True)
        if output('openssl','x509','-in',str(staged_cert),'-pubkey','-noout')!=output('openssl','pkey','-in',str(key),'-pubout'):
            raise RuntimeError('Сертификат не соответствует закрытому ключу.')
        staged_cert.chmod(0o644)
        os.link(staged_cert,cert)
    print('Сертификат установлен:',cert)

def caddy_site_tls(active, domain):
    cert=Path('/etc/caddy/certs')/(domain+'.pem')
    key=cert.with_suffix('.key')
    if (cert.parent/(domain+'.letsencrypt')).exists(): return None
    if cert.exists() and key.exists():
        return f'    tls {cert} {key}\n'
    servers=active.get('apps',{}).get('http',{}).get('servers',{})
    for server in servers.values():
        https=server.get('automatic_https',{})
        if any(addr.endswith(':443') for addr in server.get('listen',[])) and (
            https.get('disable') or https.get('disable_certificates') or
            domain in https.get('skip',[]) or domain in https.get('skip_certificates',[])
        ):
            choice=input("Сертификат: 1 — Let's Encrypt без токена, 2 — Cloudflare Origin CA, 0 — отмена [1]: ").strip()
            if choice in ('','1'): return None
            if choice!='2': raise RuntimeError('Выпуск сертификата отменён.')
            issue_origin_certificate(domain,cert,key)
            return f'    tls {cert} {key}\n'
    if cert.exists() or key.exists():
        raise RuntimeError(f'Требуются оба файла TLS: {cert} и {key}')
    return ''

def apply_proxy(kind,domain,port):
    """Работает с пакетными конфигурациями Ubuntu, восстанавливает их при ошибке."""
    if os.geteuid()!=0: raise RuntimeError('Для изменения конфигурации прокси запустите мастер через sudo.')
    marker=f'# Managed by DegreeOS: {domain}'
    if kind=='caddy':
        path=Path('/etc/caddy/Caddyfile')
        before=path.read_text()
        start,end=marker+' BEGIN',marker+' END'
        active=json.loads(output('caddy','adapt','--config',str(path),'--adapter','caddyfile'))
        pattern=re.compile('^'+re.escape(start)+'.*?^'+re.escape(end)+'\n?',re.M|re.S)
        rest=pattern.sub('',before)
        if start not in before and f'"{domain}"' in json.dumps(active):
            raise RuntimeError('Домен уже присутствует в конфигурации Caddy. Проверьте его существующий маршрут.')
        tls=caddy_site_tls(active,domain)
        prefix=rest.rstrip()+'\n\n'+start+'\n'
        use_le=tls is None
        if use_le:
            if not shutil.which('certbot'):
                raise RuntimeError('Установите Certbot: apt-get install certbot. Затем повторите ./deploy.sh.')
            webroot=Path('/var/www/degreeos-acme')
            challenge=f'http://{domain} {{\n    handle /.well-known/acme-challenge/* {{\n        root * {webroot}\n        file_server\n    }}\n    handle {{\n        redir https://{domain}{{uri}} 308\n    }}\n}}\n'
            bootstrap=prefix+challenge+end+'\n'
            prefix+=challenge
            certdir=Path('/etc/caddy/certs')
            tls=f'    tls {certdir}/{domain}.pem {certdir}/{domain}.key\n'
        config=prefix+f'{domain} {{\n{tls}    reverse_proxy 127.0.0.1:{port}\n}}\n{end}\n'
        def reload_proxy():
            subprocess.run(['caddy','validate','--config',str(path),'--adapter','caddyfile'],check=True)
            subprocess.run(['systemctl','reload','caddy'],check=True)
    else:
        path=Path('/etc/nginx/conf.d')/f'degreeos-{domain}.conf'
        before=path.read_text() if path.exists() else None
        if before is not None and not before.startswith(marker+'\n'):
            raise RuntimeError('Конфигурация домена уже существует и управляется вне DegreeOS.')
        active=output('nginx','-T')
        if before is None and re.search(r'\bserver_name\s+[^;]*?(?<![\w.-])'+re.escape(domain)+r'(?=[\s;])',active):
            raise RuntimeError('Домен уже настроен в Nginx. Проверьте его текущий server-блок.')
        if 'include /etc/nginx/conf.d/*.conf;' not in ' '.join(active.split()):
            raise RuntimeError('Проверьте путь include для сайтов Nginx. Требуется /etc/nginx/conf.d/*.conf.')
        cert=Path('/etc/letsencrypt/live')/domain
        webroot=Path('/var/www/degreeos-acme')
        http=f'server {{\n    listen 80;\n    server_name {domain};\n    location /.well-known/acme-challenge/ {{ root {webroot}; }}\n    location / {{ return 301 https://$host$request_uri; }}\n}}\n'
        config=marker+'\n'+http+f'server {{\n    listen 443 ssl;\n    server_name {domain};\n    ssl_certificate {cert}/fullchain.pem;\n    ssl_certificate_key {cert}/privkey.pem;\n    client_max_body_size 16m;\n    location / {{ proxy_set_header Host $host; proxy_pass http://127.0.0.1:{port}; }}\n}}\n'
        def reload_proxy():
            subprocess.run(['nginx','-t'],check=True)
            subprocess.run(['systemctl','reload','nginx'],check=True)
    if path.is_symlink(): raise RuntimeError(f'Конфигурация {path} является символьной ссылкой. Проверьте её вручную.')
    if before is not None and before!=config:
        with tempfile.NamedTemporaryFile(dir=path.parent,prefix=path.name+'.backup-',delete=False,mode='w') as backup:
            backup.write(before)
            print('Резервная копия:',backup.name)
    try:
        if kind=='caddy' and use_le:
            webroot.mkdir(parents=True,exist_ok=True)
            certdir.mkdir(parents=True,exist_ok=True)
            replace(path,bootstrap)
            reload_proxy()
            lineage=Path('/etc/letsencrypt/live')/domain
            hookdir=Path('/etc/letsencrypt/renewal-hooks/deploy')
            hookdir.mkdir(parents=True,exist_ok=True)
            hook=hookdir/('degreeos-'+domain)
            script=f"""#!/bin/sh
set -eu
[ "$RENEWED_LINEAGE" = "{lineage}" ] || exit 0
install -m 0644 "$RENEWED_LINEAGE/fullchain.pem" "{certdir}/{domain}.pem.new"
install -m 0640 -g caddy "$RENEWED_LINEAGE/privkey.pem" "{certdir}/{domain}.key.new"
mv "{certdir}/{domain}.pem.new" "{certdir}/{domain}.pem"
mv "{certdir}/{domain}.key.new" "{certdir}/{domain}.key"
systemctl reload caddy
"""
            subprocess.run(['certbot','certonly','--server','https://acme-v02.api.letsencrypt.org/directory',
                            '--webroot','-w',str(webroot),'--cert-name',domain,'-d',domain,'--keep-until-expiring'],check=True)
            replace(hook,script)
            hook.chmod(0o700)
            subprocess.run([str(hook)],env={**os.environ,'RENEWED_LINEAGE':str(lineage)},check=True)
            (certdir/(domain+'.letsencrypt')).touch()
        if kind=='nginx' and not (cert/'fullchain.pem').exists():
            if not shutil.which('certbot'): raise RuntimeError('Для выпуска сертификата установите certbot и повторите настройку.')
            webroot.mkdir(parents=True,exist_ok=True)
            replace(path,marker+'\n'+http)
            reload_proxy()
            subprocess.run(['certbot','certonly','--webroot','-w',str(webroot),'--cert-name',domain,'-d',domain,
                            '--deploy-hook','systemctl reload nginx'],check=True)
        replace(path,config)
        reload_proxy()
    except (Exception,KeyboardInterrupt):
        if before is None:
            if path.exists(): path.unlink()
        else: replace(path,before)
        reload_proxy()
        raise
