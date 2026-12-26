"""Edição de um longo pronto: só tira blocos, não perde fonte e registra uma versão só."""
import json
import sqlite3
import sys

import pytest

from tronqueira.montagem import RAIZ

sys.path.insert(0, str(RAIZ / 'scripts'))
import editar_longo as E  # noqa: E402

ROT = {'pauta_id': 'P', 'blocos': [{'ordem': n, 'ato': 1 + n // 4, 'narracao': f'texto {n}'} for n in range(1, 8)]}


def test_faixa_de_blocos():
    assert E.faixa('27-29, 31') == {27, 28, 29, 31} and E.faixa('5') == {5}


def test_tira_so_o_pedido_e_mantem_os_numeros():
    r = E.sem_blocos(ROT, {4, 5})
    assert [b['ordem'] for b in r['blocos']] == [1, 2, 3, 6, 7] and len(ROT['blocos']) == 7
    assert E.sem_blocos(r, {4, 5})['blocos'] == r['blocos']                    # de novo: nada muda
    for ruim in ({1}, {7}, {5, 40}):
        with pytest.raises(SystemExit):
            E.sem_blocos(ROT, ruim)


def test_registra_uma_versao_e_nao_repete():
    con = sqlite3.connect(':memory:')
    con.row_factory = sqlite3.Row
    con.execute('CREATE TABLE script_versions (script_id, episode_id, version INT, model, prompt_hash, body_json, gate_result, review_result, created_at)')
    con.execute("INSERT INTO script_versions VALUES ('EP-1-R1','EP-1',1,'m','h',?,'{}',NULL,'x')", (json.dumps(ROT),))
    novo = E.sem_blocos(ROT, {4})
    assert [E.registrar(con, 'EP-1', novo, {'ok': True}, {4}) for _ in range(2)] == ['EP-1-R2'] * 2
    linhas = con.execute('SELECT version, model, gate_result FROM script_versions ORDER BY version').fetchall()
    assert len(linhas) == 2 and linhas[1]['model'] == 'edição sem modelo' and json.loads(linhas[1]['gate_result'])['ok']
