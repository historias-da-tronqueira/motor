"""Rotina com agenda roda só no motor público (decisão de 13/12/2026).

O Actions do repositório dos dados não inicia jobs desde 05/12 (cobrança). Cada disparo automático lá falhava em
2 segundos e mandava e-mail; e, quando a cota voltar em 01/01, as mesmas rotinas rodariam em dobro com o motor
(dois longos produzidos, dois envios ao YouTube). Por isso:
- todo job de workflow com agenda só aceita disparo automático no motor (disparo manual vale nos dois);
- todo workflow com agenda está na lista de agendados do motor, para a agenda não sumir na montagem;
- o alerta não trata rotina pulada como falha nem como sucesso.
Negação por padrão: workflow novo com agenda e sem a guarda reprova aqui.
"""
import importlib.util
import re
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
WORKFLOWS = RAIZ / '.github' / 'workflows'
GUARDA = "(github.repository == 'historias-da-tronqueira/motor' || github.event_name == 'workflow_dispatch')"


def _com_agenda():
    """Workflows com bloco schedule (sem PyYAML, que não está em requirements.txt)."""
    for arq in sorted(WORKFLOWS.glob('*.yml')):
        texto = arq.read_text(encoding='utf-8')
        if re.search(r'^  schedule:\s*$', texto, re.M):
            yield arq, texto


def _jobs(texto):
    """{nome: cabeçalho do job até steps:} de cada job de primeiro nível."""
    corpo = texto.split('\njobs:\n', 1)[1]
    partes = re.split(r'^  ([A-Za-z0-9_-]+):\s*$', corpo, flags=re.M)
    return {partes[i]: partes[i + 1].split('steps:', 1)[0] for i in range(1, len(partes), 2)}


def _if(cabecalho):
    m = re.search(r'^    if:\s*(.+)$', cabecalho, re.M)
    return m.group(1) if m else ''


def test_todo_job_com_agenda_so_dispara_sozinho_no_motor():
    sem_guarda = []
    for arq, texto in _com_agenda():
        for nome, cabecalho in _jobs(texto).items():
            if GUARDA not in _if(cabecalho):
                sem_guarda.append(f'{arq.name}:{nome}')
    assert list(_com_agenda()), 'nenhum workflow com agenda encontrado: o teste não está olhando nada'
    assert not sem_guarda, f'job com agenda sem a guarda do motor: {sem_guarda}'


def test_todo_workflow_com_agenda_mantem_a_agenda_no_motor():
    script = RAIZ / 'scripts' / 'montar_repo_publico.py'
    if not script.exists():
        pytest.skip('o montador do motor só existe no repositório dos dados')
    spec = importlib.util.spec_from_file_location('montar', script)
    montar = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(montar)
    fora = [f'.github/workflows/{arq.name}' for arq, _ in _com_agenda()
            if f'.github/workflows/{arq.name}' not in montar.AGENDADOS_NO_PUBLICO]
    assert not fora, f'workflow com agenda que perderia a agenda no motor: {fora}'


def test_alerta_ignora_rotina_pulada():
    condicao = _if(_jobs((WORKFLOWS / 'alerta.yml').read_text(encoding='utf-8'))['alerta'])
    assert "github.event.workflow_run.conclusion != 'skipped'" in condicao
    assert "github.event.workflow_run.event != 'pull_request'" in condicao
