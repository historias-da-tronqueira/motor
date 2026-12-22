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
- Story no Instagram: o mesmo fluxo com media_type=STORIES e sem legenda; repete o vídeo do Reel recém-publicado.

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


PARTE_MAX = 25 * 1024 * 1024   # teto por pedido na transferência em partes (o envio inteiro de 112 MB deu 413)


def video_facebook(arquivo, titulo: str, descricao: str, cfg: dict | None = None, http=None,
                   agendar_em: int | None = None) -> str:
    """Vídeo na Página. agendar_em (epoch UTC, de 10 min a 29 dias à frente) deixa o post agendado em vez de público.

    Envio em partes da Video API da Página (upload_phase start, transfer, finish), com o token de Página.
    21/12/2026: o envio retomável do app (`/{app}/uploads`) foi recusado com 1363019 (pede token de usuário) e o
    envio inteiro pelo campo `source` deu HTTP 413 com o longo de 112 MB."""
    cfg, http = cfg or _cfg_pagina(), _http(http)
    tk, url = cfg['META_PAGE_TOKEN'], f"{GRAPH_VIDEO}/{cfg['META_PAGE_ID']}/videos"
    arquivo = Path(arquivo)
    tamanho = arquivo.stat().st_size
    ini = _json(http.post(url, timeout=60, data={'access_token': tk, 'upload_phase': 'start',
                                                  'file_size': str(tamanho)}))
    sessao, video = ini['upload_session_id'], ini['video_id']
    comeco, fim = int(ini['start_offset']), int(ini['end_offset'])
    with open(arquivo, 'rb') as f:
        while comeco < fim:
            f.seek(comeco)
            parte = f.read(min(fim - comeco, PARTE_MAX))
            r = _json(http.post(url, timeout=600, data={'access_token': tk, 'upload_phase': 'transfer',
                                                         'upload_session_id': sessao, 'start_offset': str(comeco)},
                                files={'video_file_chunk': (arquivo.name, parte, 'application/octet-stream')}))
            comeco, fim = int(r['start_offset']), int(r['end_offset'])
    _json(http.post(url, timeout=120, data={'access_token': tk, 'upload_phase': 'finish', 'upload_session_id': sessao,
                                             'title': titulo, 'description': descricao,
                                             **({'published': 'false', 'scheduled_publish_time': str(int(agendar_em))}
                                                if agendar_em else {})}))
    return str(video)


ACEITA_LINK = True      # reel_instagram e story_instagram sabem usar o link quando o envio dos bytes falha


def _container_instagram(arquivo, campos: dict, cfg: dict, http, espera, tentativas: int, link=None) -> str:
    """Container pronto para publicar. Primeiro pelos bytes; se o envio falhar e houver `link` (função que devolve uma
    URL assinada do mesmo arquivo), a Meta busca o vídeo. Em 21/12/2026 o rupload recusou o primeiro Reel real com
    ProcessingFailedError. Nada foi publicado até aqui: o container que falhou expira sozinho."""
    try:
        return _container_por_bytes(arquivo, campos, cfg, http, espera, tentativas)
    except ErroMeta as e:
        if link is None:
            raise
        try:
            cont = _json(http.post(f"{GRAPH}/{cfg['META_IG_ID']}/media", timeout=60, data={
                **campos, 'video_url': link(), 'access_token': cfg['META_PAGE_TOKEN']}))['id']
            return _esperar_container(cont, cfg, http, espera, tentativas)
        except ErroMeta as e2:
            raise ErroMeta(f'envio direto: {str(e)[:300]} | por link: {str(e2)[:400]}') from e2


def _container_por_bytes(arquivo, campos: dict, cfg: dict, http, espera, tentativas: int) -> str:
    tk, ig = cfg['META_PAGE_TOKEN'], cfg['META_IG_ID']
    cont = _json(http.post(f'{GRAPH}/{ig}/media', timeout=60,
                           data={**campos, 'upload_type': 'resumable', 'access_token': tk}))['id']
    dados = Path(arquivo).read_bytes()
    _json(http.post(f'{RUPLOAD}/ig-api-upload/{V}/{cont}', data=dados, timeout=600,
                    headers={'Authorization': f'OAuth {tk}', 'offset': '0', 'file_size': str(len(dados))}))
    return _esperar_container(cont, cfg, http, espera, tentativas)


def _esperar_container(cont: str, cfg: dict, http, espera, tentativas: int) -> str:
    tk = cfg['META_PAGE_TOKEN']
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


def _publicar_instagram(cont: str, cfg: dict, http) -> str:
    return _json(http.post(f"{GRAPH}/{cfg['META_IG_ID']}/media_publish", timeout=60,
                           data={'creation_id': cont, 'access_token': cfg['META_PAGE_TOKEN']}))['id']


def preparar_reel_instagram(arquivo, legenda: str, cfg: dict | None = None, http=None, espera=time.sleep,
                   tentativas: int = 20, link=None) -> str:
    cfg, http = cfg or _cfg(), _http(http)
    # is_ai_generated: rótulo "Informações de IA" do próprio Instagram (Content Publishing API, junho/2026). É
    # obrigatório pela diretriz de 29/11 e só pode ser posto na criação do container, nunca depois.
    return _container_instagram(arquivo, {'media_type': 'REELS', 'caption': legenda, 'share_to_feed': 'true',
                                          'is_ai_generated': 'true'}, cfg, http, espera, tentativas, link)


def reel_instagram(arquivo, legenda: str, cfg: dict | None = None, http=None, espera=time.sleep,
                   tentativas: int = 20, link=None) -> str:
    cfg, http = cfg or _cfg(), _http(http)
    return _publicar_instagram(preparar_reel_instagram(arquivo, legenda, cfg, http, espera, tentativas, link), cfg, http)


def story_instagram(arquivo, cfg: dict | None = None, http=None, espera=time.sleep, tentativas: int = 20,
                    link=None) -> str:
    """Repete o vídeo de um Reel já publicado nos stories (pedido do titular, 15/12). Story não tem legenda pela
    API; o rótulo de IA vai no container, como no Reel, pela diretriz de 29/11."""
    cfg, http = cfg or _cfg(), _http(http)
    cont = _container_instagram(arquivo, {'media_type': 'STORIES', 'is_ai_generated': 'true'}, cfg, http, espera,
                                tentativas, link)
    return _publicar_instagram(cont, cfg, http)


def legenda_corte(titulo_corte: str, titulo_episodio: str, hashtags: list | None = None) -> str:
    """Texto curto dos Reels: o gancho do corte, onde está a história inteira, o aviso de IA e as hashtags."""
    partes = [titulo_corte.strip(), '', f'A história completa: "{titulo_episodio.strip()}", na página e no canal '
              'Histórias da Tronqueira.']
    if hashtags:
        partes += ['', ' '.join(hashtags)]
    return '\n'.join(partes)
