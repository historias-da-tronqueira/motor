"""Títulos e descrições em espanhol e inglês (localizations do YouTube).

Decisão de 28/11/2026 (titular: "Aprovo"): o YouTube dubla português para espanhol e inglês; o título e a
descrição traduzidos fazem o vídeo aparecer para quem busca nesses idiomas. Uma chamada barata (Haiku) por
vídeo, uma vez só: o livro-caixa guarda a resposta e uma nova execução não paga de novo.

Regras da tradução:
- orixá com nome conhecido na Santería/Lucumí usa esse nome no espanhol (Iansã -> Oyá, Xangô -> Changó);
- entidade de Umbanda sem equivalente (pombagira, Zé Pelintra, Maria Padilha) fica com o nome em português;
- links, nomes de livros e autores ficam como estão; nada é inventado nem acrescentado.
"""
import json
import urllib.request

from . import modelos, youtube
from .livro_caixa import operacao

MODELO = 'claude-haiku-5-5'
IDIOMAS = ('es', 'en')
TITULO_MAX = 100
DESCRICAO_MAX = 5000

SISTEMA = (
    'Você traduz títulos e descrições de vídeos de um canal brasileiro de mitos de orixás, exus, pombagiras e '
    'malandros, contados com fonte. Traduza para espanhol neutro (es) e inglês (en), com o mesmo tom: narrativo, '
    'respeitoso, sem sensacionalismo. Regras: (1) em espanhol use o nome da Santería/Lucumí quando ele existir e for '
    'o mais buscado (Iansã -> Oyá, Xangô -> Changó, Iemanjá -> Yemayá, Oxum -> Oshún, Ogum -> Ogún, Oxóssi -> '
    'Ochosi, Obaluaê/Omolu -> Babalú Ayé, Nanã -> Naná Buruku, Oxalá -> Obatalá); em inglês use a grafia iorubá '
    'mais comum (Oya, Shango, Yemoja, Oshun, Ogun, Oshosi, Obatala). (2) Exu como orixá: "Eshu" nos dois idiomas; '
    'exu e pombagira de Umbanda, Zé Pelintra, Maria Padilha, Maria Mulambo e outras entidades sem equivalente '
    'ficam com o nome em português. (3) Não traduza links, nomes de livros, de autores nem hashtags com nome '
    'próprio; traduza as demais hashtags. (4) Não acrescente nem retire informação; mantenha as quebras de linha. '
    '(5) Título com no máximo 100 caracteres, sem os sinais < e >.')

FORMATO = {'es': {'title': '...', 'description': '...'}, 'en': {'title': '...', 'description': '...'}}


def precisa(video: dict) -> bool:
    """Vídeo público ou agendado que ainda não tem as duas traduções."""
    st = video.get('status', {})
    if st.get('privacyStatus') != 'public' and not st.get('publishAt'):
        return False
    loc = video.get('localizations') or {}
    return any(i not in loc for i in IDIOMAS)


def valida(resposta) -> dict | None:
    if not isinstance(resposta, dict):
        return None
    # às vezes a resposta vem dentro do exemplo de formato
    for chave in ('formato_da_resposta', 'responda_exatamente_neste_formato'):
        if not all(isinstance(resposta.get(i), dict) for i in IDIOMAS) and isinstance(resposta.get(chave), dict):
            resposta = resposta[chave]
    out = {}
    for i in IDIOMAS:
        r = resposta.get(i)
        if not isinstance(r, dict):
            return None
        t, d = (r.get('title') or '').strip(), (r.get('description') or '').strip()
        if not t or t == '...' or '<' in t or '>' in t:
            return None
        out[i] = {'title': t[:TITULO_MAX], 'description': d[:DESCRICAO_MAX]}
    return out


def traduzir(con, video: dict, chamar=modelos.chamar) -> dict | None:
    sn = video['snippet']
    usuario = json.dumps({'original_pt': {'title': sn['title'], 'description': sn.get('description', '')},
                          'responda_exatamente_neste_formato': FORMATO}, ensure_ascii=False)
    max_saida = 3000
    op_id = f"CANAL:localizacao:{video['id']}"
    est = modelos.estimativa_centavos(MODELO, SISTEMA, usuario, max_saida)
    with operacao(con, op_id, MODELO, est) as op:
        if op.resultado_existente:
            try:
                return valida(json.loads(op.resultado_existente))
            except (TypeError, ValueError):
                return None
        try:
            resposta, uso = chamar(MODELO, SISTEMA, usuario, max_saida, 0.2)
        except modelos.RespostaInvalida as e:
            op.concluir(modelos.custo_centavos(MODELO, e.uso), resultado='resposta_invalida', unidades=e.uso)
            return None
        op.concluir(modelos.custo_centavos(MODELO, uso), resultado=json.dumps(resposta, ensure_ascii=False),
                    unidades=uso)
        return valida(resposta)


def aplicar(tk: str, video: dict, traducoes: dict) -> None:
    """videos.update só com a parte localizations, preservando as que já existem."""
    loc = dict(video.get('localizations') or {})
    for i, v in traducoes.items():
        loc.setdefault(i, v)
    corpo = json.dumps({'id': video['id'], 'localizations': loc}).encode()
    req = urllib.request.Request(f'{youtube.API}/videos?part=localizations', data=corpo, method='PUT',
                                 headers={'Authorization': f'Bearer {tk}', 'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=60) as r:
        r.read()


def videos(tk, get=youtube.get) -> list:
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
        r = get(f'{youtube.API}/videos', {'part': 'snippet,status,localizations', 'id': ','.join(ids[k:k + 50])}, tk)
        out += r.get('items', [])
    return out


def rodar(con, tk, maximo: int = 40, chamar=modelos.chamar, get=youtube.get, aplicar_fn=aplicar) -> dict:
    feitos, falhas = [], []
    for v in [v for v in videos(tk, get) if precisa(v)][:maximo]:
        t = traduzir(con, v, chamar)
        if not t:
            falhas.append(v['id'])
            continue
        aplicar_fn(tk, v, t)
        feitos.append({'id': v['id'], 'es': t['es']['title'], 'en': t['en']['title']})
    return {'traduzidos': feitos, 'falhas': falhas}
