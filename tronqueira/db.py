"""Conexão com o banco.

Em desenvolvimento usa SQLite (um arquivo). Em produção a mesma estrutura vai para o Supabase;
o código de acesso usa SQL simples com parâmetros '?' para funcionar nos dois (no Postgres,
o adaptador troca por '%s').
"""
import sqlite3
import datetime
from pathlib import Path

SCHEMA = Path(__file__).with_name('schema.sql')


def agora() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')


def conectar(caminho: str = 'tronqueira.db') -> sqlite3.Connection:
    con = sqlite3.connect(caminho)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA foreign_keys = ON')
    con.executescript(SCHEMA.read_text(encoding='utf-8'))
    return con
