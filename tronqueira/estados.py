"""Máquina de estados do episódio (plano: Modelo de dados e regras de operação).

PAUTA → APROVADA → PESQUISA → ROTEIRO → REVISADO → MÍDIA → RENDER → VALIDADO → AGENDADO → PUBLICADO → MONITORADO
FALHA e BLOQUEADO são saídas laterais. De FALHA o episódio pode voltar ao estado em que falhou
(retomada); de BLOQUEADO só sai por decisão explícita (ex.: fonte nova chegou).
"""
from .db import agora

FLUXO = ['PAUTA', 'APROVADA', 'PESQUISA', 'ROTEIRO', 'REVISADO', 'MIDIA', 'RENDER',
         'VALIDADO', 'AGENDADO', 'PUBLICADO', 'MONITORADO']
LATERAIS = {'FALHA', 'BLOQUEADO'}

# Voltas permitidas dentro do fluxo: o revisor reprovou o roteiro → refaz o roteiro; a conferência humana
# reprovou imagens de um episódio pronto → refaz só essas imagens (e o render que depende delas).
VOLTAS = {('REVISADO', 'ROTEIRO'), ('ROTEIRO', 'PESQUISA'), ('VALIDADO', 'MIDIA')}


class TransicaoInvalida(ValueError):
    pass


def permitida(atual: str, novo: str, anterior: str = None) -> bool:
    """anterior: estado em que o episódio estava ao entrar em FALHA/BLOQUEADO."""
    if novo in LATERAIS:
        return atual not in LATERAIS or atual == novo
    if atual in LATERAIS:
        return novo == anterior  # retomada só no ponto em que parou, nunca pulando etapa
    i, j = FLUXO.index(atual), FLUXO.index(novo)
    return j == i + 1 or (atual, novo) in VOLTAS


def mudar_estado(con, episode_id: str, novo: str, motivo: str = '') -> None:
    row = con.execute('SELECT state FROM episodes WHERE episode_id = ?', (episode_id,)).fetchone()
    if row is None:
        raise KeyError(episode_id)
    atual = row['state']
    anterior = None
    if atual in LATERAIS:
        ev = con.execute('SELECT from_state FROM episode_events WHERE episode_id = ? AND to_state = ? ORDER BY id DESC LIMIT 1',
                         (episode_id, atual)).fetchone()
        anterior = ev['from_state'] if ev else None
    if not permitida(atual, novo, anterior):
        raise TransicaoInvalida(f'{episode_id}: {atual} → {novo} não é permitido')
    t = agora()
    con.execute('UPDATE episodes SET state = ?, state_reason = ?, updated_at = ? WHERE episode_id = ?',
                (novo, motivo, t, episode_id))
    con.execute('INSERT INTO episode_events (episode_id, from_state, to_state, reason, at) VALUES (?,?,?,?,?)',
                (episode_id, atual, novo, motivo, t))
    con.commit()
