"""Publicação na página do Facebook e no Instagram pela API oficial da Meta (Graph API), sem agendador de terceiros.

Decisão de 16/11/2026 (plano de negócio no estudo de mercado): o mesmo episódio vai inteiro para a página do
Facebook, e os cortes vão como Reels no Facebook e no Instagram. A API do Instagram não agenda; quem agenda é o
workflow `publicar_redes`, que roda de hora em hora e publica o que já venceu no calendário.

Fluxos (documentação da Meta, conferida em 16/11/2026):
- Reel na página: POST /{page}/video_reels upload_phase=start -> video_id; POST rupload.facebook.com/video-upload/
  {v}/{video_id} com os bytes (headers Authorization: OAuth, offset, file_size); POST /{page}/video_reels
  upload_phase=finish video_state=PUBLISHED description. Reel de 3 a 90 s, 9:16.
- Vídeo longo na página: POST /{app}/uploads (file_name, file_length, file_type) -> upload:<sessão>; POST
  /upload:<sessão> com os bytes (header file_offset) -> handle h; POST graph-video.facebook.com/{v}/{page}/videos
  com title, description e fbuploader_video_file_chunk=h.
- Reel no Instagram: POST /{ig}/media media_type=REELS upload_type=resumable caption -> container; POST
  rupload.facebook.com/ig-api-upload/{v}/{container} com os bytes; GET status_code até FINISHED; POST
  /{ig}/media_publish creation_id. Container não publicado em 24 h expira.

Credenciais nos secrets do GitHub: META_PAGE_TOKEN (token de página de longa duração), META_PAGE_ID, META_IG_ID,
META_APP_ID. Permissões: pages_show_list, pages_read_engagement, pages_manage_posts, instagram_basic,
instagram_content_publish."""
import os
import time
from pathlib import Path

V = 'v25.0'
GRAPH = f'https://graph.facebook.com/{V}'
GRAPH_VIDEO = f'https://graph-video.facebook.com/{V}'
RUPLOAD = 'https://rupload.facebook.com'


class ErroMeta(Exception):
    pass


def _cfg() -> dict:
    return {k: os.environ[k] for k in ('META_PAGE_TOKEN', 'META_PAGE_ID', 'META_IG_ID', 'META_APP_ID')}


def _cfg_pagina() -> dict:
    """Só o que a Página usa. O longo na Página não depende do Instagram: exigir META_IG_ID aqui derrubou o
    Facebook de todos os longos de 14 a 20/12 (KeyError no publicar_longo.yml, que não passava esse secret)."""
    return {k: os.environ[k] for k in ('META_PAGE_TOKEN', 'META_PAGE_ID', 'META_APP_ID')}


def _http(http):
    if http is not None:
        return http
    import requests
    return requests


def _json(r):
    try:
        corpo = r.json()
    except ValueError:
        corpo = {'texto': r.text[:500]}
    if r.status_code >= 400 or (isinstance(corpo, dict) and 'error' in corpo):
        raise ErroMeta(f'HTTP {r.status_code}: {str(corpo)[:800]}')
    return corpo


def preparar_reel_facebook(arquivo, descricao: str, cfg: dict | None = None, http=None) -> str:
    cfg, http = cfg or _cfg(), _http(http)
    tk, page = cfg['META_PAGE_TOKEN'], cfg['META_PAGE_ID']
    ini = _json(http.post(f'{GRAPH}/{page}/video_reels', data={'upload_phase': 'start', 'access_token': tk}, timeout=60))
    vid = ini['video_id']
    dados = Path(arquivo).read_bytes()
    _json(http.post(f'{RUPLOAD}/video-upload/{V}/{vid}', data=dados, timeout=600,
                    headers={'Authorization': f'OAuth {tk}', 'offset': '0', 'file_size': str(len(dados)),
                             'Content-Type': 'application/octet-stream'}))
    return vid


def reel_facebook(arquivo, descricao: str, cfg: dict | None = None, http=None) -> str:
    cfg, http = cfg or _cfg(), _http(http)
    vid = preparar_reel_facebook(arquivo, descricao, cfg, http)
    tk, page = cfg['META_PAGE_TOKEN'], cfg['META_PAGE_ID']
    _json(http.post(f'{GRAPH}/{page}/video_reels', timeout=60,
                    data={'upload_phase': 'finish', 'video_id': vid, 'video_state': 'PUBLISHED',
                          'description': descricao, 'access_token': tk}))
    return vid


def video_facebook(arquivo, titulo: str, descricao: str, cfg: dict | None = None, http=None,
                   agendar_em: int | None = None) -> str:
    """Vídeo na Página. agendar_em (epoch UTC, de 10 min a 29 dias à frente) deixa o post agendado em vez de público."""
    cfg, http = cfg or _cfg_pagina(), _http(http)
    tk = cfg['META_PAGE_TOKEN']
    arquivo = Path(arquivo)
    tamanho = arquivo.stat().st_size
    sess = _json(http.post(f"{GRAPH}/{cfg['META_APP_ID']}/uploads", timeout=60,
                           data={'file_name': arquivo.name, 'file_length': str(tamanho), 'file_type': 'video/mp4',
                                 'access_token': tk}))['id']
    with open(arquivo, 'rb') as f:
        h = _json(http.post(f'{GRAPH}/{sess}', data=f, timeout=1800,
                            headers={'Authorization': f'OAuth {tk}', 'file_offset': '0'}))['h']
    r = _json(http.post(f"{GRAPH_VIDEO}/{cfg['META_PAGE_ID']}/videos", timeout=120,
                        data={'access_token': tk, 'title': titulo, 'description': descricao,
                              'fbuploader_video_file_chunk': h,
                              **({'published': 'false', 'scheduled_publish_time': str(int(agendar_em))}
                                 if agendar_em else {})}))
    return r['id']


def preparar_reel_instagram(arquivo, legenda: str, cfg: dict | None = None, http=None, espera=time.sleep,
                   tentativas: int = 20) -> str:
    cfg, http = cfg or _cfg(), _http(http)
    tk, ig = cfg['META_PAGE_TOKEN'], cfg['META_IG_ID']
    cont = _json(http.post(f'{GRAPH}/{ig}/media', timeout=60,
                           data={'media_type': 'REELS', 'upload_type': 'resumable', 'caption': legenda,
                                 'share_to_feed': 'true', 'is_ai_generated': 'true', 'access_token': tk}))['id']
    # is_ai_generated: rótulo "Informações de IA" do próprio Instagram (Content Publishing API, junho/2026). É
    # obrigatório pela diretriz de 29/11 e só pode ser posto na criação do container, nunca depois.
    dados = Path(arquivo).read_bytes()
    _json(http.post(f'{RUPLOAD}/ig-api-upload/{V}/{cont}', data=dados, timeout=600,
                    headers={'Authorization': f'OAuth {tk}', 'offset': '0', 'file_size': str(len(dados))}))
    for _ in range(tentativas):
        st = _json(http.get(f'{GRAPH}/{cont}', params={'fields': 'status_code', 'access_token': tk}, timeout=60))
        if st.get('status_code') == 'FINISHED':
            break
        if st.get('status_code') in ('ERROR', 'EXPIRED'):
            raise ErroMeta(f'container {cont}: {st}')
        espera(30)
    else:
        raise ErroMeta(f'container {cont} não terminou de processar')
    return cont


def reel_instagram(arquivo, legenda: str, cfg: dict | None = None, http=None, espera=time.sleep,
                   tentativas: int = 20) -> str:
    cfg, http = cfg or _cfg(), _http(http)
    cont = preparar_reel_instagram(arquivo, legenda, cfg, http, espera, tentativas)
    tk, ig = cfg['META_PAGE_TOKEN'], cfg['META_IG_ID']
    return _json(http.post(f'{GRAPH}/{ig}/media_publish', timeout=60,
                           data={'creation_id': cont, 'access_token': tk}))['id']


def legenda_corte(titulo_corte: str, titulo_episodio: str, hashtags: list | None = None) -> str:
    """Texto curto dos Reels: o gancho do corte, onde está a história inteira, o aviso de IA e as hashtags."""
    partes = [titulo_corte.strip(), '', f'A história completa: "{titulo_episodio.strip()}", na página e no canal '
              'Histórias da Tronqueira.']
    if hashtags:
        partes += ['', ' '.join(hashtags)]
    return '\n'.join(partes)
