import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import deploy_proxy
import setup_env

class DeployTests(unittest.TestCase):
    def test_owners(self):
        for listeners, mapped, expected in [
            ('', [], ''), ('users:(("nginx",pid=1,fd=4))', [], 'nginx'),
            ('users:(("caddy",pid=1,fd=4))', [], 'caddy'),
            ('users:(("docker-proxy",pid=2,fd=4))',['proxy 0.0.0.0:443->443/tcp'],'docker'),
            ('LISTEN *:80', [], 'unknown')]:
            self.assertEqual(deploy_proxy.owner(listeners,mapped),expected)

    def test_partial_install_is_not_complete(self):
        with patch('deploy_proxy.output',side_effect=['abc','running','xyz','created']):
            self.assertFalse(deploy_proxy.deployed({'DOMAIN':'degreeos.gateservices.org'}))

    def test_restart_preserves_env(self):
        with tempfile.TemporaryDirectory() as directory:
            old=os.getcwd()
            try:
                os.chdir(directory)
                Path('.env').write_text('DOMAIN=degreeos.gateservices.org\n')
                with patch('sys.argv',['deploy.sh']), patch('deploy_proxy.inventory',return_value=('',[])), patch('deploy_proxy.deployed',return_value=True), patch('setup_env.confirm',return_value=True), patch('setup_env.subprocess.run') as run, patch('deploy_proxy.verify',return_value=True):
                    setup_env.main()
                run.assert_called_once_with(['docker','compose','restart'],check=True)
                self.assertEqual(Path('.env').read_text(),'DOMAIN=degreeos.gateservices.org\n')
            finally:
                os.chdir(old)

    def test_caddy_manual_certificate(self):
        domain='degreeos.gateservices.org'
        active={'apps':{'http':{'servers':{'srv0':{'listen':[':443'],'automatic_https':{'disable':True}}}}}}
        with tempfile.TemporaryDirectory() as directory, patch('deploy_proxy.Path',return_value=Path(directory)):
            with self.assertRaisesRegex(RuntimeError,'сертификат'):
                deploy_proxy.caddy_site_tls(active,domain)
            cert=Path(directory)/(domain+'.pem')
            key=cert.with_suffix('.key')
            cert.touch()
            key.touch()
            self.assertEqual(deploy_proxy.caddy_site_tls(active,domain),f'    tls {cert} {key}\n')

    def test_caddy_rollback(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'Caddyfile'
            original='other.example.org {\n respond OK\n}\n'
            path.write_text(original)
            with patch('deploy_proxy.Path',return_value=path), patch('deploy_proxy.os.geteuid',return_value=0), patch('deploy_proxy.output',return_value='{}'), patch('deploy_proxy.subprocess.run',side_effect=[RuntimeError('invalid'),None,None]):
                with self.assertRaises(RuntimeError):
                    deploy_proxy.apply_proxy('caddy','degreeos.gateservices.org','8000')
            self.assertEqual(path.read_text(),original)

if __name__=='__main__': unittest.main()
