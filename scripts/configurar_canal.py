"""Aplica no canal o texto de docs/CANAL_SOBRE.md: descrição, palavras-chave, idioma e país; cria as playlists
que faltam (procura pelo título, então rodar de novo não duplica).

    configurar_canal.py ver                 só mostra o que está no canal
    configurar_canal.py aplicar             aplica sem a linha da agenda ("Episódio novo ...")
    configurar_canal.py aplicar --agenda    aplica com a linha da agenda (depois do calendário aprovado)

O channels.update apaga o que não vier no corpo, então o brandingSettings inteiro é lido e devolvido com só os
campos do texto trocados. Links do canal a API não grava: ficam no Studio."""
import json
import re
import sys
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import youtube  # noqa: E402

DOC = RAIZ / 'docs' / 'CANAL_SOBRE.md'


def _texto():
    md = DOC.read_text(encoding='utf-8')
    descricao = re.search(r'## Descrição do canal.*?```\n(.*?)\n```', md, re.S).group(1).strip()
    palavras = re.search(r'## Palavras-chave do canal\s+`(.*?)`', md, re.S).group(1)
    playlists = []
    sec = md.split('## Playlists', 1)[1]
    for linha in sec.splitlines():
        cel = [c.strip() for c in linha.strip().strip('|').split('|')]
        if len(cel) == 3 and cel[0] not in ('Playlist',) and not set(cel[0]) <= set('-'):
            playlists.append({'titulo': cel[0], 'descricao': cel[2]})
    return descricao, [p.strip() for p in palavras.split(',')], playlists


def _palavras_youtube(lista):
    """O campo keywords é uma string separada por espaço; termos com espaço vão entre aspas."""
    return ' '.join(f'"{p}"' if ' ' in p else p for p in lista)


def _enviar(metodo, url, corpo, tk):
    req = urllib.request.Request(url, data=json.dumps(corpo).encode(), method=metodo,
                                 headers={'Authorization': f'Bearer {tk}', 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        raise SystemExit(f'{metodo} {url}: HTTP {e.code} {e.read().decode()[:800]}')


def _banner(canal, tk):
    """Sobe assets/marca/banner_2560x1440.jpg (channelBanners.insert) e aponta o canal para ele, devolvendo o
    brandingSettings inteiro (o channels.update apaga o que não vier). A foto do perfil (avatar) não tem API:
    é trocada só no Studio."""
    img = (RAIZ / 'assets' / 'marca' / 'banner_2560x1440.jpg').read_bytes()
    req = urllib.request.Request('https://www.googleapis.com/upload/youtube/v3/channelBanners/insert?uploadType=media',
                                 data=img, method='POST',
                                 headers={'Authorization': f'Bearer {tk}', 'Content-Type': 'image/jpeg'})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            url = json.load(r)['url']
    except urllib.error.HTTPError as e:
        raise SystemExit(f'channelBanners.insert: HTTP {e.code} {e.read().decode()[:800]}')
    bs = canal.get('brandingSettings', {})
    bs['image'] = {**bs.get('image', {}), 'bannerExternalUrl': url}
    r = _enviar('PUT', f'{youtube.API}/channels?part=brandingSettings', {'id': canal['id'], 'brandingSettings': bs}, tk)
    print('banner aplicado:', (r['brandingSettings'].get('image') or {}).get('bannerExternalUrl', '')[:80])


TRAILER = '4IOwJwPJWqM'   # Iansã e a pele escondida no celeiro: primeiro longo público


def _vitrine(canal, tk, playlists, vids):
    """Página inicial do canal para quem ainda não é inscrito: trailer e seções (populares, recentes e uma por
    playlist). Rodar de novo não duplica: seções iguais às que já existem são puladas."""
    bs = canal.get('brandingSettings', {})
    ch = dict(bs.get('channel', {}))
    publicos = {v['id'] for v in vids if v['status'].get('privacyStatus') == 'public'}
    if TRAILER in publicos and ch.get('unsubscribedTrailer') != TRAILER:
        ch['unsubscribedTrailer'] = TRAILER
        bs['channel'] = ch
        r = _enviar('PUT', f'{youtube.API}/channels?part=brandingSettings', {'id': canal['id'], 'brandingSettings': bs}, tk)
        print('trailer para não inscritos:', r['brandingSettings']['channel'].get('unsubscribedTrailer'))
    else:
        print('trailer: sem mudança', ch.get('unsubscribedTrailer'))
    atuais = youtube.get(f'{youtube.API}/channelSections', {'part': 'snippet,contentDetails', 'mine': 'true'}, tk).get('items', [])
    tem = {(s['snippet']['type'], tuple((s.get('contentDetails') or {}).get('playlists') or [])) for s in atuais}
    desejadas = [('popularUploads', ()), ('recentUploads', ())] + [('singlePlaylist', (pid,)) for pid in playlists.values()]
    for pos, (tipo, pls) in enumerate(desejadas):
        if (tipo, pls) in tem:
            print('seção já existe:', tipo, pls)
            continue
        corpo = {'snippet': {'type': tipo, 'position': pos}}
        if pls:
            corpo['contentDetails'] = {'playlists': list(pls)}
        req = urllib.request.Request(f'{youtube.API}/channelSections?part=snippet,contentDetails',
                                     data=json.dumps(corpo).encode(), method='POST',
                                     headers={'Authorization': f'Bearer {tk}', 'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                print('seção criada:', tipo, pls, json.load(r).get('id'))
        except urllib.error.HTTPError as e:   # a API de seções tem restrições por tipo; uma falha não para as outras
            print('seção recusada:', tipo, pls, e.code, e.read().decode()[:300])


def main():
    acao = sys.argv[1] if len(sys.argv) > 1 else 'ver'
    agenda = '--agenda' in sys.argv
    tk = youtube.token_do_canal()
    canal = youtube.get(f'{youtube.API}/channels', {'part': 'id,brandingSettings', 'mine': 'true'}, tk)['items'][0]
    pls = youtube.get(f'{youtube.API}/playlists', {'part': 'snippet,status', 'mine': 'true', 'maxResults': 50}, tk)
    existentes = {p['snippet']['title']: p['id'] for p in pls.get('items', [])}
    print('canal', canal['id'])
    print('brandingSettings atual:', json.dumps(canal.get('brandingSettings', {}), ensure_ascii=False, indent=1))
    print('playlists atuais:', existentes or 'nenhuma')
    envios = youtube.get(f'{youtube.API}/channels', {'part': 'contentDetails', 'mine': 'true'}, tk)['items'][0]
    up = envios['contentDetails']['relatedPlaylists']['uploads']
    itens = youtube.get(f'{youtube.API}/playlistItems', {'part': 'contentDetails', 'playlistId': up, 'maxResults': 50},
                        tk).get('items', [])
    ids = ','.join(i['contentDetails']['videoId'] for i in itens)
    vids = youtube.get(f'{youtube.API}/videos', {'part': 'snippet,status', 'id': ids}, tk).get('items', []) if ids else []
    print(f'envios no canal: {len(vids)}')
    for v in vids:
        st = v['status']
        print(f"  {v['snippet']['title'][:70]} | {st.get('privacyStatus')} | publishAt={st.get('publishAt')}")
    if acao == 'banner':
        _banner(canal, tk)
        return
    if acao == 'vitrine':
        _vitrine(canal, tk, existentes, vids)
        return
    if acao != 'aplicar':
        return
    descricao, palavras, playlists = _texto()
    if not agenda:
        descricao = '\n'.join(l for l in descricao.splitlines() if not l.startswith('Episódio novo')).strip()
    bs = canal.get('brandingSettings', {})
    ch = dict(bs.get('channel', {}))
    ch.update({'description': descricao, 'keywords': _palavras_youtube(palavras), 'defaultLanguage': 'pt-BR',
               'country': 'BR'})
    bs['channel'] = ch
    r = _enviar('PUT', f'{youtube.API}/channels?part=brandingSettings', {'id': canal['id'], 'brandingSettings': bs}, tk)
    print('descrição aplicada:', len(r['brandingSettings']['channel'].get('description', '')), 'caracteres;',
          'palavras-chave:', r['brandingSettings']['channel'].get('keywords'))
    for p in playlists:
        if p['titulo'] in existentes:
            print('playlist já existe:', p['titulo'])
            continue
        r = _enviar('POST', f'{youtube.API}/playlists?part=snippet,status',
                    {'snippet': {'title': p['titulo'], 'description': p['descricao'], 'defaultLanguage': 'pt-BR'},
                     'status': {'privacyStatus': 'public'}}, tk)
        print('playlist criada:', p['titulo'], r['id'])


if __name__ == '__main__':
    main()
