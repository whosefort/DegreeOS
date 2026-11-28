"""Регистрация и вход по паролю для реальных аккаунтов.

Демо-кабинеты (anna, strategy, finance, employer) остаются в server.py и входят по
паролям из .env. Здесь хранятся только самостоятельно зарегистрированные
пользователи: пароль — scrypt-хеш, никакого открытого текста.
"""
import hashlib
import hmac
import os
import re
import secrets
import sqlite3

KINDS = ('student', 'lecturer', 'employer')
N, R, P = 2**14, 8, 1
EMAIL = re.compile(r'[^\s@]+@[^\s@]+\.[^\s@]+')

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts(
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    created TEXT DEFAULT CURRENT_TIMESTAMP
);
"""


def ensure_schema(db: sqlite3.Connection):
    db.executescript(SCHEMA)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=N, r=R, p=P, dklen=32)
    return f'scrypt${N}${R}${P}${salt.hex()}${digest.hex()}'


def verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, digest = stored.split('$')
        candidate = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt),
                                   n=int(n), r=int(r), p=int(p), dklen=32)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(candidate.hex(), digest)


def validate(name: str, email: str, kind: str, password: str, confirm: str):
    """Возвращает ключ ошибки перевода или None."""
    if not name.strip(): return 'Enter your name'
    if not EMAIL.fullmatch(email.strip()): return 'Check the email'
    if kind not in KINDS: return 'Choose a role'
    if len(password) < 8: return 'Password must be at least 8 characters'
    if password != confirm: return 'Passwords do not match'
    return None


def register(db: sqlite3.Connection, name: str, email: str, kind: str, password: str) -> str:
    ensure_schema(db)
    account_id = 'u_' + secrets.token_hex(8)
    db.execute('insert into accounts(id,name,email,kind,password_hash) values(?,?,?,?,?)',
               (account_id, name.strip(), email.strip().lower(), kind, hash_password(password)))
    return account_id


def find_by_email(db: sqlite3.Connection, email: str):
    ensure_schema(db)
    return db.execute('select * from accounts where email=?', (email.strip().lower(),)).fetchone()


def authenticate(db: sqlite3.Connection, email: str, password: str):
    row = find_by_email(db, email)
    if row and verify_password(password, row['password_hash']):
        return row
    return None
