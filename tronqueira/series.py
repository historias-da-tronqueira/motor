"""Séries com continuação: a mesma pessoa e o mesmo mistério em episódios seguidos, para o público voltar. Os dados ficam em
data/series.json. Cada parte continua sendo uma história completa; só o fio fica aberto até a última."""
import json
from pathlib import Path

ARQUIVO = Path(__file__).resolve().parents[1] / 'data' / 'series.json'


def carregar(arquivo=None) -> list:
    arq = Path(arquivo or ARQUIVO)
    return json.loads(arq.read_text(encoding='utf-8')).get('series') or [] if arq.exists() else []


def da_pauta(pauta_id: str, arquivo=None) -> dict | None:
    """O que o roteirista e o revisor precisam saber da série desta pauta; None se ela não faz parte de nenhuma."""
    for s in carregar(arquivo):
        for i, p in enumerate(s['partes'], 1):
            if p['pauta'] == pauta_id:
                return {'nome': s['nome'], 'parte': i, 'total': len(s['partes']), 'fio': s['fio'],
                        'personagem_fixo': s['personagem_fixo'], 'nesta_parte': p['nesta_parte'],
                        'deixa_aberto': p.get('deixa_aberto'),
                        'ja_aconteceu': [a['nesta_parte'] + (' ' + a['deixa_aberto'] if a.get('deixa_aberto') else '')
                                         for a in s['partes'][:i - 1]]}
    return None


def proxima_parte(estados: dict, arquivo=None) -> str | None:
    """Pauta da próxima parte de uma série já começada, quando a anterior está pronta. `estados`: {pauta: estado}.
    Parte anterior ainda em produção ou parada: espera. Bloqueada: a série para ali."""
    for s in carregar(arquivo):
        pautas = [p['pauta'] for p in s['partes']]
        for ant, prox in zip(pautas, pautas[1:]):
            if estados.get(ant) == 'VALIDADO' and prox not in estados:
                return prox
    return None


def reservadas(estados: dict, arquivo=None) -> set:
    """Partes 2 em diante ainda não produzidas: não podem sair sozinhas, fora de ordem."""
    return {p['pauta'] for s in carregar(arquivo) for p in s['partes'][1:] if p['pauta'] not in estados}


def lembretes(serie: dict | None, ato: int, atos: int) -> list:
    if not serie:
        return []
    f = serie['personagem_fixo']
    L = [f"Este episódio é a história {serie['parte']} de {serie['total']} da série \"{serie['nome']}\", mas se entende sozinho. "
         f"{f['nome']} está na trama e tem sempre a mesma aparência na lista de personagens e nas imagens: {f['aparencia']}."]
    if ato == 1 and serie['parte'] > 1:
        L.append('No bloco 3 ou 4, UMA frase lembra o fio da série a quem chegou agora. Não resuma os episódios anteriores.')
    if ato == atos and serie['deixa_aberto']:
        L.append('A trama deste episódio se resolve por inteiro. Só no último bloco, antes da frase fixa, uma frase curta deixa '
                 f"aberto o fio da série: {serie['deixa_aberto']} Não diga \"próximo episódio\", não peça inscrição e não dê data.")
    elif ato == atos:
        L.append('É a última história da série: o fio se fecha aqui, sem ponta solta.')
    return L


def linha_da_descricao(serie: dict | None) -> str:
    return (f"Série \"{serie['nome']}\": história {serie['parte']} de {serie['total']}. Cada uma se entende sozinha."
            if serie else '')
