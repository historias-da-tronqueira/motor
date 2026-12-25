"""P9: métricas do canal e relatório semanal.

Os vídeos são descobertos pela lista de envios do próprio canal, e não pelo que o sistema publicou: enquanto a
auditoria não sai, a publicação é manual no Studio.

Cada vídeo recebe três fotografias, em D+1, D+7 e D+28 contados da publicação. Cada fotografia é gravada uma
vez só e nunca é reescrita.

Contrato das datas (versão `CONTRATO`, auditoria S11-02/03/04): o YouTube Analytics conta os dias no horário do
Pacífico. D+n é o período do dia da publicação no Pacífico até esse dia + n, inclusive (n+1 dias do Analytics). A
fotografia só é tirada quando o Analytics já tem dados do último dia do período (`cobertura`), em vez de supor um
atraso fixo; assim um período ainda truncado nunca é congelado. O relatório da semana compara a semana com a anterior e confere os portões de
decisão (docs/CRITERIOS_P9.md).
"""
import json
import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import shorts, youtube

MARCOS = {'D+1': 1, 'D+7': 7, 'D+28': 28}
FUSO_ANALYTICS = 'America/Los_Angeles'
CONTRATO = 'v2'          # v1 (até 04/12/2026): início = data UTC da publicação, fotografia fixa em D+n+2
ATRASO_PADRAO = 2        # só se a consulta de cobertura falhar
SHORT_MAX_S = 180
METRICAS_VIDEO = 'views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,subscribersGained'
METRICAS_ALCANCE = 'videoThumbnailImpressions,videoThumbnailImpressionsClickRate'

SQL = """
CREATE TABLE IF NOT EXISTS metricas_video (
  video_id     TEXT NOT NULL,
  marco        TEXT NOT NULL,          -- D+1, D+7, D+28
  coletado_em  TEXT NOT NULL,
  dados        TEXT NOT NULL,          -- JSON
  PRIMARY KEY (video_id, marco)
);
CREATE TABLE IF NOT EXISTS shorts_chaves (
  video_id     TEXT PRIMARY KEY,
  chave        TEXT NOT NULL           -- tronqueira-ep-NNNN-cN, gravada como tag no envio (shorts.chave_short)
);
CREATE TABLE IF NOT EXISTS videos_canal (
  video_id     TEXT PRIMARY KEY,
  titulo       TEXT,
  publicado_em TEXT,
  duracao_s    INTEGER,
  short        INTEGER
);
"""


def preparar(con):
    con.executescript(SQL)


def _segundos(iso: str) -> int:
    m = re.fullmatch(r'P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?', iso or '')
    if not m:
        return 0
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


def videos_do_canal(tk, get=youtube.get) -> list:
    """Todos os envios públicos ou agendados do canal, com duração (para separar Shorts)."""
    canal = get(f'{youtube.API}/channels', {'part': 'contentDetails', 'mine': 'true'}, tk)['items'][0]
    envios = canal['contentDetails']['relatedPlaylists']['uploads']
    ids, pagina = [], None
    while True:
        p = {'part': 'contentDetails', 'playlistId': envios, 'maxResults': 50}
        if pagina:
            p['pageToken'] = pagina
        r = get(f'{youtube.API}/playlistItems', p, tk)
        ids += [i['contentDetails']['videoId'] for i in r.get('items', [])]
        pagina = r.get('nextPageToken')
        if not pagina:
            break
    out = []
    for k in range(0, len(ids), 50):
        r = get(f'{youtube.API}/videos', {'part': 'snippet,contentDetails,status', 'id': ','.join(ids[k:k + 50])}, tk)
        for v in r.get('items', []):
            if v['status'].get('privacyStatus') != 'public':
                continue
            dur = _segundos(v['contentDetails'].get('duration'))
            out.append({'video_id': v['id'], 'titulo': v['snippet']['title'],
                        'publicado_em': v['snippet']['publishedAt'], 'duracao_s': dur, 'short': dur <= SHORT_MAX_S,
                        'chave': shorts.chave_de_tags(v['snippet'].get('tags'))})
    return out


def _relatorio(tk, get, inicio: str, fim: str, metricas: str, filtros: str | None = None, dimensoes=None) -> dict:
    p = {'ids': 'channel==MINE', 'startDate': inicio, 'endDate': fim, 'metrics': metricas}
    if filtros:
        p['filters'] = filtros
    if dimensoes:
        p['dimensions'] = dimensoes
    return get(youtube.ANALYTICS, p, tk)


def _linha(r: dict, vazio=0) -> dict:
    """Primeira linha do relatório. Sem linhas: `vazio` em cada coluna. Nos totais do canal, sem linhas é zero de fato;
    na fotografia de um vídeo, é dado ainda não disponível e fica nulo, com a marca `sem_linhas` (auditoria S11-01)."""
    cab = [c['name'] for c in r.get('columnHeaders', [])]
    linhas = r.get('rows') or []
    if linhas:
        return dict(zip(cab, linhas[0]))
    d = {c: vazio for c in cab}
    if vazio is None:
        d['sem_linhas'] = True
    return d


def dia_analytics(publicado_em: str) -> date:
    """Dia da publicação no calendário do Analytics (Pacífico), não a data UTC truncada (S11-04).
    Estreia às 19h de Brasília = 22h UTC = 14h do Pacífico, mesmo dia; às 22h de Brasília = 01h UTC do dia seguinte,
    mas ainda 17h do Pacífico do mesmo dia."""
    instante = datetime.fromisoformat(publicado_em.replace('Z', '+00:00'))
    if instante.tzinfo is None:
        instante = instante.replace(tzinfo=timezone.utc)
    return instante.astimezone(ZoneInfo(FUSO_ANALYTICS)).date()


def cobertura(tk, get, hoje: date) -> date | None:
    """Último dia (Pacífico) que o Analytics do canal já tem. None: nenhum dado na última semana."""
    r = _relatorio(tk, get, (hoje - timedelta(days=7)).isoformat(), hoje.isoformat(), 'views', dimensoes='day')
    cab = [c['name'] for c in r.get('columnHeaders', [])]
    i = cab.index('day') if 'day' in cab else 0
    dias = [str(row[i]) for row in (r.get('rows') or [])]
    return date.fromisoformat(max(dias)) if dias else None


def curva_retencao(tk, get, video_id: str, inicio: str, fim: str) -> list:
    """Curva completa [(fração do vídeo, fração do público)] — até 100 pontos (S11-11)."""
    r = _relatorio(tk, get, inicio, fim, 'audienceWatchRatio', f'video=={video_id}', 'elapsedVideoTimeRatio')
    return sorted((float(a), float(b)) for a, b in (r.get('rows') or []))


def ponto_da_curva(pontos: list, duracao_s: int, segundo: int = 30):
    if not duracao_s or not pontos:
        return None
    alvo = min(segundo / duracao_s, 1.0)
    return min(pontos, key=lambda p: abs(p[0] - alvo))[1]


def retencao_em(tk, get, video_id: str, inicio: str, fim: str, duracao_s: int, segundo: int = 30):
    """Fração do público ainda assistindo no segundo dado (curva elapsedVideoTimeRatio x audienceWatchRatio)."""
    if not duracao_s:
        return None
    return ponto_da_curva(curva_retencao(tk, get, video_id, inicio, fim), duracao_s, segundo)


def fotografia(tk, get, video: dict, ate: date, cobertura_ate: date | None = None) -> dict:
    inicio = dia_analytics(video['publicado_em']).isoformat()
    fim = ate.isoformat()
    d = _linha(_relatorio(tk, get, inicio, fim, METRICAS_VIDEO, f"video=={video['video_id']}"), vazio=None)
    try:
        alcance = _linha(_relatorio(tk, get, inicio, fim, METRICAS_ALCANCE, f"video=={video['video_id']}"), vazio=None)
        alcance.pop('sem_linhas', None)
        d.update(alcance)
    except Exception as e:   # noqa: BLE001  (métrica de alcance pode não existir para o canal ainda)
        d['alcance_erro'] = str(e)[:200]
    for extra in ('likes,comments,shares', 'engagedViews'):      # S11-12: separadas, para uma não derrubar a outra
        try:
            e = _linha(_relatorio(tk, get, inicio, fim, extra, f"video=={video['video_id']}"), vazio=None)
            e.pop('sem_linhas', None)
            d.update({k: v for k, v in e.items() if k in extra.split(',')})
        except Exception as ex:   # noqa: BLE001
            d.setdefault('extras_erro', str(ex)[:120])
    if not video['short']:
        try:
            pontos = curva_retencao(tk, get, video['video_id'], inicio, fim)
            d['retencao_30s'] = ponto_da_curva(pontos, video['duracao_s'])
            d['curva_retencao'] = [[round(a, 4), round(b, 4)] for a, b in pontos]
        except Exception as e:   # noqa: BLE001
            d['retencao_erro'] = str(e)[:200]
    # contrato e estado do vídeo no momento da fotografia: o título pode mudar depois e não pode vazar para
    # o dado antigo (S11-22). Registrado no dia da coleta (D+n+atraso), não no instante exato de D+n.
    d['contrato'] = {'versao': CONTRATO, 'fuso': FUSO_ANALYTICS, 'inicio': inicio, 'fim': fim,
                     'cobertura_ate': cobertura_ate.isoformat() if cobertura_ate else None}
    d['no_ar'] = {'titulo': video.get('titulo'), 'duracao_s': video.get('duracao_s')}
    return d


def coletar(con, tk, hoje: date, get=youtube.get) -> list:
    """Grava as fotografias que já venceram e ainda não existem. Devolve [(video_id, marco)] gravados."""
    preparar(con)
    feitas = []
    try:
        ate_onde = cobertura(tk, get, hoje)
    except Exception as e:   # noqa: BLE001  (sem a consulta, volta à regra antiga de atraso fixo)
        print(f'cobertura do Analytics indisponível ({str(e)[:120]}); usando atraso de {ATRASO_PADRAO} dias', flush=True)
        ate_onde = hoje - timedelta(days=ATRASO_PADRAO)
    if ate_onde is None:
        print('Analytics sem dados na última semana: nenhuma fotografia congelada hoje', flush=True)
    for v in videos_do_canal(tk, get):
        con.execute('INSERT OR REPLACE INTO videos_canal VALUES (?,?,?,?,?)',
                    (v['video_id'], v['titulo'], v['publicado_em'], v['duracao_s'], int(v['short'])))
        if v.get('chave'):
            con.execute('INSERT OR REPLACE INTO shorts_chaves VALUES (?,?)', (v['video_id'], v['chave']))
        pub = dia_analytics(v['publicado_em'])
        for marco, dias in MARCOS.items():
            fim = pub + timedelta(days=dias)
            if ate_onde is None or fim > ate_onde:     # período ainda truncado: espera, não congela
                continue
            if con.execute('SELECT 1 FROM metricas_video WHERE video_id=? AND marco=?', (v['video_id'], marco)).fetchone():
                continue
            dados = fotografia(tk, get, v, fim, ate_onde)
            con.execute('INSERT INTO metricas_video VALUES (?,?,?,?)',
                        (v['video_id'], marco, datetime.now(timezone.utc).isoformat(), json.dumps(dados)))
            feitas.append((v['video_id'], marco))
    con.commit()
    return feitas


def canal(tk, get, inicio: date, fim: date) -> dict:
    return _linha(_relatorio(tk, get, inicio.isoformat(), fim.isoformat(),
                             'views,estimatedMinutesWatched,subscribersGained,subscribersLost'))


def horas_365(tk, get, hoje: date) -> float:
    d = canal(tk, get, hoje - timedelta(days=364), hoje)
    return round(float(d.get('estimatedMinutesWatched', 0)) / 60, 1)


# Portões aprovados em 15/11 (docs/CRITERIOS_P9.md)
G1 = {'episodios': 8, 'pct_assistida': 35.0, 'ret_30s': 0.60, 'ctr': 4.0, 'impressoes_min': 1000}
G2 = {'semanas': 8, 'views_video': 2000, 'horas_28d': 100, 'inscritos': 100}
G3 = {'semanas': 13, 'horas_28d': 300, 'crescimento': 0.30, 'piso_crescimento_h': 30}


def _media(xs):
    xs = [float(x) for x in xs if x not in (None, '')]
    return sum(xs) / len(xs) if xs else None


def _num(x):
    return '—' if x in (None, '') else x


def portoes(con, tk, get, fim: date, inscritos: int) -> list:
    """Linhas de texto com o estado de cada portão. Só avalia o que já tem dado; o resto fica 'aguardando'."""
    longos = [json.loads(r[0]) for r in con.execute(
        """SELECT m.dados FROM metricas_video m JOIN videos_canal v USING (video_id)
           WHERE v.short = 0 AND m.marco = 'D+7' ORDER BY v.publicado_em""")]
    primeiro = con.execute('SELECT MIN(publicado_em) FROM videos_canal').fetchone()[0]
    if not primeiro:
        return ['- Nenhum vídeo publicado ainda: portões aguardando.']
    semanas = (fim - datetime.fromisoformat(primeiro.replace('Z', '+00:00')).date()).days / 7
    out = []
    if len(longos) < G1['episodios']:
        out.append(f"- **G1** (formato): aguardando — {len(longos)} de {G1['episodios']} episódios com D+7.")
    else:
        a = longos[:G1['episodios']]
        pct, ret = _media(d.get('averageViewPercentage') for d in a), _media(d.get('retencao_30s') for d in a)
        com_imp = [d for d in a if float(d.get('videoThumbnailImpressions') or 0) >= G1['impressoes_min']]
        ctr = _media(d.get('videoThumbnailImpressionsClickRate') for d in com_imp)
        itens = [('% assistida', pct, G1['pct_assistida'], f'{pct:.1f}%' if pct is not None else '—'),
                 ('retenção 30 s', ret, G1['ret_30s'], f'{100 * ret:.0f}%' if ret is not None else '—'),
                 ('CTR', ctr, G1['ctr'], f'{ctr:.1f}%' if ctr is not None else 'sem impressões suficientes')]
        partes = [f"{n} {txt} {'✅' if v is not None and v >= meta else ('⏳' if v is None else '❌')}" for n, v, meta, txt in itens]
        falhou = any(v is not None and v < meta for _, v, meta, _ in itens)
        faltam = [n for n, v, _, _ in itens if v is None]
        # Métrica ausente não aprova (auditoria S11-06): sem falha e com lacuna, o portão aguarda.
        veredito = ('corrigir gancho/miniatura antes dos próximos 4' if falhou else
                    f"aguardando dados de {', '.join(faltam)}" if faltam else 'passa')
        out.append(f"- **G1** (formato): {' · '.join(partes)} → {veredito}.")
    h28 = float(canal(tk, get, fim - timedelta(days=27), fim).get('estimatedMinutesWatched', 0)) / 60
    if semanas < G2['semanas']:
        out.append(f"- **G2** (tração): aguardando — semana {semanas:.0f} de {G2['semanas']}.")
    else:
        # Só longos: um Short viral não diz se o formato longo tem tração (auditoria S15-03).
        maior = max([int(json.loads(r[0]).get('views') or 0) for r in con.execute(
            """SELECT m.dados FROM metricas_video m JOIN videos_canal v USING (video_id)
               WHERE m.marco = 'D+28' AND v.short = 0""")] or [0])
        ok = maior >= G2['views_video'] or h28 >= G2['horas_28d'] or inscritos >= G2['inscritos']
        out.append(f"- **G2** (tração): maior longo {maior} views em D+28, {h28:.0f} h em 28 dias, {inscritos} inscritos → "
                   f"{'passa' if ok else 'rever tema, formato e teto com o titular (os 2 Shorts por dia continuam)'}.")
    if semanas < G3['semanas']:
        out.append(f"- **G3** (continuar pagando): aguardando — semana {semanas:.0f} de {G3['semanas']}. "
                   f"Hoje: {h28:.0f} h em 28 dias (meta {G3['horas_28d']}).")
    else:
        h_ant = float(canal(tk, get, fim - timedelta(days=55), fim - timedelta(days=28)).get('estimatedMinutesWatched', 0)) / 60
        h_ant2 = float(canal(tk, get, fim - timedelta(days=83), fim - timedelta(days=56)).get('estimatedMinutesWatched', 0)) / 60
        cresce = (h_ant2 >= G3['piso_crescimento_h'] and h_ant >= h_ant2 * (1 + G3['crescimento'])
                  and h28 >= h_ant * (1 + G3['crescimento']))   # piso: auditoria S15-07
        ok = h28 >= G3['horas_28d'] or cresce
        out.append(f"- **G3** (continuar pagando): {h28:.0f} h em 28 dias (janelas anteriores {h_ant:.0f} e {h_ant2:.0f}) → "
                   f"{'continua no teto de R$ 160/mês' if ok else 'decidir com o titular se para a produção paga (o canal fica no ar)'}.")
    return out


def _pct(x, fracao=False):
    """averageViewPercentage e a taxa de cliques vêm em pontos percentuais; audienceWatchRatio vem em fração."""
    if x in (None, ''):
        return '—'
    return f'{100 * float(x):.0f}%' if fracao else f'{float(x):.1f}%'


def relatorio_semanal(con, tk, hoje: date, get=youtube.get, gasto_centavos: int | None = None) -> str:
    preparar(con)
    fim = hoje - timedelta(days=2)                 # atraso do Analytics
    s1, s0 = canal(tk, get, fim - timedelta(days=6), fim), canal(tk, get, fim - timedelta(days=13), fim - timedelta(days=7))
    h365 = horas_365(tk, get, fim)
    inscritos = youtube.meu_canal(tk).get('statistics', {}).get('subscriberCount', '?')

    def var(k):
        a, b = float(s1.get(k, 0)), float(s0.get(k, 0))
        return f"{a:.0f} ({'+' if a >= b else ''}{a - b:.0f})"
    L = [f'# Relatório semanal — {fim.isoformat()}', '',
         '| Canal | Últimos 7 dias (variação) |', '|---|---|',
         f"| Visualizações | {var('views')} |",
         f"| Horas assistidas | {float(s1.get('estimatedMinutesWatched', 0)) / 60:.1f} "
         f"({float(s1.get('estimatedMinutesWatched', 0)) / 60 - float(s0.get('estimatedMinutesWatched', 0)) / 60:+.1f}) |",
         f"| Inscritos ganhos − perdidos | {float(s1.get('subscribersGained', 0)) - float(s1.get('subscribersLost', 0)):.0f} |",
         f'| Inscritos totais | {inscritos} |',
         f'| Horas em 365 dias (estimativa total do Analytics) | {h365:.1f} |']
    if gasto_centavos is not None:
        from .livro_caixa import TETO_MES_CENTAVOS
        reais = lambda c: f'R$ {c / 100:.2f}'.replace('.', ',')
        L.append(f'| Gasto de produção no mês | {reais(gasto_centavos)} de {reais(TETO_MES_CENTAVOS)} |')
    L += ['', 'Para conferir horas públicas válidas, visualizações qualificadas de Shorts e elegibilidade, consulte a aba **Ganhos** do YouTube Studio.']
    L += ['', '## Vídeos', '',
          '| Vídeo | Tipo | Marco | Views | % assistida | Ret. 30 s | CTR | Inscritos |', '|---|---|---|---|---|---|---|---|']
    for vid, titulo, short in con.execute('SELECT video_id, titulo, short FROM videos_canal ORDER BY publicado_em DESC'):
        for marco in MARCOS:
            r = con.execute('SELECT dados FROM metricas_video WHERE video_id=? AND marco=?', (vid, marco)).fetchone()
            if not r:
                continue
            d = json.loads(r[0])
            L.append(f"| {titulo[:40]} | {'Short' if short else 'Longo'} | {marco} | {_num(d.get('views'))} | "
                     f"{_pct(d.get('averageViewPercentage'))} | {_pct(d.get('retencao_30s'), fracao=True)} | "
                     f"{_pct(d.get('videoThumbnailImpressionsClickRate'))} | {_num(d.get('subscribersGained'))} |")
    try:
        n_insc = int(inscritos)
    except (TypeError, ValueError):
        n_insc = 0
    try:
        from . import custos, metas
        from .livro_caixa import TETO_MES_CENTAVOS as _teto
        L += ['', '## A montagem nova funcionou? (docs/EVOLUCAO_2026-12-22.md)', ''] + metas.resumo(con)
        L += ['', '## Dinheiro', ''] + custos.resumo(con, hoje, _teto)
    except Exception as e:   # noqa: BLE001  (o relatório não cai por causa de um resumo)
        L += ['', f'Metas e custos: resumo indisponível ({str(e)[:120]})']
    L += ['', '## Portões de decisão (docs/CRITERIOS_P9.md)', ''] + portoes(con, tk, get, fim, n_insc)
    try:
        from pathlib import Path
        from . import experimentos
        cal = json.loads((Path(__file__).resolve().parents[1] / 'docs' / 'calendario_lancamento.json').read_text(encoding='utf-8'))
        L += ['', '## Testes (docs/experimentos.json)', ''] + experimentos.resumo_t1(con) + experimentos.resumo_t3(con, cal)
        from . import aprendizado
        L += ['', '## O que os dados dizem (docs/APRENDIZADO.md)', ''] + aprendizado.resumo(con)
    except Exception as e:   # noqa: BLE001  (o relatório não pode cair por causa do resumo dos testes)
        L += ['', f'Testes: resumo indisponível ({str(e)[:120]})']
    return '\n'.join(L) + '\n'
