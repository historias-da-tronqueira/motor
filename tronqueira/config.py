"""Onde ficam os dados do canal (estado, releases de mídia, docs).

O motor pode rodar no repositório dos dados ou num repositório separado só de código. Por isso o nome nunca fica
escrito no código:
- TRONQUEIRA_REPO_DADOS (dono/repositório), definido no workflow;
- senão, o `origin` do clone em que o código está rodando;
- senão, GITHUB_REPOSITORY.
"""
import os
import re
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


def _do_origin() -> str:
    try:
        url = subprocess.run(['git', 'remote', 'get-url', 'origin'], cwd=RAIZ, capture_output=True, text=True,
                             timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ''
    m = re.search(r'github\.com[:/]([^/]+/[^/]+?)(?:\.git)?$', url) or re.search(r'/git/([^/]+/[^/]+?)(?:\.git)?$', url)
    return m.group(1) if m else ''


def repo_dados() -> str:
    r = os.environ.get('TRONQUEIRA_REPO_DADOS') or _do_origin() or os.environ.get('GITHUB_REPOSITORY') or ''
    if not r:
        raise RuntimeError('repositório dos dados desconhecido: defina TRONQUEIRA_REPO_DADOS')
    return r


REPOSITORIOS_PUBLICOS = {'historias-da-tronqueira/motor'}


def em_repositorio_publico() -> bool:
    """True quando o código roda no motor público: o repositório da execução não é o dos dados.

    Log e resumo de execução de repositório público são visíveis para qualquer pessoa; números de audiência, custos e
    aprendizado do canal só vão para o log no repositório dos dados.
    """
    proprio = os.environ.get('GITHUB_REPOSITORY', '')
    dados = os.environ.get('TRONQUEIRA_REPO_DADOS', '')
    # 21/12/2026 (auditoria, R1): sem o secret REPO_DADOS o workflow cai em `github.repository`, e o motor público
    # passaria a se achar o repositório dos dados. O nome do motor público vale por si.
    if proprio.lower() in REPOSITORIOS_PUBLICOS:
        return True
    return bool(proprio and dados and proprio != dados)


def registrar(texto: str, no_publico: str = 'detalhe omitido: o log deste repositório é público') -> None:
    """Imprime `texto` no log; no motor público, imprime só `no_publico`."""
    print(no_publico if em_repositorio_publico() else texto, flush=True)
