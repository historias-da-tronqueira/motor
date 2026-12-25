"""Acesso ao YouTube (Data API v3 e Analytics API) com o refresh token do canal.

Credenciais só em secrets do GitHub: YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN.
Envio (videos.insert) fica desligado até a auditoria do projeto sair: antes dela todo envio fica privado travado.
"""
import json
import os
import urllib.parse
import urllib.request

TOKEN_URL = 'https://oauth2.googleapis.com/token'
API = 'https://www.googleapis.com/youtube/v3'
ANALYTICS = 'https://youtubeanalytics.googleapis.com/v2/reports'
ENVIO_LIBERADO = True    # 27/11/2026: envio pela API comprovado público (Iansã 4IOwJwPJWqM, oEmbed 200 sem login)


def token() -> str:
    corpo = urllib.parse.urlencode({'client_id': os.environ['YT_CLIENT_ID'],
                                    'client_secret': os.environ['YT_CLIENT_SECRET'],
                                    'refresh_token': os.environ['YT_REFRESH_TOKEN'],
                                    'grant_type': 'refresh_token'}).encode()
    with urllib.request.urlopen(urllib.request.Request(TOKEN_URL, data=corpo), timeout=30) as r:
        return json.load(r)['access_token']


CANAL_ID = 'UCePukwDVZTfDIVCHhbu0Lgg'


class CanalErrado(RuntimeError):
    """O token autenticado não é do canal Histórias da Tronqueira."""


def token_do_canal(get_=None) -> str:
    """Token conferido: só devolve se a conta autenticada for o canal UCePukwDVZTfDIVCHhbu0Lgg. Usado por todo
    script que escreve no canal ou grava dado dele, para nunca publicar nem misturar dados de outra conta
    (auditoria S10-18, S17-25, S11-31, S13-04). Custa 1 unidade de cota."""
    tk = token()
    r = (get_ or get)(f'{API}/channels', {'part': 'id', 'mine': 'true'}, tk)
    ids = [i.get('id') for i in r.get('items') or []]
    if ids != [CANAL_ID]:
        raise CanalErrado(f'o token autenticado é de {ids or "nenhum canal"}, não de {CANAL_ID}; nada foi feito')
    return tk


def get(url: str, params: dict, tk: str) -> dict:
    req = urllib.request.Request(url + '?' + urllib.parse.urlencode(params), headers={'Authorization': f'Bearer {tk}'})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def meu_canal(tk: str) -> dict:
    r = get(f'{API}/channels', {'part': 'snippet,statistics,status', 'mine': 'true'}, tk)
    return (r.get('items') or [{}])[0]


# ---------------- envio (videos.insert, thumbnails.set, captions.insert) ----------------
UPLOAD = 'https://www.googleapis.com/upload/youtube/v3'
PEDACO = 8 * 1024 * 1024


def corpo_do_video(meta: dict, publicar_em: str | None) -> dict:
    """snippet + status de um episódio. publicar_em: ISO 8601 (UTC) para agendar; o vídeo sobe privado e o
    YouTube publica sozinho na hora. Conteúdo sintético declarado e não destinado a crianças, sempre."""
    status = {'privacyStatus': 'private', 'selfDeclaredMadeForKids': False, 'containsSyntheticMedia': True,
              'embeddable': True, 'license': 'youtube'}
    if publicar_em:
        status['publishAt'] = publicar_em
    return {'snippet': {'title': meta['titulo'][:100], 'description': meta['descricao'][:5000],
                        'tags': meta.get('tags') or [], 'categoryId': '22',
                        'defaultLanguage': 'pt-BR', 'defaultAudioLanguage': 'pt-BR'},
            'status': status}


def _recebido(http, sessao: str, tk: str, total: int):
    """Pergunta à sessão o que o YouTube já recebeu: (id, None) se o vídeo entrou, (None, próximo byte) se falta parte."""
    r = http.put(sessao, data=b'', timeout=60, headers={'Authorization': f'Bearer {tk}', 'Content-Range': f'bytes */{total}'})
    if r.status_code in (200, 201):
        return r.json()['id'], None
    if r.status_code != 308:
        r.raise_for_status()
    faixa = r.headers.get('Range')
    return None, int(faixa.split('-')[1]) + 1 if faixa else 0


def enviar_video(tk: str, arquivo, corpo: dict, http=None, dormir=None) -> str:
    """Envio retomável em pedaços de 8 MB. Devolve o id do vídeo. Se a rede cair ou vier 5xx, pergunta à mesma sessão o
    que já chegou e continua dali; nunca abre outra sessão, que criaria um vídeo repetido (S10-07, S17-21)."""
    import time
    import requests
    dormir = dormir or time.sleep
    http = http or requests
    from pathlib import Path
    arquivo = Path(arquivo)
    total = arquivo.stat().st_size
    r = http.post(f'{UPLOAD}/videos', params={'uploadType': 'resumable', 'part': 'snippet,status'},
                  headers={'Authorization': f'Bearer {tk}', 'Content-Type': 'application/json; charset=UTF-8',
                           'X-Upload-Content-Type': 'video/mp4', 'X-Upload-Content-Length': str(total)},
                  data=json.dumps(corpo), timeout=60)
    r.raise_for_status()
    sessao = r.headers['Location']
    inicio, quedas = 0, 0
    with arquivo.open('rb') as f:
        while True:
            f.seek(inicio)
            dados = f.read(PEDACO)
            fim = inicio + len(dados) - 1
            try:
                r = http.put(sessao, data=dados, timeout=300,
                             headers={'Authorization': f'Bearer {tk}', 'Content-Range': f'bytes {inicio}-{fim}/{total}'})
                caiu = r.status_code >= 500
            except (requests.ConnectionError, requests.Timeout):
                caiu = True
            while caiu:
                quedas += 1
                if quedas > 6:
                    raise RuntimeError('envio interrompido 6 vezes; conferir no Studio antes de reenviar')
                dormir(min(60, 5 * 2 ** (quedas - 1)))
                try:
                    pronto, proximo = _recebido(http, sessao, tk, total)
                    caiu = False
                except (requests.ConnectionError, requests.Timeout, requests.HTTPError) as e:
                    if getattr(getattr(e, 'response', None), 'status_code', 500) < 500:
                        raise
                    continue
                if pronto:
                    return pronto
                inicio, r = proximo, None
            if r is None:
                continue
            if r.status_code in (200, 201):
                return r.json()['id']
            if r.status_code != 308:
                r.raise_for_status()
            faixa = r.headers.get('Range')          # 'bytes=0-8388607': o que o YouTube já recebeu
            inicio = int(faixa.split('-')[1]) + 1 if faixa else 0


def enviar_miniatura(tk: str, video_id: str, imagem, http=None) -> None:
    import requests
    http = http or requests
    from pathlib import Path
    r = http.post(f'{UPLOAD}/thumbnails/set', params={'videoId': video_id, 'uploadType': 'media'},
                  headers={'Authorization': f'Bearer {tk}', 'Content-Type': 'image/jpeg'},
                  data=Path(imagem).read_bytes(), timeout=120)
    r.raise_for_status()


def enviar_legenda(tk: str, video_id: str, srt, http=None) -> None:
    import requests
    http = http or requests
    from pathlib import Path
    fronteira = 'tronqueira-legenda'
    meta = json.dumps({'snippet': {'videoId': video_id, 'language': 'pt-BR', 'name': 'Português', 'isDraft': False}})
    corpo = (f'--{fronteira}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n'
             f'--{fronteira}\r\nContent-Type: application/octet-stream\r\n\r\n').encode() + \
        Path(srt).read_bytes() + f'\r\n--{fronteira}--\r\n'.encode()
    r = http.post(f'{UPLOAD}/captions', params={'uploadType': 'multipart', 'part': 'snippet'},
                  headers={'Authorization': f'Bearer {tk}', 'Content-Type': f'multipart/related; boundary={fronteira}'},
                  data=corpo, timeout=120)
    r.raise_for_status()


def garantir_sintetico(tk: str, video_id: str, corpo: dict, http=None) -> bool:
    """Confere se o YouTube guardou containsSyntheticMedia; se não voltar no videos.list, reaplica com
    videos.update (status completo, porque o update substitui a parte inteira). Devolve o que ficou gravado."""
    import requests
    http = http or requests
    def ler():
        r = http.get(f'{API}/videos', params={'part': 'status', 'id': video_id},
                     headers={'Authorization': f'Bearer {tk}'}, timeout=60)
        r.raise_for_status()
        return ((r.json().get('items') or [{}])[0].get('status') or {})
    if ler().get('containsSyntheticMedia') is True:
        return True
    r = http.put(f'{API}/videos', params={'part': 'status'}, timeout=60,
                 headers={'Authorization': f'Bearer {tk}', 'Content-Type': 'application/json'},
                 data=json.dumps({'id': video_id, 'status': corpo['status']}))
    r.raise_for_status()
    return (r.json().get('status') or {}).get('containsSyntheticMedia') is True or ler().get('containsSyntheticMedia') is True


def conferir_agendamento(tk: str, video_id: str, publicar_em: str | None, get_=None) -> list:
    """Diferenças entre o que foi pedido e o que o YouTube guardou (S10-06). Lista vazia = tudo certo."""
    from datetime import datetime, timezone
    itens = (get_ or get)(f'{API}/videos', {'part': 'status', 'id': video_id}, tk).get('items') or []
    if not itens:
        return ['o vídeo não aparece no canal']
    st, erros = itens[0].get('status') or {}, []
    if st.get('uploadStatus') in ('rejected', 'failed', 'deleted'):
        erros.append(f"envio {st['uploadStatus']}: {st.get('rejectionReason') or st.get('failureReason') or 'sem motivo'}")
    if st.get('privacyStatus') == 'public':
        return erros
    hora = lambda x: datetime.fromisoformat(x.replace('Z', '+00:00')) if x else None   # noqa: E731
    if publicar_em and hora(publicar_em) > datetime.now(timezone.utc) and hora(st.get('publishAt')) != hora(publicar_em):
        erros.append(f"estreia pedida para {publicar_em}, gravada como {st.get('publishAt') or 'sem data'}")
    return erros


def publicar_episodio(pasta, publicar_em: str | None = None, tk: str | None = None, http=None) -> dict:
    """Sobe o vídeo longo de uma pasta de episódio (metadados.json, video_1080p.mp4, thumbnail_1.jpg,
    legendas.srt). Recusa enquanto o projeto não passou na auditoria: antes dela o YouTube trava o vídeo
    como privado para sempre."""
    if not ENVIO_LIBERADO:
        raise RuntimeError('envio pela API desligado até a auditoria do projeto (ver docs/P8_PASSO_A_PASSO.md)')
    from pathlib import Path
    pasta = Path(pasta)
    meta = json.loads((pasta / 'metadados.json').read_text(encoding='utf-8'))
    tk = tk or token()
    corpo = corpo_do_video(meta, publicar_em)
    vid = enviar_video(tk, pasta / 'video_1080p.mp4', corpo, http)
    enviar_miniatura(tk, vid, pasta / meta['thumbnails'][0], http)
    if (pasta / meta.get('legenda', 'legendas.srt')).exists():
        enviar_legenda(tk, vid, pasta / meta.get('legenda', 'legendas.srt'), http)
    sintetico = garantir_sintetico(tk, vid, corpo, http)
    return {'video_id': vid, 'url': f'https://youtu.be/{vid}', 'publicar_em': publicar_em, 'sintetico': sintetico}
