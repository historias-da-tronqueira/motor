"""Fila do TikTok e do Threads (25/12/2026): o que falta em cada rede, numa conta só.

Essas duas redes saem pelo vidIQ, que publica de graça, mas só por uma sessão do Claude. Até aqui a tarefa semanal lia
data/agenda_shorts_manual.json, a agenda da ponte de dezembro, que quase não traz corte novo: o plano de verdade passou
a ser o dos Shorts do YouTube, montado pelo motor. Resultado: TikTok sem corte desde 20/12 e Threads desde 17/12.

A fila junta o plano (data/plano_shorts.json, gravado pelo motor) com o que cada rede já tem e devolve as vagas:
- 2 por dia por rede, 12h07 e 18h07, a mesma cadência do canal;
- a vaga é do corte do dia; se a rede já tem esse corte, entra o atrasado mais antigo, como nos Reels;
- nunca antes da data aprovada do corte, e nunca a mesma peça duas vezes na mesma rede;
- corte com estado incerto fica retido para conferência, em vez de ser repetido às cegas;
- post da rede que não se liga a nenhum corte segura a fila daquela rede até alguém dizer o que é.

O resultado de uma conferência vai para data/fila_conferidos.json: {"saiu": ["EP-0001:c1:tiktok"], "nao_saiu": [...],
"ignorar_posts": ["<publicationId ou id na rede>"]}. É o único jeito de soltar um retido."""
from __future__ import annotations

import json
import re
import time
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path

from . import cotas

REDES = ('tiktok', 'threads')
SEM_POST = ('cancelled', 'canceled', 'deleted', 'draft')
VAGAS = (('12:00', '12:07'), ('18:00', '18:07'))
ANTECEDENCIA = timedelta(minutes=30)
# como as legendas do canal continuam depois do título, desde 27/11/2026
CONVITES = tuple(f' {x}' for x in ('a historia completa', 'assista a historia', 'historia completa', 'um trecho de'))
VIDIQ_DESDE = date(2026, 12, 14)         # primeiro post do canal pelo vidIQ
LEITURA_VALE_S = 3600
FOLGA_VAGA = timedelta(hours=2)          # post já agendado a menos disso da vaga ocupa a vaga


def norm(t: str | None) -> str:
    t = unicodedata.normalize('NFKD', t or '').encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z0-9]+', ' ', t.replace('#shorts', ' ')).strip()


def titulo(item: dict) -> str:
    return (item.get('titulo') or '').replace('#shorts', '').strip()


def chave(item: dict) -> tuple:
    return item['episodio'], int(item['n'])


def corte_do_texto(texto: str | None, plano: list) -> list:
    """Cortes do plano cujo título inteiro abre a legenda, seguido do convite do canal. Mais de um = título repetido:
    ninguém adivinha qual. Título que o YouTube cortou em 100 caracteres casa pelo começo."""
    alvo = norm(texto)

    def casa(i):
        t = norm(titulo(i))
        if not t or not alvo.startswith(t):
            return False
        resto = alvo[len(t):]
        return len(i.get('titulo') or '') >= 99 or not resto or resto.startswith(CONVITES)
    achados = [i for i in plano if casa(i)]
    maior = max((len(norm(titulo(i))) for i in achados), default=0)
    return [chave(i) for i in achados if len(norm(titulo(i))) == maior]


def _instante(valor) -> datetime | None:
    if not valor:
        return None
    t = datetime.fromisoformat(str(valor).replace('Z', '+00:00'))
    return (t.replace(tzinfo=cotas.FUSO) if t.tzinfo is None else t).astimezone(cotas.FUSO)


def situacao_por_corte(con, plano: list, vidiq: list, agora: datetime, conferidos: dict | None = None) -> tuple:
    """({rede: {(ep, n): estado}}, {rede: [horários já ocupados]}, [posts não reconhecidos]). A entrega confirmada vence qualquer outro estado.

    Fontes: a lista de posts do vidIQ, os recibos de entregas_redes e as métricas lidas na própria rede."""
    peso = {cotas.DELIVERED: 4, cotas.QUEUED: 3, cotas.UNKNOWN: 2}      # recusa clara não entra: o corte volta à fila
    estados, ocupadas, estranhos = {r: {} for r in REDES}, {r: [] for r in REDES}, []
    conferidos = conferidos or {}
    ignorar = {str(x) for x in conferidos.get('ignorar_posts', [])}

    def anotar(rede, cortes, estado):
        for c in cortes:
            if peso.get(estado, 0) > peso.get(estados[rede].get(c), 0):
                estados[rede][c] = estado

    for d in vidiq:
        rede = (d.get('platform') or '').lower()
        if rede not in REDES or d.get('status') in SEM_POST:
            continue
        quando = _instante(d.get('scheduledFor') or d.get('completedAt'))
        if d.get('status') == 'reconciliationRequired':
            estado = cotas.UNKNOWN
        else:
            estado = cotas.classificar(d.get('status'), f"{d.get('failureCode') or ''} {d.get('failureReason') or ''}",
                                       d.get('platformPostId'), d.get('postUrl'), quando, agora)
        cortes = corte_do_texto(d.get('text'), plano)
        ids = {str(d.get('publicationId')), str(d.get('platformPostId'))}
        if not cortes and estado in peso and not ids & ignorar:
            estranhos.append({'rede': rede, 'post': d.get('publicationId'), 'texto': (d.get('text') or '')[:80]})
        anotar(rede, cortes, cotas.UNKNOWN if len(cortes) > 1 else estado)
        if quando and estado in (cotas.QUEUED, cotas.DELIVERED, cotas.UNKNOWN):
            ocupadas[rede].append(quando)
    tabelas = {n for (n,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'")} if con else set()
    if 'entregas_redes' in tabelas:
        for rede, sit, status, detalhe, idn, url, quando, ep, corte in con.execute(
                'SELECT rede, situacao, status, detalhe, id_nativo, url, agendado_para, episodio, corte FROM entregas_redes'):
            m = re.fullmatch(r'corte_(\d+)', corte or '')
            if rede not in REDES or not ep or not m or sit == 'cancelado':
                continue
            estado = cotas.UNKNOWN if sit == 'sumiu' else cotas.classificar(status, detalhe, idn, url,
                                                                           _instante(quando), agora)
            anotar(rede, [(ep, int(m.group(1)))], estado)
    if 'metricas_redes' in tabelas:
        for rede, ep, corte, texto, pid in con.execute(
                'SELECT DISTINCT plataforma, episodio, corte, texto, post_id FROM metricas_redes WHERE post_id IS NOT NULL'):
            if rede in REDES:
                cortes = [(ep, int(corte))] if ep and corte else corte_do_texto(texto, plano)
                anotar(rede, cortes, cotas.DELIVERED)
                if not cortes and str(pid) not in ignorar:
                    estranhos.append({'rede': rede, 'post': str(pid), 'texto': (texto or '')[:80]})
    for campo, estado in (('nao_saiu', None), ('saiu', cotas.DELIVERED)):
        for item in conferidos.get(campo, []):
            m = re.fullmatch(r'(EP-\d{4}):c(\d+):(\w+)', item)
            if not m or m.group(3) not in REDES:
                raise ValueError(f'conferido fora do formato: {item}')
            c, rede = (m.group(1), int(m.group(2))), m.group(3)
            if estado:
                estados[rede][c] = estado
            elif estados[rede].get(c) == cotas.UNKNOWN:       # só solta o incerto; entrega provada não volta atrás
                del estados[rede][c]
    return estados, ocupadas, estranhos


def montar(plano: list, estados: dict, ocupadas: dict, inicio: date, dias: int, agora: datetime, estranhos=()) -> dict:
    """{'fila', 'retidos', 'faltando', 'nao_reconhecidos'} para as vagas de `inicio` por `dias` dias. Todo corte vencido
    que a rede não tem aparece em uma das três primeiras."""
    fim = (inicio + timedelta(days=dias - 1)).isoformat()
    aprovados = sorted((i for i in plano if i.get('dia') and i.get('hora') and i.get('enviado') and not i.get('quarentena')),
                       key=lambda i: (str(i['dia']), i['hora']))
    repetidos = {t for t in (norm(titulo(i)) for i in aprovados)
                 if sum(norm(titulo(i)) == t for i in aprovados) > 1}
    fila, retidos, faltando = [], [], {}
    for rede in REDES:
        usados = set()
        retidos += [{'rede': rede, 'episodio': e, 'corte': n, 'estado': cotas.UNKNOWN,
                     'acao': 'conferir na rede se saiu antes de agendar'}
                    for (e, n), s in sorted(estados[rede].items()) if s == cotas.UNKNOWN]
        for i in plano:
            motivo = ('título igual ao de outro corte' if norm(titulo(i)) in repetidos else
                      f"em quarentena no YouTube: {i['quarentena']}" if i.get('quarentena') else
                      'a data passou e o YouTube ainda não tem' if not i.get('enviado')
                      and str(i.get('dia') or '9')[:10] < agora.astimezone(cotas.FUSO).date().isoformat() else None)
            if motivo and chave(i) not in estados[rede]:
                retidos.append({'rede': rede, 'episodio': i['episodio'], 'corte': int(i['n']), 'estado': 'RETIDO',
                                'acao': motivo})
        parada = any(e['rede'] == rede for e in estranhos)
        livres = [i for i in aprovados if chave(i) not in estados[rede] and norm(titulo(i)) not in repetidos]
        for d in (inicio + timedelta(days=x) for x in range(dias)):
            for hora_plano, hora_rede in VAGAS:
                vaga = datetime.fromisoformat(f'{d}T{hora_rede}').replace(tzinfo=cotas.FUSO)
                if parada or vaga < agora + ANTECEDENCIA or any(abs(o - vaga) < FOLGA_VAGA for o in ocupadas[rede]):
                    continue
                podem = [i for i in livres if chave(i) not in usados
                         and (str(i['dia'])[:10], i['hora']) <= (d.isoformat(), hora_plano)]
                if not podem:
                    continue
                do_dia = [i for i in podem if (str(i['dia'])[:10], i['hora']) == (d.isoformat(), hora_plano)]
                i = (do_dia or podem)[0]
                usados.add(chave(i))
                fila.append({'id': f"{i['episodio']}:c{int(i['n'])}:{rede}", 'rede': rede, 'publicar_em': vaga.isoformat(),
                             'episodio': i['episodio'], 'n': int(i['n']), 'arquivo': i['arquivo'], 'titulo': titulo(i),
                             'origem': 'do dia' if do_dia else 'atrasado', 'estado': 'EXPORT_READY'})
        faltando[rede] = [f"{i['episodio']}:c{int(i['n'])}" for i in livres
                          if chave(i) not in usados and str(i['dia'])[:10] <= fim]
    return {'fila': sorted(fila, key=lambda x: (x['publicar_em'], x['rede'])), 'retidos': retidos, 'faltando': faltando,
            'nao_reconhecidos': list(estranhos)}


def ler_destinos(caminho, inicio: date | None = None, fim: date | None = None, conferido_em: str | None = None) -> list:
    """Posts do vidiq_social_post_list, só se a leitura serve de prova: completa, recente, com as duas redes e desde o
    primeiro post do canal (ou desde 14 dias antes da última conferência gravada no banco). ValueError se não serve."""
    p = Path(caminho)
    if time.time() - p.stat().st_mtime > LEITURA_VALE_S:
        raise ValueError('a lista do vidIQ tem mais de 1 hora: leia de novo')
    d = json.loads(p.read_text(encoding='utf-8'))
    if not isinstance(d, dict) or not isinstance(d.get('destinations'), list) or not isinstance(d.get('window'), dict):
        raise ValueError('salve a resposta inteira do vidiq_social_post_list, com "destinations" e "window"')
    if d.get('nextCursor'):
        raise ValueError('a lista do vidIQ está incompleta (nextCursor): busque as outras páginas e junte')
    if inicio:
        desde = VIDIQ_DESDE
        if conferido_em:
            desde = max(desde, _instante(conferido_em).date() - timedelta(days=14))
        if _instante(d['window']['from']).date() > desde or _instante(d['window']['to']).date() <= fim:
            raise ValueError(f'leia o vidIQ de {desde} até depois de {fim}, sem filtro de rede')
        faltam = [r for r in REDES if not any((x.get('platform') or '').lower() == r for x in d['destinations'])]
        if faltam and not conferido_em:
            raise ValueError(f'a lista do vidIQ não traz nenhum post de {", ".join(faltam)}: leitura filtrada?')
    return d['destinations']


def ler_plano(caminho) -> list:
    itens = json.loads(Path(caminho).read_text(encoding='utf-8'))
    itens = itens.get('cortes', itens) if isinstance(itens, dict) else itens
    if not isinstance(itens, list) or not itens:
        raise ValueError('plano dos Shorts vazio ou fora do formato')
    return itens
