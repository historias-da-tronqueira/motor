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
- duplicado: o mesmo título saiu (ou vai sair) mais de uma vez na mesma rede no mesmo dia.

O episódio e o corte vêm do registro da distribuição, pelo ID do Metricool, e não do texto do post."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

FUSO = ZoneInfo('America/Sao_Paulo')
ATRASO_TOLERADO = timedelta(minutes=30)
REDES = ('tiktok', 'threads', 'instagram', 'facebook', 'pinterest')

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


def _marcar_duplicados(recibos: list):
    grupos = {}
    for r in recibos:
        if r.get('titulo') and r['agendado_para'] and r['situacao'] != 'falhou':
            grupos.setdefault((r['rede'], r['titulo'], r['agendado_para'][:10]), []).append(r)
    for (rede, _, _), rs in grupos.items():
        if len({r['metricool_id'] for r in rs}) > 1:
            for r in rs[1:]:
                r['duplicado_de'] = rs[0]['metricool_id']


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
        extra = f"mesmo título do post {r['duplicado_de']}" if r.get('duplicado_de') else (r['detalhe'] or r['status'])
        linhas.append(f"PROBLEMA {tipo}: {r['rede']} {quem} às {r['agendado_para']} ({extra})")
    return '\n'.join(linhas) or 'nenhum post no período'


def compactar(posts: list) -> list:
    """Forma enxuta para caber no input do workflow: só o que a conciliação usa."""
    return [{'id': p.get('id'), 'publicationDate': p.get('publicationDate'), 'titulo': titulo_do_post(p.get('text')),
             'providers': [{k: pr.get(k) for k in ('network', 'status', 'id', 'publicUrl', 'detailedStatus')
                            if pr.get(k) is not None} for pr in p.get('providers') or []]} for p in posts]


def agora_utc() -> datetime:
    return datetime.now(timezone.utc).astimezone(FUSO)
