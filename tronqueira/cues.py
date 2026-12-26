"""Folha de trilha (cue sheet): escolhe a música por trecho da história, e não só por ato (HT-FLOW-EDIT-001).

É opcional e experimental. A produção não passa folha nenhuma, então vale a regra aprovada em 15/11/2026 (uma faixa por
ato). Quem usa é o piloto. A folha é uma lista de trechos, por número de bloco; o tempo sai da voz já gravada:

    {"de": 4, "ate": 5, "intencao": "revelacao", "motivo": "a porta abre", "faixa": "suspense_2", "sensibilidade": "nenhuma"}

- intencao: uma de INTENCOES; "silencio" e "repouso" tiram a música. faixa é opcional (sem ela, sai do clima da intenção).
- sensibilidade: "sagrado" e "sofrimento" sempre tiram a música.
- Cena fora da folha segue a faixa do ato. Trecho com defeito, sobreposto ou com faixa sem direito provado fica em
  silêncio, com o motivo registrado: a produção não para e nenhuma faixa duvidosa toca.

Faixa candidata (data/trilhas_candidatas.json, ex.: as geradas no Flow) nunca toca em produção, escreva o que escrever o
manifesto. Homologar é outro passo: tirar da lista de candidatas e entrar em data/licencas_ativos.json, com direito provado.
"""
import json
from pathlib import Path

from . import licencas

RAIZ = Path(__file__).resolve().parents[1]
CANDIDATAS = licencas.CANDIDATAS
# intenção -> clima do catálogo; None = sem música
INTENCOES = {'misterio': 'misterio', 'transicao': 'misterio', 'suspense': 'suspense', 'revelacao': 'suspense',
             'melancolia': 'melancolia', 'memoria': 'melancolia', 'repouso': None, 'silencio': None}
VETO = {'sagrado', 'sofrimento'}


class SemDireito(ValueError):
    pass


def _ler(arq) -> dict:
    return json.loads(Path(arq).read_text(encoding='utf-8')) if Path(arq).exists() else {}


def arquivo_da_faixa(faixa: str, intencao: str, modo: str = 'producao', pasta_candidatas=None) -> Path:
    """O arquivo de uma faixa com direito provado e conteúdo igual ao registrado. Levanta SemDireito."""
    aprovadas = {Path(f).stem: f for fs in _ler(RAIZ / 'data' / 'catalogo_trilhas.json')['climas'].values() for f in fs}
    if faixa in aprovadas:
        rel = f'assets/trilhas/{aprovadas[faixa]}'
        arq, esperado = RAIZ / rel, (_ler(licencas.REGISTRO).get(rel) or {}).get('sha256')
    else:
        cand = _ler(CANDIDATAS).get(faixa)
        if not cand:
            raise SemDireito(f'faixa {faixa!r} não está no catálogo')
        if modo != 'teste':
            raise SemDireito(f'faixa {faixa} é candidata: não toca em produção')
        if intencao not in (cand.get('intencoes') or []):
            raise SemDireito(f'faixa {faixa} não foi proposta para {intencao}')
        arq, esperado = Path(pasta_candidatas or '.') / cand['arquivo'], cand.get('sha256')
    if not arq.is_file() or not esperado or licencas._sha256(arq) != esperado:
        raise SemDireito(f'faixa {faixa}: arquivo ausente ou com sha256 diferente do registro')
    return arq


def _escolher(cue: dict, semente: int, modo: str, pasta) -> tuple:
    """(arquivo ou None, motivo)."""
    intencao, sens = cue.get('intencao'), cue.get('sensibilidade') or 'nenhuma'
    if not isinstance(intencao, str) or intencao not in INTENCOES:
        return None, f'intenção desconhecida: {intencao!r}'
    if sens != 'nenhuma':
        return None, f'veto: {sens}' if sens in VETO else f'sensibilidade desconhecida: {sens!r}'
    clima = INTENCOES[intencao]
    if clima is None:
        return None, cue.get('motivo') or intencao
    faixa = cue.get('faixa')
    if faixa is None:
        opcoes = _ler(RAIZ / 'data' / 'catalogo_trilhas.json')['climas'][clima]
        faixa = Path(opcoes[semente % len(opcoes)]).stem
    if not isinstance(faixa, str):
        return None, f'faixa inválida: {faixa!r}'
    try:
        return arquivo_da_faixa(faixa, intencao, modo, pasta), cue.get('motivo') or intencao
    except SemDireito as e:
        return None, str(e)


def resolver(rot: dict, folha: list, por_ato: dict, modo: str = 'producao', pasta_candidatas=None) -> dict:
    """{'cenas': {ordem do bloco: {'trilha', 'silencio', 'motivo'}}, 'avisos': [...]}. Nunca levanta por folha ruim."""
    from .montagem import semente_da_trilha
    cenas = {b['ordem']: {'trilha': por_ato.get(b.get('ato', 1)), 'silencio': False, 'motivo': 'regra do ato'}
             for b in rot['blocos']}
    avisos, vistas = [], set()
    if not isinstance(folha, list):
        folha, avisos = [], ['a folha não é uma lista: vale a regra do ato']
    for k, cue in enumerate(folha, 1):
        de, ate = (cue.get('de'), cue.get('ate')) if isinstance(cue, dict) else (None, None)
        if type(de) is not int or type(ate) is not int or not set(range(de, ate + 1)) & set(cenas):
            avisos.append(f'trecho {k} sem cenas válidas ({de} a {ate}): ignorado')
            continue
        arq, motivo = _escolher(cue, semente_da_trilha(rot), modo, pasta_candidatas)
        for o in range(de, ate + 1):
            if o not in cenas:
                avisos.append(f'trecho {k}: o bloco {o} não existe')
                continue
            if o in vistas:
                avisos.append(f'bloco {o} em mais de um trecho: silêncio')
                cenas[o] = {'trilha': None, 'silencio': True, 'motivo': 'trechos sobrepostos'}
                continue
            vistas.add(o)
            cenas[o] = {'trilha': arq, 'silencio': arq is None, 'motivo': motivo}
    return {'cenas': cenas, 'avisos': avisos}
