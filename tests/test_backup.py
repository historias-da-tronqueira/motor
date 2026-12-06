"""Backup do banco de estado: cópia consistente, manifesto e restauração verificada."""
import gzip
import json
import sqlite3
from datetime import datetime, timezone

import pytest

from tronqueira import backup as B


def banco(tmp_path):
    p = tmp_path / 'tronqueira.db'
    con = sqlite3.connect(p)
    for t in B.CRITICAS:
        con.execute(f'CREATE TABLE {t} (id INTEGER PRIMARY KEY, v TEXT)')
        con.executemany(f'INSERT INTO {t}(v) VALUES (?)', [('x',), ('y',)])
    con.commit()
    con.close()
    return p


def test_backup_e_restauracao_conferem(tmp_path):
    p = banco(tmp_path)
    m = B.fotografar(p, tmp_path / 'bk', 'abc123', datetime(2026, 12, 6, 6, 17, tzinfo=timezone.utc))
    assert m['arquivo'] == 'estado-20261206T0617Z.db.gz' and m['origem'] == 'abc123'
    assert m['contagens']['cost_events'] == 2
    salvo = json.loads((tmp_path / 'bk' / 'estado-20261206T0617Z.json').read_text())
    r = B.testar_restauracao(tmp_path / 'bk' / m['arquivo'], salvo)
    assert r['ok'] and r['erros'] == []


def test_arquivo_corrompido_e_detectado(tmp_path):
    p = banco(tmp_path)
    m = B.fotografar(p, tmp_path / 'bk')
    arq = tmp_path / 'bk' / m['arquivo']
    dados = bytearray(arq.read_bytes())
    dados[len(dados) // 2] ^= 0xFF
    arq.write_bytes(bytes(dados))
    r = B.testar_restauracao(arq, m)
    assert not r['ok'] and 'SHA-256' in r['erros'][0]


def test_manifesto_que_nao_bate_reprova(tmp_path):
    p = banco(tmp_path)
    m = B.fotografar(p, tmp_path / 'bk')
    m2 = {**m, 'contagens': {**m['contagens'], 'operations': 99}}
    r = B.testar_restauracao(tmp_path / 'bk' / m['arquivo'], m2)
    assert not r['ok'] and any('operations' in e for e in r['erros'])


def test_sem_tabela_critica_nao_faz_backup(tmp_path):
    p = tmp_path / 'vazio.db'
    sqlite3.connect(p).execute('CREATE TABLE x (a)').connection.commit()
    with pytest.raises(RuntimeError, match='críticas ausentes'):
        B.fotografar(p, tmp_path / 'bk')


def test_banco_atual_menor_que_o_backup_gera_aviso(tmp_path):
    p = banco(tmp_path)
    m = B.fotografar(p, tmp_path / 'bk')
    con = sqlite3.connect(p)
    con.execute('DELETE FROM cost_events')
    con.commit()
    con.close()
    av = B.comparar_com_atual(m, p)
    assert av == ['cost_events: o banco atual tem MENOS linhas (0) que o backup (2) — conferir perda']


def test_restaura_banco_real_comprimido(tmp_path):
    p = banco(tmp_path)
    m = B.fotografar(p, tmp_path / 'bk')
    with gzip.open(tmp_path / 'bk' / m['arquivo']) as g:
        assert g.read(16) == b'SQLite format 3\x00'
