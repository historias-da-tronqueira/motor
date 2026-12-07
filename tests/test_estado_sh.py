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


def test_nao_grava_por_cima_de_outro_escritor(repos):
    a, b = repos
    _sh(a, 'baixar', 'e.db'); _banco(a / 'e.db', 1); _sh(a, 'gravar', 'e.db')
    _sh(a, 'baixar', 'e.db'); _sh(b, 'baixar', 'e.db')
    _banco(b / 'e.db', 2); _sh(b, 'gravar', 'e.db')          # o outro escritor grava primeiro
    _banco(a / 'e.db', 3)
    r = _sh(a, 'gravar', 'e.db', check=False)
    assert r.returncode == 1 and 'mudou desde a leitura' in r.stderr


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
