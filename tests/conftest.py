"""Isolamento de todos os testes em relação aos dados reais.

No motor público, o overlay de dados define variáveis que apontam para o repositório privado (ESTADO_GIT, DADOS_DIR,
TRONQUEIRA_REPO_DADOS) e o workflow pode trazer um token com escrita (GH_TOKEN). Um teste que herde qualquer uma delas
pode gravar no repositório verdadeiro: foi o que aconteceu em 07/12/2026, quando tests/test_estado_sh.py gravou 4
commits de teste na branch `estado` real. Aqui elas saem do ambiente de todo teste; quem precisar de uma define a sua.
"""
import pytest

DO_AMBIENTE_REAL = ('ESTADO_GIT', 'ESTADO_BRANCH', 'DADOS_DIR', 'TRONQUEIRA_REPO_DADOS', 'GH_TOKEN', 'GITHUB_TOKEN')


@pytest.fixture(autouse=True)
def _sem_dados_reais(monkeypatch):
    for nome in DO_AMBIENTE_REAL:
        monkeypatch.delenv(nome, raising=False)
