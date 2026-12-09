#!/usr/bin/env python3
"""Small authenticated StorCore appliance API; storage mutations use the guarded helper."""
import hashlib
import hmac
import json
import os
import re
import secrets
import subprocess
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path('/usr/share/storcore/web')
STATE = Path('/var/lib/storcore-web')
USERS = STATE / 'users.json'
SESSIONS = {}
LOGIN_FAILURES = {}
LIMIT = 1024 * 1024

def read_users():
    try:
        return json.loads(USERS.read_text())
    except FileNotFoundError:
        return {}

def password_record(password):
    salt = secrets.token_bytes(16)
    return {'salt': salt.hex(), 'hash': hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 310000).hex()}

def verify_password(password, record):
    return hmac.compare_digest(hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(record['salt']), 310000).hex(), record['hash'])

def invoke_helper(data):
    proc = subprocess.run(['/usr/local/sbin/storcore-storage-ops'], input=json.dumps(data), text=True, capture_output=True, timeout=45, check=False)
    try:
        result = json.loads(proc.stdout)
    except Exception:
        raise ValueError('O helper de storage não retornou uma resposta válida.')
    if proc.returncode and not result.get('error'):
        raise ValueError('A operação foi recusada pelo helper de storage.')
    return result

def read_system_metrics():
    cpu = Path('/proc/stat').read_text().splitlines()[0].split()[1:]
    cpu_values = [int(value) for value in cpu[:8]]
    mem = {}
    for line in Path('/proc/meminfo').read_text().splitlines():
        key, _, value = line.partition(':')
        if key in ('MemTotal', 'MemAvailable', 'Cached', 'Buffers', 'SReclaimable', 'Shmem'):
            mem[key] = int(value.strip().split()[0]) * 1024
    disks = {}
    for line in Path('/proc/diskstats').read_text().splitlines():
        fields = line.split()
        name = fields[2]
        sys_block = Path('/sys/block') / name
        if (not sys_block.exists() or (sys_block / 'partition').exists()
                or name.startswith(('loop', 'ram', 'dm-', 'md')) or len(fields) < 14):
            continue
        disks[name] = {'read_bytes': int(fields[5]) * 512, 'write_bytes': int(fields[9]) * 512,
                       'io_ms': int(fields[12])}
    network = {}
    for line in Path('/proc/net/dev').read_text().splitlines()[2:]:
        iface, separator, counters = line.partition(':')
        iface = iface.strip()
        values = counters.split()
        device = Path('/sys/class/net') / iface / 'device'
        if not separator or iface == 'lo' or not device.exists() or len(values) < 16:
            continue
        network[iface] = {'rx_bytes': int(values[0]), 'tx_bytes': int(values[8])}
    page_cache = max(0, mem.get('Cached', 0) - mem.get('Shmem', 0)) + mem.get('Buffers', 0) + mem.get('SReclaimable', 0)
    return {'time': time.time(), 'cpu': {'total': sum(cpu_values), 'idle': cpu_values[3] + cpu_values[4]},
            'memory': {'total_bytes': mem.get('MemTotal', 0), 'available_bytes': mem.get('MemAvailable', 0), 'page_cache_bytes': page_cache},
            'disks': disks, 'network': network}

def read_cooling_sensors():
    try:
        proc = subprocess.run(['/usr/bin/ipmitool', '-I', 'open', 'sensor', 'list'], capture_output=True,
                              text=True, timeout=8, check=False, env={'PATH':'/usr/sbin:/usr/bin:/sbin:/bin','LC_ALL':'C'})
    except (OSError, subprocess.TimeoutExpired):
        return {'available': False, 'message': 'Leitura IPMI indisponível.'}
    if proc.returncode:
        return {'available': False, 'message': 'O BMC não retornou sensores.'}
    fans, temperatures = [], []
    for line in proc.stdout.splitlines():
        fields = [part.strip() for part in line.split('|')]
        if len(fields) < 4:
            continue
        name, reading, unit, state = fields[:4]
        if not re.fullmatch(r'-?\d+(?:\.\d+)?', reading):
            continue
        value = float(reading)
        if unit.lower() == 'rpm' and 'fan' in name.lower():
            fans.append({'name': name, 'rpm': round(value), 'state': state})
        elif 'temp' in name.lower() and unit.lower() in ('degrees c', 'degree c', 'c'):
            temperatures.append({'name': name, 'celsius': round(value, 1), 'state': state})
    fans.sort(key=lambda row: row['name'])
    temperatures.sort(key=lambda row: row['name'])
    return {'available': bool(fans or temperatures), 'fans': fans, 'temperatures': temperatures,
            'message': 'Leitura somente; o StorCore não envia comandos de velocidade ao iDRAC/BMC.'}

class Handler(BaseHTTPRequestHandler):
    server_version = 'StorCoreWeb/1.0'
    def log_message(self, fmt, *args):
        # Never log submitted form bodies, tokens or passwords.
        super().log_message(fmt, *args)

    def send_json(self, status, data, cookie=None):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Length', str(len(body)))
        if cookie:
            self.send_header('Set-Cookie', cookie)
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        size = int(self.headers.get('Content-Length', '0'))
        if size < 1 or size > LIMIT:
            raise ValueError('Tamanho da solicitação inválido.')
        data = json.loads(self.rfile.read(size))
        if not isinstance(data, dict):
            raise ValueError('Formato de solicitação inválido.')
        return data

    def session(self, csrf=False):
        token = self.cookies().get('storcore_session', '')
        item = SESSIONS.get(token)
        if not item or item['expires'] < time.time():
            SESSIONS.pop(token, None)
            return None
        if csrf and not hmac.compare_digest(self.headers.get('X-CSRF-Token', ''), item['csrf']):
            return None
        item['expires'] = time.time() + 8 * 3600
        return item

    def cookies(self):
        result = {}
        for part in self.headers.get('Cookie', '').split(';'):
            if '=' in part:
                key, value = part.strip().split('=', 1)
                result[key] = value
        return result

    def do_GET(self):
        path = urlparse(self.path).path
        if path.startswith('/api/'):
            if path == '/api/setup-state':
                self.send_json(200, {'configured': bool(read_users())})
                return
            session = self.session()
            if path == '/api/session':
                self.send_json(200, {'authenticated': bool(session), 'user': session['user'] if session else None, 'csrf': session['csrf'] if session else None, 'configured': bool(read_users())})
                return
            if not session:
                self.send_json(401, {'error': 'Sessão encerrada. Entre novamente.'})
                return
            if path == '/api/metrics':
                try:
                    self.send_json(200, read_system_metrics())
                except Exception:
                    self.send_json(503, {'error': 'Métricas temporariamente indisponíveis.'})
                return
            if path == '/api/status':
                try:
                    state = invoke_helper({'action': 'status'})
                    info = subprocess.run(['/bin/bash', '-c', 'hostname; . /etc/os-release; printf "\\n%s\\n" "$PRETTY_NAME"; uname -r; uptime -p'], capture_output=True, text=True, timeout=10, check=True).stdout.splitlines()
                    disks = subprocess.run(['/usr/bin/lsblk', '-J', '-b', '-o', 'NAME,PATH,TYPE,SIZE,MODEL,SERIAL,WWN,FSTYPE,MOUNTPOINTS'], capture_output=True, text=True, timeout=10, check=True).stdout
                    net = subprocess.run(['/usr/sbin/ip', '-br', 'addr'], capture_output=True, text=True, timeout=10, check=True).stdout
                    services = {}
                    for service in ('storcore-web.service', 'r510-daily-backup.timer', 'rtslib-fb-targetctl.service'):
                        if service == 'rtslib-fb-targetctl.service':
                            tree = subprocess.run(['/usr/bin/targetcli', 'ls'], capture_output=True, text=True, timeout=5)
                            listeners = subprocess.run(['/usr/bin/ss', '-H', '-ltn'], capture_output=True, text=True, timeout=5)
                            iscsi_tree = tree.stdout.split('iscsi', 1)
                            target_loaded = tree.returncode == 0 and len(iscsi_tree) == 2 and bool(re.search(r'\bTargets:\s*[1-9]\d*\b', iscsi_tree[1].splitlines()[0]))
                            port_listening = listeners.returncode == 0 and ':3260' in listeners.stdout
                            if target_loaded and port_listening:
                                services[service] = 'active'
                            elif port_listening:
                                services[service] = 'partial'
                            else:
                                services[service] = 'inactive'
                        else:
                            p = subprocess.run(['/usr/bin/systemctl', 'is-active', service], capture_output=True, text=True, timeout=5)
                            services[service] = p.stdout.strip() or 'inactive'
                    tuning = {}
                    for key in ('vm.swappiness','vm.dirty_ratio','vm.dirty_background_ratio','net.core.rmem_max','net.core.wmem_max','net.ipv4.tcp_rmem','net.ipv4.tcp_wmem','net.ipv4.tcp_congestion_control'):
                        p = subprocess.run(['/usr/sbin/sysctl','-n',key],capture_output=True,text=True,timeout=5)
                        tuning[key] = p.stdout.strip() if p.returncode == 0 else 'indisponível'
                    self.send_json(200, {'host': info[0] if info else 'StorCore', 'os': info[1] if len(info)>1 else 'Ubuntu Server', 'kernel': info[2] if len(info)>2 else '', 'uptime': info[3] if len(info)>3 else '', 'disks': json.loads(disks).get('blockdevices', []), 'network': net, 'services': services, 'storage': state, 'tuning': tuning, 'cooling': read_cooling_sensors()})
                except Exception as exc:
                    self.send_json(503, {'error': str(exc)})
                return
            self.send_json(404, {'error': 'Endpoint não encontrado.'})
            return
        if path == '/':
            self.path = '/index.html'
        rel = urlparse(self.path).path.lstrip('/')
        if not rel or '..' in Path(rel).parts:
            self.send_error(404)
            return
        target = (ROOT / rel).resolve()
        if ROOT.resolve() not in target.parents or not target.is_file():
            self.send_error(404)
            return
        data = target.read_bytes()
        types = {'.html':'text/html; charset=utf-8','.js':'text/javascript; charset=utf-8','.css':'text/css; charset=utf-8','.svg':'image/svg+xml'}
        self.send_response(200)
        self.send_header('Content-Type', types.get(target.suffix, 'application/octet-stream'))
        self.send_header('Cache-Control', 'no-cache')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy', "default-src 'self'; connect-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'")
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            data = self.body()
            users = read_users()
            if path == '/api/setup':
                if users:
                    self.send_json(409, {'error':'A configuração inicial já foi concluída.'}); return
                user = str(data.get('username','')).strip()
                password = str(data.get('password',''))
                if not __import__('re').fullmatch(r'[A-Za-z][A-Za-z0-9_.-]{2,31}', user) or len(password) < 14:
                    self.send_json(400, {'error':'Use um usuário de 3–32 caracteres e senha com pelo menos 14 caracteres.'}); return
                fd = os.open(USERS, os.O_WRONLY|os.O_CREAT|os.O_EXCL, 0o600)
                with os.fdopen(fd, 'w') as f:
                    json.dump({user: password_record(password)}, f)
                    f.flush(); os.fsync(f.fileno())
                self.send_json(201, {'ok':True}); return
            if path == '/api/login':
                user = str(data.get('username','')).strip()
                now = time.time()
                recent = [t for t in LOGIN_FAILURES.get(user, []) if now - t < 300]
                LOGIN_FAILURES[user] = recent
                if len(recent) >= 5:
                    self.send_json(429, {'error':'Muitas tentativas. Aguarde cinco minutos.'}); return
                record = users.get(user)
                if not record or not verify_password(str(data.get('password','')), record):
                    LOGIN_FAILURES[user].append(now)
                    time.sleep(0.7)
                    self.send_json(401, {'error':'Usuário ou senha inválidos.'}); return
                LOGIN_FAILURES.pop(user, None)
                token = secrets.token_urlsafe(32); csrf = secrets.token_urlsafe(24)
                SESSIONS[token] = {'user': user, 'csrf': csrf, 'expires': time.time()+8*3600}
                self.send_json(200, {'ok':True}, f'storcore_session={token}; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=28800'); return
            if path == '/api/logout':
                token = self.cookies().get('storcore_session','')
                if not self.session(csrf=True):
                    self.send_json(403, {'error':'Sessão ou token de proteção inválido.'}); return
                SESSIONS.pop(token,None)
                self.send_json(200, {'ok':True}, 'storcore_session=; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=0'); return
            session = self.session(csrf=True)
            if not session:
                self.send_json(403, {'error':'Sessão encerrada ou token de proteção inválido.'}); return
            if path == '/api/storage':
                allowed = {'prepare_vg','prepare_format_disk','prepare_lun','prepare_extend_lun','prepare_portal','prepare_network','prepare_tuning','prepare_raid_action','prepare_raid_create','execute','setup_master','confirm_network'}
                if data.get('action') not in allowed:
                    self.send_json(400, {'error':'Ação de storage indisponível.'}); return
                result = invoke_helper(data)
                self.send_json(200 if not result.get('error') else 400, result); return
            self.send_json(404, {'error':'Endpoint não encontrado.'})
        except ValueError as exc:
            self.send_json(400, {'error':str(exc)})
        except Exception:
            self.send_json(500, {'error':'Falha interna. Consulte o journal; dados de autenticação não são registrados.'})

if __name__ == '__main__':
    STATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.umask(0o077)
    ThreadingHTTPServer(('127.0.0.1', 9180), Handler).serve_forever()
