"""Agenda e envio dos Shorts (cortes verticais) pela API do canal.

Regras (docs/cadencia.json, decisões de 27/11 e 28/11/2026):
- 1 Short por dia às 12h de Brasília; a partir de 29/11/2026, 2 por dia (12h e 18h), sempre, sempre num dia DEPOIS da
  estreia do longo-pai;
- os cortes saem na ordem dos longos (corte 1, 2, 3 do primeiro longo, depois os do segundo...);
- o que já está no canal fica onde está; o que falta ocupa os dias livres a partir de agora,
  e um dia perdido simplesmente não é usado (o item vai para a próxima vaga livre);
- o envio é idempotente pela chave do corte (episódio + número do corte), gravada como tag no envio. O título
  muda, se repete e é truncado; a chave não (auditoria S10-04, S08-17, S17-20). Shorts antigos, sem a tag, são
  reconhecidos pelo título só quando esse título é único no plano; título repetido vai para quarentena, e Short
  recusado pelo YouTube também, em vez de ser reenviado todo dia.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

FUSO = ZoneInfo('America/Sao_Paulo')
HORA = time(12, 0)
SEGUNDA_HORA = time(18, 0)
DOIS_POR_DIA_DESDE = date(2026, 11, 29)  # titular, 28/11/2026 (22h26): 2 por dia já a partir de 29/11; antes era 1/12
ANTECEDENCIA = timedelta(hours=3)     # menos que isso até a vaga: a vaga é dada como perdida
HORIZONTE_DIAS = 8                     # só envia o que estreia nos próximos 8 dias
MAX_POR_EXECUCAO = 6                   # canal novo: poucos envios por vez


def horas_do_dia(dia: date) -> tuple:
    return (HORA, SEGUNDA_HORA) if dia >= DOIS_POR_DIA_DESDE else (HORA,)


def chave_short(episodio: str, n: int) -> str:
    """Identidade estável do corte: o n é a posição do corte em cortes.json (contando os que falharam)."""
    return f'tronqueira-{episodio.lower()}-c{int(n)}'


CHAVE = re.compile(r'^tronqueira-(ep-\d{4})-c(\d+)$')


def chave_de_tags(tags) -> str | None:
    for t in tags or []:
        if CHAVE.match(t or ''):
            return t
    return None


def da_chave(chave: str):
    """(episódio, corte) a partir da chave; (None, None) se não for uma chave."""
    m = CHAVE.match(chave or '')
    return (m.group(1).upper(), int(m.group(2))) if m else (None, None)


def titulo_short(titulo_corte: str) -> str:
    sufixo = ' #shorts'
    return titulo_corte.strip()[:100 - len(sufixo)].rstrip() + sufixo


def descricao_short(titulo_longo: str, video_pai: str | None) -> str:
    linhas = [f'A história completa está no canal: {titulo_longo}']
    if video_pai:
        linhas.append(f'Assista: https://youtu.be/{video_pai}')
    return '\n'.join(linhas)


def instante(dia: date, hora: time = HORA) -> datetime:
    return datetime.combine(dia, hora, tzinfo=FUSO).astimezone(timezone.utc)


def _vaga(quando) -> tuple:
    """(dia, hora) em Brasília de um instante já agendado; data sem hora vale como a vaga do meio-dia."""
    if isinstance(quando, datetime):
        local = quando.astimezone(FUSO)
        hora = min(horas_do_dia(local.date()), key=lambda h: abs((local.hour * 60 + local.minute) - (h.hour * 60 + h.minute)))
        return local.date(), hora
    return quando, HORA


def distribuir(pendentes: list, usadas: set, limite: datetime):
    """Dá uma vaga livre a cada corte pendente, na ordem da fila. Com cortes curtos na fila (teste de duração T6), cada
    dia leva um curto e um no formato atual, e o horário se inverte no dia seguinte: nenhum dos dois fica só com o
    meio-dia. A escolha sai da data, não da posição, porque o plano é refeito todo dia com a fila já menor."""
    fila = list(pendentes)
    teste = any(p['_curto'] for p in fila)
    d = limite.astimezone(FUSO).date()
    while fila:
        for h in horas_do_dia(d):
            if not fila or (d, h) in usadas or instante(d, h) < limite:
                continue
            if teste:
                curto = (d.toordinal() + (h == SEGUNDA_HORA)) % 2 == 1
                prontos = [p for p in fila if p['_desde'] <= d]
                escolhido = next((p for p in prontos if p['_curto'] == curto), prontos[0] if prontos else None)
            else:
                escolhido = fila[0] if fila[0]['_desde'] <= d else None
            if escolhido:
                fila.remove(escolhido)
                yield escolhido, (d, h)
        d += timedelta(days=1)


def planejar(longos: list[dict], ocupados: dict, agora: datetime, por_chave: dict | None = None,
             recusados=()) -> list[dict]:
    """longos: [{'episodio','data' (date),'video_id','titulo','cortes':[{'n','arquivo','titulo'}]}] em ordem de estreia.
    por_chave: chave do corte (tag) -> instante (datetime) ou dia (date) do Short já no canal.
    ocupados: Shorts antigos, sem a tag: título -> instante ou dia.
    recusados: chaves ou títulos de Shorts que o YouTube recusou (uploadStatus rejected/failed).
    Devolve todos os cortes com a vaga (dia, hora, instante); os já enviados marcados como tal e os em quarentena
    com o motivo, sem vaga."""
    por_chave = por_chave or {}
    recusados = set(recusados)
    usadas = {_vaga(q) for q in list(ocupados.values()) + list(por_chave.values())}
    repetidos = Counter(titulo_short(c['titulo'] or lg['titulo']) for lg in longos for c in lg['cortes'])
    plano, pendentes = [], []
    limite = agora + ANTECEDENCIA
    for lg in sorted(longos, key=lambda x: x['data']):
        for c in lg['cortes']:
            t = titulo_short(c['titulo'] or lg['titulo'])
            chave = chave_short(lg['episodio'], c['n'])
            item = {'episodio': lg['episodio'], 'n': c['n'], 'chave': chave, 'arquivo': c['arquivo'], 'titulo': t,
                    'descricao': descricao_short(lg['titulo'], lg.get('video_id')), 'video_pai': lg.get('video_id')}
            ja = por_chave.get(chave)
            if ja is None and chave not in recusados and t in ocupados:
                if repetidos[t] > 1:      # o título não diz qual dos cortes está no canal: não adivinhar nem reenviar
                    plano.append({**item, 'dia': None, 'hora': None, 'instante': None, 'enviado': False,
                                  'quarentena': 'título repetido em mais de um corte e Short antigo sem chave'})
                    continue
                ja = ocupados[t]
            if ja is not None:
                d, h = _vaga(ja)
                plano.append({**item, 'dia': d, 'hora': h.strftime('%H:%M'), 'instante': instante(d, h), 'enviado': True})
                continue
            if chave in recusados or t in recusados:
                plano.append({**item, 'dia': None, 'hora': None, 'instante': None, 'enviado': False,
                              'quarentena': 'o YouTube recusou o envio anterior; conferir no Studio antes de reenviar'})
                continue
            item['_desde'] = lg['data'] + timedelta(days=1)
            item['_curto'] = c.get('curto') is True
            plano.append(item)
            pendentes.append(item)
    for item, (d, h) in distribuir(pendentes, usadas, limite):
        item.update({'dia': d, 'hora': h.strftime('%H:%M'), 'instante': instante(d, h), 'enviado': False})
    for item in pendentes:
        item.pop('_desde'), item.pop('_curto')
    return plano


def a_enviar(plano: list[dict], agora: datetime) -> list[dict]:
    limite = agora + timedelta(days=HORIZONTE_DIAS)
    fila = [p for p in plano if not p['enviado'] and not p.get('quarentena') and p['video_pai']
            and agora + ANTECEDENCIA <= p['instante'] <= limite]
    return sorted(fila, key=lambda p: p['instante'])[:MAX_POR_EXECUCAO]


ESTOQUE_MINIMO_DIAS = 3          # auditoria S00-03/S08-13/S20-01: avisar antes de faltar Short, sem baixar o portão
ESTOQUE_AVISO_DIAS = 5           # 19/12/2026: o aviso sai com folga de 2 dias para repor antes de cair no mínimo
MAX_CORTES_POR_LONGO = 6         # 3 da produção + até 3 extras (05/12/2026), o mesmo teto de cortes_extras_sessao


def mesclar_cortes(do_release: list, do_ramo: list | None) -> list:
    """cortes.json que vale para o episódio. Os cortes feitos na sessão do Claude ficam na branch cortes-extras, num
    cortes.json que repete os do release e acrescenta os novos no fim (19/12/2026: 11 cortes ficaram fora do YouTube
    porque o publicador só lia o release). Vale o do ramo quando é mais longo e começa igual ao do release."""
    do_release = list(do_release or [])
    if not do_ramo or len(do_ramo) <= len(do_release):
        return do_release
    if [c.get('arquivo') for c in do_ramo[:len(do_release)]] != [c.get('arquivo') for c in do_release]:
        return do_release
    return list(do_ramo)


def com_espaco_para_cortes(longos: list[dict]) -> list[str]:
    """Episódios com longo no ar que ainda aceitam cortes extras (menos de MAX_CORTES_POR_LONGO aprovados), dos que
    têm menos cortes para os que têm mais: é por onde começar a repor."""
    com_espaco = [lg for lg in longos if lg.get('video_id') and len(lg.get('cortes') or []) < MAX_CORTES_POR_LONGO]
    return [lg['episodio'] for lg in sorted(com_espaco, key=lambda lg: (len(lg.get('cortes') or []), lg['episodio']))]


def estoque(plano: list[dict], longos: list[dict], agora: datetime) -> dict:
    """Quantos dias de Shorts ainda há, a 2 por dia.
    - enviados: já agendados no YouTube a partir de agora;
    - prontos: cortes aprovados que ainda não foram enviados (fora os em quarentena), inclusive os de longo que
      ainda não estreou;
    - rendimento: cortes aprovados por longo que tem cortes.json (a meta para 14 Shorts por semana com ~3 longos é
      ~4,7)."""
    futuros = [p for p in plano if p['enviado'] and p.get('instante') and p['instante'] >= agora]
    prontos = [p for p in plano if not p['enviado'] and not p.get('quarentena')]
    com_cortes = [lg for lg in longos if lg.get('cortes')]
    por_dia = len(horas_do_dia(agora.date() + timedelta(days=1)))
    dias_enviados = len(futuros) / por_dia
    dias_total = (len(futuros) + len(prontos)) / por_dia
    return {'enviados': len(futuros), 'prontos': len(prontos), 'por_dia': por_dia,
            'dias_enviados': round(dias_enviados, 1), 'dias_total': round(dias_total, 1),
            'rendimento': round(sum(len(lg['cortes']) for lg in com_cortes) / len(com_cortes), 2) if com_cortes else None,
            'longos_com_cortes': len(com_cortes), 'abaixo_do_minimo': dias_total < ESTOQUE_MINIMO_DIAS,
            'abaixo_do_aviso': dias_total < ESTOQUE_AVISO_DIAS, 'repor_em': com_espaco_para_cortes(longos)}
