"""Cota do Metricool e estado de entrega de cada post (25/12/2026).

O plano grátis do Metricool publica 20 posts por mês e conta uma vez por rede em que o post sai; o contador zera no
dia 1º. Agendar além disso é aceito: o post entra na fila e só falha na hora ("You have reached your Metricool account
limit."), sem ID nativo. Aconteceu em 05/12 e de novo em 25/12, porque a regra "não usar o Metricool até 01/01" vivia
só no texto de uma tarefa. Aqui ela vira conta: `avaliar` diz se ainda cabe, e em dúvida responde que não.

Estados (`classificar`), a partir do que a via devolveu:
- DELIVERED               publicado E com ID ou URL da rede. Só isto conta como entrega;
- QUEUED                  aceito pela via, ainda não venceu;
- QUOTA_BLOCKED           cota mensal da via acabou: não tentar de novo por ela antes da virada do mês;
- AUTH_REQUIRED           conta desconectada ou sem permissão;
- FAILED_RETRYABLE        a rede recusou por limite do dia ou por volume: dá para tentar depois;
- UNKNOWN_RECONCILIATION  não dá para saber se saiu (tempo esgotado, erro desconhecido, venceu sem resposta):
                          conferir na rede ANTES de qualquer nova tentativa.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

FUSO = ZoneInfo('America/Sao_Paulo')
FUSO_CONTA = ZoneInfo('Europe/Madrid')    # a conta do Metricool guarda datas nesse fuso (joinDate)
LIMITE_MENSAL = 20
RESERVA = 2                               # folga para erro de contagem
TOLERANCIA = timedelta(minutes=30)

DELIVERED, QUEUED, QUOTA_BLOCKED = 'DELIVERED', 'QUEUED', 'QUOTA_BLOCKED'
AUTH_REQUIRED, FAILED_RETRYABLE = 'AUTH_REQUIRED', 'FAILED_RETRYABLE'
UNKNOWN = 'UNKNOWN_RECONCILIATION'

COTA_MENSAL = re.compile(r'metricool account limit|monthly (post|publi\w+) limit|limit of \d+ posts (per|a) month|'
                         r'maximum number of posts.{0,40}plan', re.I)
# sinal de que o post pode ter saído apesar do erro: vence qualquer outra palavra da mensagem
TALVEZ_SAIU = re.compile(r'time.{0,2}out|unknown|published|\bstatus\b|network|gateway|connection|interrupt', re.I)
SEM_ACESSO = re.compile(r'authenti|unauthori[sz]ed|access token|token (has )?(expired|invalid)|invalid.{0,12}token|'
                        r'permission|reconnect|password.?changed|sign.?in.?again|oauth', re.I)
VOLUME = re.compile(r'rate.?limit|too many (requests|posts)|spam_risk|daily (post|publi\w+|upload)?\s*limit|'
                    r'24.?hours?|quota', re.I)


def classificar(status, detalhe=None, id_nativo=None, url=None, agendado: datetime | None = None,
                agora: datetime | None = None, http: int | None = None) -> str:
    st, txt = (status or '').upper(), detalhe or ''
    if st in ('PUBLISHED', 'COMPLETED'):
        return DELIVERED if (id_nativo or url) else UNKNOWN
    if st in ('PENDING', 'SCHEDULED', 'PUBLISHING', 'SUBMITTED', 'INPROGRESS', ''):
        if http is None and not (agendado and agora and agora > agendado + TOLERANCIA):
            return QUEUED
        if http is None:
            return UNKNOWN
    if id_nativo or url:
        return UNKNOWN                      # erro, mas com ID da rede: alguma coisa saiu
    if COTA_MENSAL.search(txt):
        return QUOTA_BLOCKED
    if TALVEZ_SAIU.search(txt):
        return UNKNOWN
    if http in (401, 403) or SEM_ACESSO.search(txt):
        return AUTH_REQUIRED
    if http == 429 or VOLUME.search(txt):
        return FAILED_RETRYABLE
    return UNKNOWN


def _quando(post: dict) -> datetime | None:
    pd = post.get('publicationDate') or {}
    valor = pd.get('dateTime') if isinstance(pd, dict) else pd
    if not valor:
        return None
    t = datetime.fromisoformat(str(valor).replace('Z', '+00:00'))
    if t.tzinfo is None:
        t = t.replace(tzinfo=ZoneInfo((pd.get('timezone') if isinstance(pd, dict) else None) or 'America/Sao_Paulo'))
    return t.astimezone(FUSO)


def _mes(t: datetime, fuso=FUSO) -> str:
    return t.astimezone(fuso).strftime('%Y-%m')


def meses_possiveis(t: datetime) -> set:
    return {_mes(t), _mes(t, timezone.utc), _mes(t, FUSO_CONTA)}


def virada(mes: str) -> datetime:
    """Dia 1º do mês seguinte, 00h de Brasília: Madri e UTC já viraram antes, então a cota nova já vale."""
    a, m = (int(x) for x in mes.split('-'))
    return datetime(a + (m == 12), m % 12 + 1, 1, tzinfo=FUSO)


def uso(posts: list, mes: str) -> dict:
    """Conta por rede o que saiu e o que está na fila no mês. O fuso em que o Metricool vira o mês não é documentado:
    post da noite do último dia conta nos dois meses, para nunca prometer uma vaga que não existe. Estado que não se
    conhece ocupa vaga. Post sem data ou sem rede torna a leitura inválida (ValueError)."""
    saiu, fila, entradas, por_rede, erro = 0, 0, set(), {}, None
    for p in posts:
        t = _quando(p)
        if t is None or not p.get('providers'):
            raise ValueError(f"post {p.get('id')} sem data ou sem rede")
        if p.get('draft'):
            continue
        meses = meses_possiveis(t)
        for pr in p['providers']:
            st = (pr.get('status') or '').upper()
            if st == 'PUBLISHED' and mes in meses:
                saiu += 1
                entradas.add(p.get('id'))
                por_rede[pr.get('network')] = por_rede.get(pr.get('network'), 0) + 1
            elif COTA_MENSAL.search(pr.get('detailedStatus') or ''):
                if _mes(t) == mes:
                    erro = max(erro, t) if erro else t
            elif mes in meses:
                fila += 1
    return {'mes': mes, 'publicados': saiu, 'entradas_publicadas': len(entradas), 'na_fila': fila,
            'por_rede': por_rede, 'erro_de_cota_em': erro.isoformat() if erro else None}


def avaliar(posts: list | None, para: datetime, quantos: int = 1, limite: int = LIMITE_MENSAL,
            reserva: int = RESERVA) -> dict:
    """Cabe publicar `quantos` (post x rede) pelo Metricool no mês de `para`? Sem leitura da fila, a resposta é não."""
    if quantos < 1:
        raise ValueError('quantos precisa ser 1 ou mais')
    if posts is not None:                   # na noite do último dia, o post pode cair no mês seguinte: vale o pior
        try:
            todas = [_avaliar_mes(posts, m, quantos, limite, reserva) for m in sorted(meses_possiveis(para))]
            return min(todas, key=lambda r: (r['permitido'], r['saldo']))
        except ValueError as e:
            return {**avaliar(None, para, quantos), 'motivo': f'leitura inválida: {e}'}
    return {'permitido': False, 'estado': UNKNOWN, 'mes': _mes(para), 'saldo': None, 'reabre_em': None,
            'motivo': 'sem leitura do getScheduledPosts do mês: não dá para saber se cabe'}


def _avaliar_mes(posts: list, mes: str, quantos: int, limite: int, reserva: int) -> dict:
    reabre = virada(mes).isoformat()
    u = uso(posts, mes)
    saldo = max(0, limite - reserva - u['publicados'] - u['na_fila'])
    base = {**u, 'limite': limite, 'reserva': reserva, 'saldo': saldo}
    if u['erro_de_cota_em']:
        return {**base, 'saldo': 0, 'permitido': False, 'estado': QUOTA_BLOCKED, 'reabre_em': reabre,
                'motivo': f"o Metricool já recusou post neste mês por cota ({u['erro_de_cota_em']})"}
    if quantos > saldo:
        return {**base, 'permitido': False, 'estado': QUOTA_BLOCKED, 'reabre_em': reabre,
                'motivo': f'pedidos {quantos}, cabem {saldo} no mês {mes}'}
    return {**base, 'permitido': True, 'estado': None, 'reabre_em': None, 'motivo': f'cabem {saldo}, pedidos {quantos}'}
