"""Raio-X do canal: leitura única e completa do YouTube Analytics e da Meta, só consulta.

As fotografias D+1/D+7/D+28 dizem quanto cada vídeo fez; não dizem de onde veio, em que dia, nem o que o público
procurava. Este relatório responde isso para uma decisão grande (revisão mensal, portão G2). Não publica, não altera
vídeo, não grava no banco. O resultado vai para uma issue do repositório dos dados; o log público só diz quantas
consultas responderam. Consulta recusada vira "erro" no relatório: nunca vira zero."""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tronqueira import youtube  # noqa: E402

INICIO = '2026-11-27'
BASE = 'views,engagedViews,estimatedMinutesWatched,averageViewPercentage'


def consultas(hoje: date, longos: list) -> dict:
    """Nome → parâmetros do Analytics. `longos`: ids dos vídeos longos que merecem leitura individual."""
    fim = hoje.isoformat()
    c = {'dia_tipo': {'dimensions': 'day,creatorContentType', 'metrics': 'views,engagedViews,estimatedMinutesWatched'},
         'dia': {'dimensions': 'day', 'metrics': 'views,estimatedMinutesWatched,subscribersGained,subscribersLost,likes,comments,shares'},
         'tipo': {'dimensions': 'creatorContentType', 'metrics': BASE},
         'pais': {'dimensions': 'country', 'metrics': BASE, 'sort': '-views', 'maxResults': 10},
         'aparelho': {'dimensions': 'deviceType', 'metrics': 'views,estimatedMinutesWatched'},
         'inscrito': {'dimensions': 'subscribedStatus', 'metrics': 'views,estimatedMinutesWatched'},
         'idade': {'dimensions': 'ageGroup', 'metrics': 'viewerPercentage'},
         'genero': {'dimensions': 'gender', 'metrics': 'viewerPercentage'},
         'videos': {'dimensions': 'video', 'metrics': BASE + ',averageViewDuration,subscribersGained,likes,comments,shares',
                    'sort': '-estimatedMinutesWatched', 'maxResults': 100}}
    cortes = [INICIO, '2026-12-16', (hoje - timedelta(days=7)).isoformat()]
    fins = ['2026-12-15', (hoje - timedelta(days=8)).isoformat(), fim]
    for de, ate in zip(cortes, fins):
        for tipo in ('shorts', 'videoOnDemand'):
            c[f'origem_{tipo}_{de}'] = {'dimensions': 'insightTrafficSourceType', 'metrics': 'views,estimatedMinutesWatched',
                                        'filters': f'creatorContentType=={tipo}', 'startDate': de, 'endDate': ate, 'sort': '-views'}
    for origem in ('YT_SEARCH', 'RELATED_VIDEO', 'EXT_URL'):
        c[f'detalhe_{origem}'] = {'dimensions': 'insightTrafficSourceDetail', 'metrics': 'views,estimatedMinutesWatched',
                                  'filters': f'insightTrafficSourceType=={origem}', 'sort': '-views', 'maxResults': 25}
    for v in longos:
        c[f'{v}_origem'] = {'dimensions': 'insightTrafficSourceType', 'metrics': 'views,estimatedMinutesWatched',
                            'filters': f'video=={v}', 'sort': '-views'}
        c[f'{v}_dia'] = {'dimensions': 'day', 'metrics': 'views,estimatedMinutesWatched', 'filters': f'video=={v}'}
        c[f'{v}_retencao'] = {'dimensions': 'elapsedVideoTimeRatio', 'metrics': 'audienceWatchRatio', 'filters': f'video=={v}'}
        c[f'{v}_relacionados'] = {'dimensions': 'insightTrafficSourceDetail', 'metrics': 'views', 'sort': '-views',
                                  'filters': f'video=={v};insightTrafficSourceType==RELATED_VIDEO', 'maxResults': 10}
    for p in c.values():
        p.setdefault('startDate', INICIO)
        p.setdefault('endDate', fim)
        p['ids'] = 'channel==MINE'
    return c


def motivo(e: Exception) -> str:
    """Só o código e a mensagem da API: o endereço da consulta à Meta leva o token e não pode ir para relatório."""
    if isinstance(e, urllib.error.HTTPError):
        try:
            m = json.loads(e.read().decode()).get('error', {}).get('message', '')
        except Exception:   # noqa: BLE001
            m = ''
        return f'HTTP {e.code} {m}'[:160]
    return type(e).__name__


def ler(tk, perguntas: dict, get=youtube.get) -> dict:
    saida = {}
    for nome, p in perguntas.items():
        try:
            saida[nome] = get(youtube.ANALYTICS, p, tk).get('rows') or []
        except Exception as e:   # noqa: BLE001
            saida[nome] = {'erro': motivo(e)}
    return saida


def _graph(caminho: str, campos: str, token: str, **mais) -> dict:
    from tronqueira.meta import GRAPH
    url = f'{GRAPH}/{caminho}?' + urllib.parse.urlencode({'fields': campos, **mais})
    req = urllib.request.Request(url, headers={'Authorization': f'Bearer {token}'})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def meta(env=os.environ, graph=_graph) -> dict:
    tk, pagina, ig = (env.get(k) for k in ('META_PAGE_TOKEN', 'META_PAGE_ID', 'META_IG_ID'))
    if not (tk and pagina and ig):
        return {'erro': 'sem credencial da Meta'}
    pedidos = {'pagina': (pagina, 'name,followers_count,fan_count', {}),
               'instagram': (ig, 'username,followers_count,media_count', {}),
               'ig_midias': (f'{ig}/media', 'id,timestamp,media_product_type,caption,like_count,comments_count', {'limit': 100}),
               'fb_videos': (f'{pagina}/videos', 'id,created_time,title,length,views,post_views,likes.summary(true).limit(0),comments.summary(true).limit(0)', {'limit': 50}),
               'fb_reels': (f'{pagina}/video_reels', 'id,created_time,description,length,views,post_views,likes.summary(true).limit(0)', {'limit': 100})}
    saida = {}
    for nome, (caminho, campos, mais) in pedidos.items():
        try:
            d = graph(caminho, campos, tk, **mais)
            saida[nome] = d.get('data', d)
        except Exception as e:   # noqa: BLE001
            saida[nome] = {'erro': motivo(e)}
    saida['fb_origem'] = origem_facebook(saida, tk, graph)
    return saida


def origem_facebook(saida: dict, tk: str, graph) -> list:
    """Qual aplicativo publicou cada vídeo recente da Página e se ele está público. Post publicado por aplicativo em
    modo de desenvolvimento só aparece para quem tem função nele, e a Meta devolve esse post como qualquer outro."""
    fora = []
    videos = saida.get('fb_reels') if isinstance(saida.get('fb_reels'), list) else []
    for v in sorted(videos, key=lambda x: x.get('created_time', ''), reverse=True)[:45]:
        item = {'id': v['id'], 'em': v.get('created_time', '')[:16], 'views': v.get('views')}
        try:
            d = graph(v['id'], 'post_id,published,status,privacy,permalink_url', tk)
            item.update({k: d.get(k) for k in ('published', 'permalink_url')})
            item['estado'] = (d.get('status') or {}).get('video_status')
            item['privacidade'] = (d.get('privacy') or {}).get('value')
            if d.get('post_id'):
                pid = str(d['post_id'])
                pid = pid if '_' in pid else f"{saida['pagina'].get('id')}_{pid}"
                p = graph(pid, 'application,is_published,is_hidden,privacy', tk)
                item['aplicativo'] = (p.get('application') or {}).get('name')
                item['post_publicado'], item['oculto'] = p.get('is_published'), p.get('is_hidden')
        except Exception as e:   # noqa: BLE001
            item['erro'] = motivo(e)
        fora.append(item)
    return fora


def comentarios_facebook(env=os.environ, graph=_graph) -> dict:
    """Comentários da Página, só leitura: quantos há em cada post e vídeo, o texto dos que existem e as permissões do
    token. O que a API recusar aparece com o motivo, para não virar "nenhum comentário"."""
    tk, pagina = env.get('META_PAGE_TOKEN'), env.get('META_PAGE_ID')
    if not (tk and pagina):
        return {'erro': 'sem credencial da Meta'}
    saida, itens = {'listas': {}, 'itens': []}, {}
    try:
        saida['permissoes'] = (graph('debug_token', '', tk, input_token=tk).get('data') or {}).get('scopes')
    except Exception as e:   # noqa: BLE001
        saida['permissoes'] = {'erro': motivo(e)}
    resumo = 'comments.summary(true).filter(stream).limit(0)'
    for nome, campos in (('posts', f'id,created_time,message,permalink_url,{resumo}'),
                         ('video_reels', f'id,created_time,description,permalink_url,{resumo}'),
                         ('videos', f'id,created_time,description,permalink_url,{resumo}')):
        lidos, mais = 0, {'limit': 50}
        try:
            for _ in range(20):
                d = graph(f'{pagina}/{nome}', campos, tk, **mais)
                for x in d.get('data', []):
                    lidos += 1
                    itens.setdefault(x['id'], dict(x, lista=nome))
                depois = (d.get('paging', {}).get('cursors') or {}).get('after')
                if not (depois and d.get('data') and d['paging'].get('next')):
                    break
                mais['after'] = depois
            saida['listas'][nome] = lidos
        except Exception as e:   # noqa: BLE001
            saida['listas'][nome] = {'lidos': lidos, 'erro': motivo(e)}
    for x in itens.values():
        r = x.pop('comments', None) or {}
        x['total'] = (r.get('summary') or {}).get('total_count')
        if x['total']:
            try:
                x['comentarios'] = graph(f"{x['id']}/comments", 'id,message,from,created_time,is_hidden,parent', tk,
                                         filter='stream', order='chronological', limit=100).get('data', [])
            except Exception as e:   # noqa: BLE001
                x['comentarios'] = {'erro': motivo(e)}
        saida['itens'].append(x)
    return saida


def coletaneas(tk: str, get=youtube.get, caminho: Path = Path(__file__).resolve().parents[1] / 'docs' / 'maratonas.json') -> list:
    """O que o YouTube guardou de cada maratona e coletânea: horário, processamento, duração e capa."""
    ids = [m['youtube_video_id'] for m in json.loads(caminho.read_text(encoding='utf-8'))]
    r = get(f'{youtube.API}/videos', {'part': 'snippet,status,contentDetails', 'id': ','.join(ids)}, tk)
    return [{'id': v['id'], 'titulo': v['snippet']['title'], 'duracao': v['contentDetails'].get('duration'),
             'estado': v['status'].get('uploadStatus'), 'privacidade': v['status'].get('privacyStatus'),
             'publica_em': v['status'].get('publishAt'), 'sintetico': v['status'].get('containsSyntheticMedia'),
             'capa': 'maxres' in (v['snippet'].get('thumbnails') or {}),
             'descricao': v['snippet'].get('description', '')} for v in r.get('items', [])]


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--comentarios', action='store_true', help='lê só os comentários da Página do Facebook')
    a.add_argument('--so-meta', action='store_true', help='lê só a Meta')
    a.add_argument('--longos', default='', help='ids dos longos para leitura individual, separados por espaço')
    args = a.parse_args()
    hoje = date.today()
    if args.comentarios:
        c = comentarios_facebook()
        print(f"{len(c.get('itens', []))} publicações lidas; {sum(bool(x['total']) for x in c.get('itens', []))} com comentário")
        return gravar({'em': hoje.isoformat(), 'comentarios_facebook': c}, f'Comentários do Facebook {hoje.isoformat()}')
    dados = {'em': hoje.isoformat(), 'meta': meta(),
             'youtube': {} if args.so_meta else ler(youtube.token_do_canal(), consultas(hoje, args.longos.split()))}
    try:
        dados['coletaneas'] = coletaneas(youtube.token_do_canal())
    except Exception as e:   # noqa: BLE001
        dados['coletaneas'] = {'erro': motivo(e)}
    falhas = [n for g in ('youtube', 'meta') for n, v in dados[g].items() if isinstance(v, dict) and 'erro' in v]
    total = len(dados['youtube']) + len(dados['meta'])
    print(f'{total - len(falhas)} de {total} consultas responderam; sem resposta: {", ".join(falhas) or "nenhuma"}')
    gravar(dados, f"Raio-X {'da Meta ' if args.so_meta else ''}{hoje.isoformat()}")


def gravar(dados: dict, titulo: str):
    """Grava numa issue do repositório dos dados, que é privado. Nada do conteúdo vai para o log da execução."""
    from tronqueira.config import repo_dados
    texto = json.dumps(dados, ensure_ascii=False, separators=(',', ':'))
    partes = [texto[i:i + 60000] for i in range(0, len(texto), 60000)]     # limite do GitHub: 65.536 por corpo

    def gh(*args_gh, corpo):
        with tempfile.NamedTemporaryFile('w', suffix='.md', encoding='utf-8') as f:
            f.write(corpo)
            f.flush()
            return subprocess.run(['gh', *args_gh, '-R', repo_dados(), '--body-file', f.name], check=True,
                                  capture_output=True, text=True).stdout.strip()
    url = gh('issue', 'create', '--title', f'{titulo} (dados brutos, {len(partes)} partes)', corpo=partes[0])
    for p in partes[1:]:
        gh('issue', 'comment', url.rsplit('/', 1)[-1], corpo=p)
    print('gravado na issue do repositório dos dados')


if __name__ == '__main__':
    main()
