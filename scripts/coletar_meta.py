"""Coleta as métricas do Instagram e da Página do Facebook direto na Meta e grava no banco do aprendizado.

Até 21/12/2026 essa coleta dependia de uma tarefa agendada do Claude, que falhou em 20/12 por limite de uso: o
aprendizado ficou sem dado novo das redes desde 18/12. Agora roda no motor, junto das métricas do YouTube, sem sessão
do Claude. Só leitura. Métrica que o token não puder ler fica fora do registro (nunca vira zero).

    coletar_meta.py --banco estado/tronqueira.db [--dias 30] [--dia AAAA-MM-DD]
"""
import argparse
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import aprendizado, meta, windsor  # noqa: E402

BRT = timezone(timedelta(hours=-3))
IG_METRICAS = {'views': 'views', 'reach': 'alcance', 'shares': 'compartilhamentos', 'saved': 'salvamentos',
               'ig_reels_avg_watch_time': 'tempo_medio_s'}
FB_METRICAS = {'blue_reels_play_count': 'views', 'post_impressions_unique': 'alcance',
               'post_video_avg_time_watched': 'tempo_medio_s'}
MAX_PAGINAS = 6


def _data(s: str) -> datetime:
    return datetime.strptime(s, '%Y-%m-%dT%H:%M:%S%z')


def _paginas(http, url: str, params: dict, desde: datetime, campo: str) -> list:
    """Itens publicados desde `desde` (a Meta devolve do mais novo ao mais antigo)."""
    itens = []
    for _ in range(MAX_PAGINAS):
        r = meta._json(http.get(url, params=params, timeout=60))
        for i in r.get('data', []):
            if _data(i[campo]) < desde:
                return itens
            itens.append(i)
        depois = ((r.get('paging') or {}).get('cursors') or {}).get('after')
        if not depois or not (r.get('paging') or {}).get('next'):
            break
        params = {**params, 'after': depois}
    return itens


def _insights(http, url: str, metricas: dict, tk: str, erros: list) -> dict:
    """Uma métrica recusada derruba a chamada inteira na Meta: tenta todas juntas e, se falhar, uma a uma."""
    def ler(nomes):
        r = meta._json(http.get(url, params={'metric': ','.join(nomes), 'access_token': tk}, timeout=60))
        fora = {}
        for m in r.get('data', []):
            v = (m.get('values') or [{}])[0].get('value')
            if m.get('name') in metricas and isinstance(v, (int, float)):
                campo = metricas[m['name']]
                fora[campo] = round(v / 1000, 2) if campo == 'tempo_medio_s' else v
        return fora
    try:
        return ler(list(metricas))
    except meta.ErroMeta:
        junto = {}
        for nome in metricas:
            try:
                junto.update(ler([nome]))
            except meta.ErroMeta as e:
                erros.append(f'{nome}: {str(e)[:160]}')
        return junto


def _sem_vazio(d: dict) -> dict:
    return {k: v for k, v in d.items() if v is not None}


def instagram(cfg: dict, http, desde: datetime, erros: list) -> list:
    tk = cfg['META_PAGE_TOKEN']
    midias = _paginas(http, f"{meta.GRAPH}/{cfg['META_IG_ID']}/media",
                      {'fields': 'id,caption,media_product_type,timestamp,like_count,comments_count', 'limit': 50,
                       'access_token': tk}, desde, 'timestamp')
    fora = []
    for m in midias:
        if m.get('media_product_type') != 'REELS':
            continue
        fora.append(_sem_vazio({'plataforma': 'instagram', 'post_id': m['id'], 'publicado_em': m['timestamp'],
                                'texto': (m.get('caption') or '')[:200], 'formato': 'reel',
                                'curtidas': m.get('like_count'), 'comentarios': m.get('comments_count'),
                                **_insights(http, f"{meta.GRAPH}/{m['id']}/insights", IG_METRICAS, tk, erros)}))
    return fora


def facebook(cfg: dict, http, desde: datetime, erros: list) -> list:
    tk = cfg['META_PAGE_TOKEN']
    reels = _paginas(http, f"{meta.GRAPH}/{cfg['META_PAGE_ID']}/video_reels",
                     {'fields': 'id,description,created_time,post_id,views,likes.summary(true).limit(0)', 'limit': 50,
                      'access_token': tk}, desde, 'created_time')
    fora = []
    for r in reels:
        # o mesmo id que a coleta antiga usava (<página>_<post>): a série do post continua numa linha só
        pid = str(r.get('post_id') or r['id'])
        if r.get('post_id') and '_' not in pid:
            pid = f"{cfg['META_PAGE_ID']}_{pid}"
        # `views` e curtidas vêm no próprio vídeo, sem a permissão de métricas (visto em 01/01/2027); alcance não vem
        texto = r.get('description') or ''
        fora.append(_sem_vazio({'plataforma': 'facebook', 'post_id': pid, 'publicado_em': r['created_time'],
                                'texto': texto[:200], 'formato': 'longo' if 'Capítulos' in texto else 'reel',
                                'views': r.get('views'),
                                'curtidas': ((r.get('likes') or {}).get('summary') or {}).get('total_count'),
                                **_insights(http, f"{meta.GRAPH}/{r['id']}/video_insights", FB_METRICAS, tk, erros)}))
    return fora


def pelo_windsor(rede: str, chave: str, http, dias: int) -> list:
    """Reserva de leitura: o token de publicação da Meta não tem as permissões de métricas (visto em 21/12/2026)."""
    if rede == 'instagram':
        campos = {'media_id': 'post_id', 'timestamp': 'publicado_em', 'media_caption': 'texto', 'media_views': 'views',
                  'media_reach': 'alcance', 'media_like_count': 'curtidas', 'media_comments_count': 'comentarios',
                  'media_shares': 'compartilhamentos', 'media_saved': 'salvamentos',
                  'media_reel_avg_watch_time': 'tempo_medio_s'}
        conector, conta = 'instagram', windsor.CONTA_IG
    else:
        campos = {'post_id': 'post_id', 'post_created_time': 'publicado_em', 'post_message': 'texto',
                  'post_impressions': 'impressoes', 'post_reactions_total': 'curtidas'}
        conector, conta = 'facebook_organic', windsor.CONTA_FB
    fora = []
    for l in windsor.ler(conector, conta, list(campos), dias, chave, http):
        r = {destino: l.get(origem) for origem, destino in campos.items()}
        if not r['post_id']:
            continue
        r['texto'] = (r['texto'] or '')[:200]
        if r.get('tempo_medio_s') is not None:
            r['tempo_medio_s'] = round(r['tempo_medio_s'] / 1000, 2)
        # o longo na Página traz os capítulos na descrição; o Reel, não
        r['formato'] = 'longo' if 'Capítulos' in (l.get('post_message') or '') else 'reel'
        fora.append(_sem_vazio({'plataforma': rede, **r}))
    return fora


def coletar(con, cfg: dict, http, agora: datetime, dias: int = 30, dia: str = '',
            chave_windsor: str = '') -> dict:
    desde, erros, rel = agora - timedelta(days=dias), [], {}
    registros = []
    for nome, f in (('instagram', instagram), ('facebook', facebook)):
        try:
            r = f(cfg, http, desde, erros)
        except meta.ErroMeta as e:          # uma rede recusada não derruba a outra
            erros.append(f'{nome}: {str(e)[:200]}')
            r = []
        # só curtidas não medem alcance, e a fotografia incompleta apagaria uma melhor do mesmo dia
        medidos = lambda itens: [x for x in itens if x.get('views') is not None or x.get('impressoes') is not None]
        r, via = medidos(r), 'meta'
        if not r and chave_windsor:
            try:
                r, via = medidos(pelo_windsor(nome, chave_windsor, http, dias)), 'windsor'
            except windsor.ErroWindsor as e:
                erros.append(f'{nome} pelo Windsor: {str(e)[:200]}')
        rel[nome] = {'posts': len(r), 'via': via if r else 'nenhuma'}
        registros += r
    aprendizado.importar(con, registros, dia or agora.astimezone(BRT).date().isoformat())
    # um motivo por métrica: a mensagem da Meta traz um id de rastreio diferente em cada chamada
    return {**rel, 'recusas': sorted({e.split(', \'fbtrace_id')[0] for e in erros})[:8]}


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--banco', required=True)
    a.add_argument('--dias', type=int, default=30)
    a.add_argument('--dia', default='')
    args = a.parse_args()
    cfg = {k: os.environ.get(k, '') for k in ('META_PAGE_TOKEN', 'META_PAGE_ID', 'META_IG_ID')}
    if not all(cfg.values()):
        print('coleta da Meta sem credenciais: nada lido')
        return 1
    rel = coletar(sqlite3.connect(args.banco), cfg, meta._http(None), datetime.now(timezone.utc), args.dias, args.dia,
                  os.environ.get('WINDSOR_API_KEY', ''))
    texto = str(rel)
    print(texto.replace(cfg['META_PAGE_TOKEN'], '***'))
    return 0 if rel['instagram']['posts'] or rel['facebook']['posts'] else 1


if __name__ == '__main__':
    sys.exit(main())
