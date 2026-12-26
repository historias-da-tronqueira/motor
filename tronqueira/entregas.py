"""Entrega confirmada nas redes (auditoria S10-03 e S10-19).

Agendado não é publicado. Um post do Metricool para várias redes só conta como entregue rede por rede: cada rede
(provider) tem o seu status, o seu ID nativo e a sua URL pública. A rotina da noite lê no Metricool os posts do
período (getScheduledPosts também devolve os já publicados) e esta conciliação grava um recibo por post e rede em
`entregas_redes` e aponta o que não saiu.

Estados de cada rede:
- entregue: o Metricool diz PUBLISHED e devolveu ID nativo ou URL pública;
- pendente: ainda não chegou a hora (com folga de ATRASO_TOLERADO);
- atrasado: passou a hora e a folga e continua PENDING;
- falhou: qualquer outro status (ERROR, FAILED...) ou PUBLISHED sem ID nem URL;
- sumiu: está no registro da distribuição (docs/registros/distribuicao.md) mas o Metricool não devolveu;
- cancelado: tirado da fila do vidIQ antes de sair;
- duplicado: o mesmo título saiu (ou vai sair) mais de uma vez na mesma rede no mesmo dia.

O episódio e o corte vêm do registro da distribuição, pelo ID do Metricool, e não do texto do post.

Instagram e Facebook saem pelo Windsor desde 07/12/2026, sem post no Metricool. Para eles, `conciliar_agenda` compara
a agenda dos cortes (data/agenda_shorts_manual.json) com o que a leitura das redes mostra no ar, pelo título no começo
da legenda. Assim aparece também o corte que ninguém chegou a publicar, que não tem linha no registro.

TikTok e Threads saem pelo vidIQ desde 14/12/2026: `conciliar_vidiq` grava o recibo deles na mesma tabela."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from . import cotas

FUSO = ZoneInfo('America/Sao_Paulo')
ATRASO_TOLERADO = timedelta(minutes=30)
REDES = ('tiktok', 'threads', 'instagram', 'facebook', 'pinterest')
REDES_WINDSOR = {'ig': 'instagram', 'fb': 'facebook'}   # nomes do campo "redes" da agenda
TOLERANCIA_WINDSOR = timedelta(minutes=90)              # publica na vaga; a leitura do Windsor vem de cache

ESQUEMA = """
CREATE TABLE IF NOT EXISTS entregas_redes (
  metricool_id  TEXT NOT NULL,
  rede          TEXT NOT NULL,
  agendado_para TEXT,              -- ISO com fuso de Brasília
  situacao      TEXT NOT NULL,     -- entregue | pendente | atrasado | falhou | sumiu
  status        TEXT,              -- status do Metricool para a rede
  detalhe       TEXT,
  id_nativo     TEXT,
  url           TEXT,
  episodio      TEXT,
  corte         TEXT,
  conferido_em  TEXT NOT NULL,
  PRIMARY KEY (metricool_id, rede)
);
"""


def preparar(con):
    con.executescript(ESQUEMA)


def registro_da_distribuicao(caminho: Path) -> dict:
    """ID do Metricool -> {'data','hora','episodio','corte','redes'} a partir da tabela de distribuicao.md."""
    linhas = {}
    if not caminho.exists():
        return linhas
    for ln in caminho.read_text(encoding='utf-8').splitlines():
        cols = [c.strip() for c in ln.strip().strip('|').split('|')]
        if len(cols) != 6 or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', cols[0]) or not cols[5].isdigit():
            continue
        linhas[cols[5]] = {'data': cols[0], 'hora': cols[1], 'episodio': cols[2], 'corte': cols[3],
                           'redes': [r.strip() for r in cols[4].split(',') if r.strip()]}
    return linhas


def _agendado(post: dict):
    pd = post.get('publicationDate') or {}
    quando = pd.get('dateTime') if isinstance(pd, dict) else pd
    if not quando:
        return None
    t = datetime.fromisoformat(str(quando).replace('Z', '+00:00'))
    if t.tzinfo is None:
        t = t.replace(tzinfo=ZoneInfo((pd.get('timezone') if isinstance(pd, dict) else None) or 'America/Sao_Paulo'))
    return t.astimezone(FUSO)


def situacao(status: str | None, id_nativo, url, agendado, agora: datetime) -> str:
    st = (status or '').upper()
    if st == 'PUBLISHED':
        return 'entregue' if (id_nativo or url) else 'falhou'
    if st in ('PENDING', 'SCHEDULED', 'PUBLISHING', ''):
        if agendado is not None and agora > agendado + ATRASO_TOLERADO:
            return 'atrasado'
        return 'pendente'
    return 'falhou'


def titulo_do_post(texto: str | None) -> str:
    """Primeira frase do texto, normalizada: é o título do corte nas legendas da distribuição."""
    primeira = re.split(r'\.\s|\n', (texto or '').strip(), maxsplit=1)[0]
    return re.sub(r'\W+', ' ', primeira.lower()).strip()[:80]


def conciliar(posts: list, agora: datetime, distribuicao: dict | None = None, desde=None, ate=None) -> list:
    """Um recibo por post e rede. `posts` é o que o getScheduledPosts devolve (data) ou a forma compacta
    [{'id', 'publicationDate', 'providers': [{'network','status','id','publicUrl','detailedStatus'}]}].
    `desde`/`ate` (datetime) limitam a conferência dos itens do registro que o Metricool não devolveu."""
    distribuicao = distribuicao or {}
    recibos, vistos = [], set()
    for p in posts:
        mid = str(p.get('id'))
        quando = _agendado(p)
        reg = distribuicao.get(mid, {})
        for pr in p.get('providers') or []:
            rede = pr.get('network')
            if not rede:
                continue
            vistos.add((mid, rede))
            id_nativo, url = pr.get('id'), pr.get('publicUrl')
            recibos.append({'metricool_id': mid, 'rede': rede,
                            'agendado_para': quando.isoformat() if quando else None,
                            'situacao': situacao(pr.get('status'), id_nativo, url, quando, agora),
                            'status': pr.get('status'), 'detalhe': pr.get('detailedStatus'),
                            'id_nativo': id_nativo, 'url': url,
                            'episodio': reg.get('episodio'), 'corte': reg.get('corte'),
                            'titulo': titulo_do_post(p.get('text') or p.get('titulo'))})
    _marcar_duplicados(recibos)
    for mid, reg in distribuicao.items():
        quando = datetime.fromisoformat(f"{reg['data']}T{reg['hora']}").replace(tzinfo=FUSO)
        if (desde and quando < desde) or (ate and quando > ate) or quando + ATRASO_TOLERADO > agora:
            continue
        for rede in reg['redes']:
            if (mid, rede) not in vistos:
                recibos.append({'metricool_id': mid, 'rede': rede, 'agendado_para': quando.isoformat(),
                                'situacao': 'sumiu', 'status': None, 'detalhe': 'no registro da distribuição, '
                                'mas o Metricool não devolveu este post para esta rede',
                                'id_nativo': None, 'url': None, 'episodio': reg['episodio'], 'corte': reg['corte']})
    return recibos


def estado(r: dict, agora: datetime | None = None) -> str:
    """Estado do recibo na linguagem de tronqueira.cotas. Calculado, não gravado: o banco não muda de forma."""
    if r['situacao'] == 'cancelado':
        return 'CANCELLED'
    if r['situacao'] == 'sumiu':
        return cotas.UNKNOWN
    if r.get('status') == 'windsor':
        return {'entregue': cotas.DELIVERED, 'pendente': cotas.QUEUED}.get(r['situacao'], cotas.UNKNOWN)
    quando = datetime.fromisoformat(r['agendado_para']) if r.get('agendado_para') else None
    return cotas.classificar(r.get('status'), r.get('detalhe'), r.get('id_nativo'), r.get('url'), quando, agora)


def conciliar_vidiq(destinos: list, plano: list, agora: datetime) -> list:
    """Um recibo por destino do vidiq_social_post_list. O corte vem do título inteiro no começo da legenda."""
    from . import fila_redes
    recibos = []
    for d in destinos:
        if d.get('status') == 'draft' or not d.get('publicationId'):
            continue
        rede = (d.get('platform') or '').lower()
        texto = d.get('scheduledFor') or d.get('completedAt')
        quando = datetime.fromisoformat(texto.replace('Z', '+00:00')).astimezone(FUSO) if texto else None
        st = d.get('status')
        status = ('PUBLISHED' if st == 'completed' else 'CANCELLED' if st in fila_redes.SEM_POST else
                  'PENDING' if st in ('scheduled', 'submitted', 'inProgress') else 'ERROR')
        detalhe = ' '.join(x for x in (d.get('failureCode'), d.get('failureReason')) if x) or None
        if status == 'ERROR' and st != 'failed':
            detalhe = detalhe or f'estado {st} no vidIQ: conferir na rede'
        cortes = fila_redes.corte_do_texto(d.get('text'), plano)
        ep, n = cortes[0] if len(cortes) == 1 else (None, None)
        recibos.append({'metricool_id': f"vidiq:{d['publicationId']}", 'rede': rede,
                        'agendado_para': quando.isoformat() if quando else None,
                        'situacao': 'cancelado' if status == 'CANCELLED' else
                        situacao(status, d.get('platformPostId'), d.get('postUrl'), quando, agora),
                        'status': status, 'detalhe': detalhe, 'id_nativo': d.get('platformPostId'),
                        'url': d.get('postUrl'), 'episodio': ep, 'corte': f'corte_{n}' if n else None,
                        'titulo': titulo_do_post(d.get('text'))})
    _marcar_duplicados(recibos)
    return recibos


def _marcar_duplicados(recibos: list):
    grupos = {}
    for r in recibos:
        if r.get('titulo') and r['agendado_para'] and r['situacao'] not in ('falhou', 'cancelado'):
            grupos.setdefault((r['rede'], r['titulo'], r['agendado_para'][:10]), []).append(r)
    for (rede, _, _), rs in grupos.items():
        if len({r['metricool_id'] for r in rs}) > 1:
            for r in rs[1:]:
                r['duplicado_de'] = rs[0]['metricool_id']


def _normalizar(texto: str | None) -> str:
    return re.sub(r'\W+', ' ', (texto or '').lower()).strip()


def _curto(quando: datetime) -> str:
    return f'{quando:%d/%m %Hh%M}'


def conciliar_agenda(agenda: list, posts: list, agora: datetime, desde: datetime, ate: datetime,
                     metricool: list | tuple = ()) -> tuple[list, list]:
    """Um recibo por corte e rede do Instagram e do Facebook, mais os avisos do que não deu para conferir.

    `posts` é a lista da coleta das redes (a mesma do importar_redes: plataforma, post_id, publicado_em, texto).
    Um corte entra quando tem ao menos uma vaga entre `desde` e `ate`; as reposições são outra vaga do mesmo corte.
    Rede sem nenhum post na leitura não é conferida: falha de coleta não pode virar alarme de post perdido.
    `metricool`: recibos já feitos pelo Metricool, para o mesmo post não contar duas vezes."""
    lidas = {p.get('plataforma') for p in posts}
    avisos = [f'AVISO: {rede} NÃO CONFERIDO pela agenda: a coleta não trouxe nenhum post dessa rede'
              for rede in REDES_WINDSOR.values() if rede not in lidas]
    cortes = {}
    for item in agenda:
        vaga = datetime.fromisoformat(f"{item['dia']}T{item['hora']}").replace(tzinfo=FUSO)
        for sigla in item.get('redes') or REDES_WINDSOR:
            chave = (item['episodio'], Path(item['arquivo']).stem, REDES_WINDSOR[sigla])
            cortes.setdefault(chave, {'titulo': item['titulo'].replace('#shorts', ''), 'vagas': []})['vagas'].append(vaga)
    if not any(desde <= v <= ate for c in cortes.values() for v in c['vagas']):
        avisos.append('AVISO: a agenda não tem corte no período; Instagram e Facebook não foram conferidos por ela')
    ja_no_metricool = {(r['rede'], r.get('titulo'), r['agendado_para'][:10]) for r in metricool
                       if r.get('agendado_para') and r['situacao'] != 'falhou'}

    recibos = []
    for (episodio, corte, rede), c in sorted(cortes.items()):
        vagas = sorted(c['vagas'])
        if rede not in lidas or not any(desde <= v <= ate for v in vagas):
            continue
        curto = titulo_do_post(c['titulo'])
        if any((rede, curto, v.date().isoformat()) in ja_no_metricool for v in vagas):
            continue
        titulo = _normalizar(c['titulo'])
        no_ar = sorted((p for p in posts if p.get('plataforma') == rede
                        and f"{_normalizar(p.get('texto'))} ".startswith(f'{titulo} ')),
                       key=lambda p: p.get('publicado_em') or '')
        r = {'metricool_id': f'windsor:{episodio}:{corte}', 'rede': rede, 'status': 'windsor', 'detalhe': None,
             'id_nativo': None, 'url': None, 'episodio': episodio, 'corte': corte, 'titulo': curto}
        if no_ar:
            saiu = datetime.fromisoformat(no_ar[0]['publicado_em'].replace('Z', '+00:00')).astimezone(FUSO)
            vaga = max((v for v in vagas if v <= saiu + TOLERANCIA_WINDSOR), default=vagas[0])
            r.update(situacao='entregue', id_nativo=str(no_ar[0]['post_id']))
            if saiu - vaga > TOLERANCIA_WINDSOR:
                r['detalhe'] = f'saiu {_curto(saiu)}, depois da vaga de {_curto(vaga)}'
            if len(no_ar) > 1:
                r['duplicado_de'] = str(no_ar[0]['post_id'])
                r['detalhe'] = f'{len(no_ar)} posts na rede: ' + ', '.join(str(p['post_id']) for p in no_ar)
        else:
            proximas = [v for v in vagas if agora <= v + TOLERANCIA_WINDSOR]
            vaga = proximas[0] if proximas else vagas[-1]
            if proximas:
                passadas = [v for v in vagas if v < proximas[0]]
                r.update(situacao='pendente',
                         detalhe=f'não saiu em {_curto(passadas[-1])}; remarcado' if passadas else None)
            else:
                r.update(situacao='atrasado',
                         detalhe='não apareceu na leitura do Windsor; conferir na rede antes de repostar')
        r['agendado_para'] = vaga.isoformat()
        recibos.append(r)
    return recibos, avisos


def gravar(con, recibos: list, agora: datetime) -> int:
    """Recibo entregue não volta atrás: uma leitura posterior sem a rede não apaga a entrega já confirmada."""
    preparar(con)
    n = 0
    for r in recibos:
        antes = con.execute('SELECT situacao FROM entregas_redes WHERE metricool_id=? AND rede=?',
                            (r['metricool_id'], r['rede'])).fetchone()
        if antes and antes[0] == 'entregue' and r['situacao'] != 'entregue':
            continue
        con.execute('INSERT OR REPLACE INTO entregas_redes VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                    (r['metricool_id'], r['rede'], r['agendado_para'], r['situacao'], r['status'], r['detalhe'],
                     r['id_nativo'], r['url'], r['episodio'], r['corte'], agora.isoformat()))
        n += 1
    con.commit()
    return n


def problemas(recibos: list) -> list:
    return [r for r in recibos if r['situacao'] in ('atrasado', 'falhou', 'sumiu') or r.get('duplicado_de')]


def resumo(recibos: list) -> str:
    por = {}
    for r in recibos:
        por.setdefault(r['rede'], {}).setdefault(r['situacao'], 0)
        por[r['rede']][r['situacao']] += 1
    linhas = [f"{rede}: " + ', '.join(f'{k} {v}' for k, v in sorted(c.items())) for rede, c in sorted(por.items())]
    for r in problemas(recibos):
        quem = f"{r['episodio']} {r['corte']}" if r['episodio'] else f"post {r['metricool_id']}"
        tipo = 'DUPLICADO' if r.get('duplicado_de') else r['situacao'].upper()
        if r['situacao'] == 'falhou' and estado(r) == cotas.QUOTA_BLOCKED:
            tipo = 'SEM COTA'
        extra = f"mesmo título do post {r['duplicado_de']}" if r.get('duplicado_de') else (r['detalhe'] or r['status'])
        if tipo == 'SEM COTA' and r['agendado_para']:
            volta = cotas.virada(r['agendado_para'][:7])
            extra = f'a cota do mês acabou; volta em {volta:%d/%m/%Y}; não reagendar por esta via antes disso'
        linhas.append(f"PROBLEMA {tipo}: {r['rede']} {quem} às {r['agendado_para']} ({extra})")
    return '\n'.join(linhas) or 'nenhum post no período'


def compactar(posts: list) -> list:
    """Forma enxuta para caber no input do workflow: só o que a conciliação usa."""
    return [{'id': p.get('id'), 'publicationDate': p.get('publicationDate'), 'titulo': titulo_do_post(p.get('text')),
             'providers': [{k: pr.get(k) for k in ('network', 'status', 'id', 'publicUrl', 'detailedStatus')
                            if pr.get(k) is not None} for pr in p.get('providers') or []]} for p in posts]


def agora_utc() -> datetime:
    return datetime.now(timezone.utc).astimezone(FUSO)
