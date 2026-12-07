"""Nenhum workflow envia artefato quando roda no motor público.

Artefato de repositório público é baixável por qualquer conta do GitHub. O motor público roda os mesmos workflows do
repositório dos dados; por isso todo upload-artifact precisa da guarda que só vale no repositório dos dados
(TRONQUEIRA_REPO_DADOS igual ao próprio repositório). Negação por padrão: workflow novo sem a guarda reprova aqui.
"""
import re
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[1] / '.github' / 'workflows'
GUARDA = 'env.TRONQUEIRA_REPO_DADOS == github.repository'


def _passos_de_upload(texto):
    """Cada passo (bloco iniciado por '      - ') que usa actions/upload-artifact."""
    passos = re.split(r'\n(?=      - )', texto)
    return [p for p in passos if 'actions/upload-artifact' in p]


def test_todo_upload_de_artefato_so_no_repositorio_dos_dados():
    sem_guarda = []
    for arq in sorted(WORKFLOWS.glob('*.yml')):
        texto = arq.read_text(encoding='utf-8')
        for passo in _passos_de_upload(texto):
            condicao = re.search(r'^\s+if:\s*(.+)$', passo, re.M)
            if not condicao or GUARDA not in condicao.group(1):
                sem_guarda.append(arq.name)
    assert not sem_guarda, f'upload de artefato sem a guarda do repositório dos dados: {sem_guarda}'


def test_workflows_com_guarda_definem_a_variavel():
    faltando = [arq.name for arq in sorted(WORKFLOWS.glob('*.yml'))
                if _passos_de_upload(arq.read_text(encoding='utf-8'))
                and 'TRONQUEIRA_REPO_DADOS:' not in arq.read_text(encoding='utf-8')]
    assert not faltando, f'workflow com artefato sem TRONQUEIRA_REPO_DADOS no env: {faltando}'
