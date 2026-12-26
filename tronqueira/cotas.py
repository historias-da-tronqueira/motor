"""Cota do Metricool e estado de entrega de cada post (25/12/2026).

O plano grátis do Metricool publica 20 posts por mês e conta uma vez por rede em que o post sai; o contador zera no
dia 1º. Agendar além disso é aceito: o post entra na fila e só falha na hora ("You have reached your Metricool account
limit."), sem ID nativo. Aconteceu em 05/12 e de novo em 25/12, porque a regra "não usar o Metricool até 01/01" vivia
só no texto de uma tarefa. Aqui ela vira conta, e a conta só sabe dizer não: `avaliar` separa "acabou" (QUOTA_BLOCKED) de
"não dá para saber" (QUOTA_UNKNOWN) e nunca libera, porque nenhuma via lida aqui traz o contador oficial do mês.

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
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

FUSO = ZoneInfo('America/Sao_Paulo')
FUSO_CONTA = ZoneInfo('Europe/Madrid')    # a conta do Metricool guarda datas nesse fuso (joinDate)
LIMITE_MENSAL = 20
TOLERANCIA = timedelta(minutes=30)

DELIVERED, QUEUED, QUOTA_BLOCKED = 'DELIVERED', 'QUEUED', 'QUOTA_BLOCKED'
AUTH_REQUIRED, FAILED_RETRYABLE = 'AUTH_REQUIRED', 'FAILED_RETRYABLE'
UNKNOWN = 'UNKNOWN_RECONCILIATION'
QUOTA_UNKNOWN = 'QUOTA_UNKNOWN'           # sem contador oficial do mês: não agendar pela via
TETO_LEITURA = 50                         # maior leitura comparada item a item foi de 47 posts; daí para cima, dividir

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
    """Conta por rede o que a leitura mostra no mês: pode faltar post, então nunca é o total. O fuso em que o Metricool
    vira o mês não é documentado: post da noite do último dia conta nos dois meses, para errar só para o lado do não.
    Estado que não se conhece ocupa vaga. Post sem data ou sem rede, e rascunho que diz ter sido processado, tornam a
    leitura inválida (ValueError)."""
    saiu, fila, por_rede, erro = 0, 0, {}, None
    for p in posts:
        t = _quando(p)
        if t is None or not p.get('providers'):
            raise ValueError(f"post {p.get('id')} sem data ou sem rede")
        if p.get('draft'):
            if any((x.get('status') or '').upper() != 'PENDING' or _saiu(x) for x in p['providers']):
                raise ValueError(f"post {p.get('id')} é rascunho e diz ter sido processado: estado incoerente")
            continue
        meses = meses_possiveis(t)
        for pr in p['providers']:
            st = (pr.get('status') or '').upper()
            if st == 'PUBLISHED' and mes in meses:
                saiu += 1
                por_rede[pr.get('network')] = por_rede.get(pr.get('network'), 0) + 1
            elif COTA_MENSAL.search(pr.get('detailedStatus') or ''):
                if _mes(t) == mes:
                    erro = max(erro, t) if erro else t
            elif mes in meses:
                fila += 1
    return {'mes': mes, 'publicados_lidos': saiu, 'na_fila_lidos': fila, 'por_rede': por_rede,
            'erro_de_cota_em': erro.isoformat() if erro else None}


def _saiu(pr: dict) -> bool:
    return bool(pr.get('id') or pr.get('publicUrl'))


def _conferir_post(p, de: date, ate: date, fuso: str, agora: datetime) -> None:
    """Formato, fuso, período e coerência entre data, estado e ID. Só passam os estados já vistos no conector. O rascunho
    que diz ter saído é recusado em `uso`."""
    ok = (isinstance(p, dict) and type(p.get('id')) is int and type(p.get('draft')) is bool
          and isinstance(p.get('providers'), list) and p['providers'] and isinstance(p.get('publicationDate'), dict)
          and all(isinstance(x, dict) and isinstance(x.get('network'), str) and x['network']
                  and x.get('status') in ('PUBLISHED', 'PENDING', 'ERROR') for x in p['providers']))
    if not ok:
        raise ValueError(f'post fora do formato esperado: {str(p)[:80]}')
    pd, redes = p['publicationDate'], [x['network'] for x in p['providers']]
    if pd.get('timezone') != fuso or not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d', str(pd.get('dateTime'))):
        raise ValueError(f"post {p['id']}: data fora do fuso pedido ({fuso}) ou do formato: {pd}")
    if len(set(redes)) != len(redes):
        raise ValueError(f"post {p['id']}: rede repetida")
    t = _quando(p)
    if not de <= t.date() <= ate:
        raise ValueError(f"post {p['id']} fora do período declarado ({de} a {ate})")
    for x in p['providers']:
        st = x['status']
        if (st == 'PUBLISHED') != _saiu(x):
            raise ValueError(f"post {p['id']} diz {st}, mas o ID da rede não combina: estado incoerente")
        if st != 'PENDING' and t > agora:
            raise ValueError(f"post {p['id']} diz {st} antes da hora marcada: estado incoerente")
        if st == 'PENDING' and not p['draft'] and agora > t + TOLERANCIA:
            raise ValueError(f"post {p['id']} venceu e ainda diz PENDING: conferir na rede")


def conferir_leitura(leituras: list, consumo: dict, marca: str, para: datetime, agora: datetime) -> list:
    """Junta as leituras [(resposta inteira, de, ate)] do getScheduledPosts e devolve os posts, se nada nelas se contradiz.
    ValueError diz o que está errado.

    Passar aqui NÃO prova o consumo do mês. A descrição do conector promete só posts agendados, um mês sem uso volta igual
    a um histórico omitido, e a resposta não traz conta, marca nem total. O registro `consumo` serve para reprovar leitura
    que contradiz o que o Metricool já confirmou (id, data e hora, redes), nunca para aprovar."""
    conhecidos = consumo.get('publicados') if isinstance(consumo, dict) else None
    if not conhecidos:
        raise ValueError('sem registro de consumo (data/metricool_consumo.json) para comparar')
    if str(consumo.get('marca')) != str(marca):
        raise ValueError(f"o registro de consumo é da marca {consumo.get('marca')}, não {marca}")
    if not leituras:
        raise ValueError('nenhuma leitura')
    posts, leituras = {}, sorted(leituras, key=lambda x: x[1])
    for resposta, de, ate in leituras:
        if de > ate:
            raise ValueError(f'período invertido: {de} a {ate}')
        if not isinstance(resposta, dict) or set(resposta) != {'data'} or not isinstance(resposta['data'], list):
            raise ValueError('a resposta não é {"data": [...]}: pode ser erro, página ou formato novo')
        if len(resposta['data']) >= TETO_LEITURA:
            raise ValueError(f"leitura de {de} a {ate} com {len(resposta['data'])} posts: divida em períodos menores")
        for p in resposta['data']:
            _conferir_post(p, de, ate, consumo['fuso'], agora)
            if p['id'] in posts:
                raise ValueError(f"post {p['id']} veio duas vezes: leituras sobrepostas?")
            posts[p['id']] = p
    for (_, _, a), (_, b, _) in zip(leituras, leituras[1:]):
        if b != a + timedelta(days=1):
            raise ValueError(f'as leituras não se encostam: uma acaba em {a}, a outra começa em {b}')
    inicio, fim = leituras[0][1], leituras[-1][2]
    meses = sorted(meses_possiveis(para))
    ultimo = max(datetime.fromisoformat(c['em']).date() for c in conhecidos)
    precisa_de = min(date.fromisoformat(f'{meses[0]}-01') - timedelta(days=1), ultimo)
    precisa_ate = virada(meses[-1]).date() - timedelta(days=1)
    if inicio > precisa_de or fim < precisa_ate:
        raise ValueError(f'leia de {precisa_de} a {precisa_ate}; a leitura foi de {inicio} a {fim}')
    for c in conhecidos:
        em = datetime.fromisoformat(c['em']).replace(tzinfo=ZoneInfo(consumo['fuso']))
        if not inicio <= em.date() <= fim:
            continue
        p = posts.get(c['id'])
        if p is None or {x['network'] for x in p['providers'] if x['status'] == 'PUBLISHED'} != set(c['redes']):
            raise ValueError(f"o post {c['id']}, já publicado em {c['em'][:10]}, não veio como PUBLISHED nas mesmas redes: "
                             'a leitura não traz o histórico')
        if _quando(p) != em:
            raise ValueError(f"o post {c['id']} saiu em {c['em']}, mas a leitura diz {p['publicationDate']['dateTime']}")
    return list(posts.values())


def avaliar(posts: list | None, para: datetime, quantos: int = 1, limite: int = LIMITE_MENSAL) -> dict:
    """Por que não agendar `quantos` (post x rede) pelo Metricool no mês de `para`. `permitido` é sempre False.

    O que a leitura traz basta para dizer que a cota acabou (QUOTA_BLOCKED), nunca que sobra. O contador oficial só
    aparece na tela do planner. Liberar exige uma via oficial que diga conta, marca, mês, usado e limite, e entra aqui em
    outra revisão."""
    if quantos < 1:
        raise ValueError('quantos precisa ser 1 ou mais')
    base = {'permitido': False, 'estado': QUOTA_UNKNOWN, 'mes': _mes(para), 'reabre_em': None,
            'motivo': 'sem contador oficial do mês: a leitura não prova que há vaga'}
    if posts is None:
        return base
    try:
        usos = [uso(posts, m) for m in sorted(meses_possiveis(para))]
    except ValueError as e:
        return {**base, 'motivo': f'leitura inválida: {e}'}
    for u in usos:                          # na noite do último dia, o post pode cair no mês seguinte
        lidos = u['publicados_lidos'] + u['na_fila_lidos']
        if u['erro_de_cota_em'] or lidos + quantos > limite:
            motivo = (f"o Metricool já recusou post neste mês por cota ({u['erro_de_cota_em']})" if u['erro_de_cota_em']
                      else f'a leitura já mostra {lidos} de {limite} no mês; pedidos {quantos}')
            return {**base, **u, 'estado': QUOTA_BLOCKED, 'reabre_em': virada(u['mes']).isoformat(), 'motivo': motivo}
    return {**base, **usos[0]}
