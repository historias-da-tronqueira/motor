"""estado.sh: grava por cima só do que leu (comparar e trocar, auditoria S17-08) e não cria banco vazio por falha (S17-07)."""
import os
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'estado.sh'
pytestmark = pytest.mark.skipif(shutil.which('git') is None, reason='git ausente')


# Variáveis que apontam o estado.sh para o repositório de dados REAL (o motor público as define no overlay).
# Os testes rodam só contra os repositórios temporários; herdar uma delas gravou 4 commits de teste na branch
# `estado` verdadeira em 07/12/2026 (diagnóstico 47830728437).
_DO_AMBIENTE_REAL = ('ESTADO_GIT', 'ESTADO_BRANCH', 'DADOS_DIR', 'GITHUB_WORKFLOW', 'GITHUB_RUN_ID')


def _sh(cwd, *args, check=True):
    env = {k: v for k, v in os.environ.items() if k not in _DO_AMBIENTE_REAL}
    return subprocess.run(['bash', str(SCRIPT), *args], cwd=cwd, capture_output=True, text=True, check=check, env=env)


def _git(cwd, *args):
    subprocess.run(['git', *args], cwd=cwd, check=True, capture_output=True,
                   env={'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't',
                        'GIT_COMMITTER_EMAIL': 't@t', 'HOME': str(cwd), 'PATH': '/usr/bin:/bin'})


def _banco(caminho, valor):
    con = sqlite3.connect(caminho)
    con.execute('CREATE TABLE IF NOT EXISTS t (v)')
    con.execute('INSERT INTO t VALUES (?)', (valor,))
    con.commit()
    con.close()


@pytest.fixture
def repos(tmp_path):
    origem = tmp_path / 'origem.git'
    _git(tmp_path, 'init', '-q', '--bare', str(origem))
    a, b = tmp_path / 'a', tmp_path / 'b'
    for d in (a, b):
        _git(tmp_path, 'clone', '-q', str(origem), str(d))
    return a, b


def test_primeira_execucao_cria_e_grava(repos):
    a, _ = repos
    assert 'ainda não existe' in _sh(a, 'baixar', 'e.db').stdout
    _banco(a / 'e.db', 1)
    assert 'gravado' in _sh(a, 'gravar', 'e.db').stdout


def _linhas(cwd, sql):
    con = sqlite3.connect(cwd)
    try:
        return con.execute(sql).fetchall()
    finally:
        con.close()


def test_dois_escritores_ao_mesmo_tempo_nao_perdem_nada(repos):
    """A produção leva 1 hora e os Reels gravam no meio (25/12/2026): as duas gravações ficam."""
    a, b = repos
    a, b = repos
    _sh(a, 'baixar', 'e.db'); _banco(a / 'e.db', 1); _sh(a, 'gravar', 'e.db')
    _sh(a, 'baixar', 'e.db'); _sh(b, 'baixar', 'e.db')
    _banco(b / 'e.db', 2); _sh(b, 'gravar', 'e.db')          # o outro escritor grava primeiro
    _banco(a / 'e.db', 3)
    r = _sh(a, 'gravar', 'e.db')
    assert 'juntado' in r.stdout and 'gravado' in r.stdout
    _sh(b, 'baixar', 'e.db')
    assert sorted(_linhas(b / 'e.db', 'SELECT v FROM t')) == [(1,), (2,), (3,)]


def _sql(caminho, *comandos):
    con = sqlite3.connect(caminho)
    for c in comandos:
        con.execute(c)
    con.commit()
    con.close()


def test_mesma_linha_mudada_pelos_dois_continua_parando(repos):
    a, b = repos
    _sh(a, 'baixar', 'e.db')
    _sql(a / 'e.db', 'CREATE TABLE ep (id TEXT PRIMARY KEY, s)', "INSERT INTO ep VALUES ('E1','A')"); _sh(a, 'gravar', 'e.db')
    _sh(a, 'baixar', 'e.db'); _sh(b, 'baixar', 'e.db')
    _sql(b / 'e.db', "UPDATE ep SET s='B'"); _sh(b, 'gravar', 'e.db')
    _sql(a / 'e.db', "UPDATE ep SET s='C'")
    r = _sh(a, 'gravar', 'e.db', check=False)
    assert r.returncode == 1 and 'mudou desde a leitura' in r.stderr
    assert _linhas(a / 'e.db', 'SELECT s FROM ep') == [('C',)]          # o banco local fica intacto


def test_juncao_por_chave_por_sequencia_e_apagados(tmp_path):
    import sys
    sys.path.insert(0, str(SCRIPT.parent))
    from fundir_estado import fundir
    lido, meu, dele = (str(tmp_path / x) for x in ('l.db', 'm.db', 'd.db'))
    _sql(lido, 'CREATE TABLE ep (id TEXT PRIMARY KEY, s)', "INSERT INTO ep VALUES ('E1','A'),('E2','A'),('E3','A')",
         'CREATE TABLE ev (id INTEGER PRIMARY KEY AUTOINCREMENT, m)', "INSERT INTO ev (m) VALUES ('um')")
    shutil.copy(lido, meu); shutil.copy(lido, dele)
    _sql(meu, "UPDATE ep SET s='B' WHERE id='E1'", "DELETE FROM ep WHERE id='E3'", "INSERT INTO ev (m) VALUES ('meu')",
         'CREATE TABLE nova (k TEXT PRIMARY KEY)', "INSERT INTO nova VALUES ('n')")
    _sql(dele, "UPDATE ep SET s='X' WHERE id='E2'", "INSERT INTO ev (m) VALUES ('dele')")
    fundir(lido, meu, dele)
    assert _linhas(dele, 'SELECT * FROM ep ORDER BY id') == [('E1', 'B'), ('E2', 'X')]
    assert _linhas(dele, 'SELECT id, m FROM ev ORDER BY id') == [(1, 'um'), (2, 'dele'), (3, 'meu')]
    assert _linhas(dele, 'SELECT * FROM nova') == [('n',)]


def test_releitura_permite_gravar(repos):
    a, b = repos
    _sh(a, 'baixar', 'e.db'); _banco(a / 'e.db', 1); _sh(a, 'gravar', 'e.db')
    _sh(b, 'baixar', 'e.db'); _banco(b / 'e.db', 2)
    assert 'gravado' in _sh(b, 'gravar', 'e.db').stdout


def test_remoto_inacessivel_nao_vira_banco_novo(tmp_path):
    d = tmp_path / 'c'
    _git(tmp_path, 'init', '-q', str(d))
    _git(d, 'remote', 'add', 'origin', str(tmp_path / 'nao-existe.git'))
    r = _sh(d, 'baixar', 'e.db', check=False)
    assert r.returncode == 1 and not (d / 'e.db').exists()
