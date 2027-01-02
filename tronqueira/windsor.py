"""Publicação pela API REST do Windsor.ai (13/12/2026).

Por que: a conta de desenvolvedor da Meta do titular entrou num checkpoint de "atividade incomum" que o celular não
conclui, e sem ela não há token próprio (nem Graph API Explorer, nem META-AUTO). O Windsor já está conectado ao
Instagram e à Página pela integração oficial dele, e expõe as mesmas ações de escrita por uma chave de API
(POST https://connectors.windsor.ai/<conector>/actions?api_key=...). Com a chave como secret do motor, Reels e o longo
no Facebook saem sem sessão de agente nenhuma.

A chave vive só no secret WINDSOR_API_KEY; nunca é impressa (o erro mostra o texto da API com a chave mascarada).
"""
import os
import re

BASE = 'https://connectors.windsor.ai'
CONTA_IG = '17841444039517482'
CONTA_FB = '1447278581804495'


class ErroWindsor(Exception):
    pass


def _mascarar(texto: str, chave: str) -> str:
    return (texto or '').replace(chave, '***') if chave else texto


def acao(conector: str, conta: str, nome: str, params: dict, chave: str | None = None, http=None) -> dict:
    """Executa uma ação de escrita do Windsor e devolve o JSON da resposta."""
    import requests
    http = http or requests
    chave = chave or os.environ.get('WINDSOR_API_KEY', '')
    if not chave:
        raise ErroWindsor('sem WINDSOR_API_KEY')
    r = http.post(f'{BASE}/{conector}/actions', params={'api_key': chave}, timeout=600,
                  json={'account': conta, 'action': nome, 'params': params})
    texto = _mascarar(getattr(r, 'text', ''), chave)
    if r.status_code >= 400:
        raise ErroWindsor(f'{conector}/{nome}: HTTP {r.status_code}: {texto[:500]}')
    try:
        dados = r.json()
    except ValueError:
        dados = {'texto': texto}
    if isinstance(dados, dict) and (dados.get('error') or dados.get('erro')):
        raise ErroWindsor(f'{conector}/{nome}: {_mascarar(str(dados)[:500], chave)}')
    return dados


def acoes_disponiveis(conector: str, chave: str | None = None, http=None) -> list:
    """GET das ações do conector: só lê. Serve para conferir a chave sem publicar nada."""
    import requests
    http = http or requests
    chave = chave or os.environ.get('WINDSOR_API_KEY', '')
    r = http.get(f'{BASE}/{conector}/actions', params={'api_key': chave}, timeout=60)
    if r.status_code >= 400:
        raise ErroWindsor(f'{conector}: HTTP {r.status_code}: {_mascarar(r.text, chave)[:300]}')
    dados = r.json()
    itens = dados if isinstance(dados, list) else dados.get('actions') or dados.get('data') or []
    return [i.get('id') if isinstance(i, dict) else i for i in itens]


def ler(conector: str, conta: str, campos: list, dias: int, chave: str | None = None, http=None) -> list:
    """Linhas de dados de um conector nos últimos `dias` dias, com hoje. Só leitura."""
    import requests
    http = http or requests
    chave = chave or os.environ.get('WINDSOR_API_KEY', '')
    if not chave:
        raise ErroWindsor('sem WINDSOR_API_KEY')
    r = http.get(f'{BASE}/{conector}', timeout=180, params={
        'api_key': chave, 'date_preset': f'last_{dias}dT', 'fields': ','.join(campos), 'select_accounts': conta})
    if r.status_code >= 400:
        raise ErroWindsor(f'{conector}: HTTP {r.status_code}: {_mascarar(getattr(r, "text", ""), chave)[:300]}')
    dados = r.json()
    return dados if isinstance(dados, list) else dados.get('data') or []


def identificador(resposta) -> str:
    """O id do post na resposta, venha como campo (id, media_id, video_id, post_id) ou só no texto."""
    if isinstance(resposta, dict):
        for k in ('media_id', 'video_id', 'post_id', 'id'):
            if resposta.get(k):
                return str(resposta[k])
        for v in resposta.values():
            if isinstance(v, (dict, list)):
                achado = identificador(v)
                if achado:
                    return achado
    if isinstance(resposta, list):
        for v in resposta:
            achado = identificador(v)
            if achado:
                return achado
    m = re.search(r'(?:[Mm]edia|[Vv]ideo|[Pp]ost) id:?\s*([\d_]+)', str(resposta))
    return m.group(1) if m else ''


class Envio:
    """Mesma interface do módulo meta para o publicar_reels, mas recebe a URL do vídeo, não o arquivo."""
    usa_url = True

    def __init__(self, chave: str | None = None, http=None):
        self.chave, self.http = chave, http

    def reel_instagram(self, url, legenda, cfg=None, http=None):
        r = acao('instagram', CONTA_IG, 'create_video_post',
                 {'video_url': url, 'caption': legenda, 'share_to_feed': True, 'is_ai_generated': True},
                 self.chave, self.http)
        return identificador(r) or 'sem id na resposta'

    def reel_facebook(self, url, legenda, cfg=None, http=None):
        r = acao('facebook_organic', CONTA_FB, 'create_reel',
                 {'video_url': url, 'description': legenda, 'is_ai_generated': True},
                 self.chave, self.http)
        return identificador(r) or 'sem id na resposta'

    def video_facebook(self, url, titulo, descricao, agendar_em: int | None = None):
        from datetime import datetime, timezone
        params = {'video_url': url, 'title': titulo, 'description': descricao, 'is_ai_generated': True}
        if agendar_em:
            params['scheduled_publish_time'] = datetime.fromtimestamp(agendar_em, timezone.utc).strftime(
                '%Y-%m-%dT%H:%M:%SZ')
        r = acao('facebook_organic', CONTA_FB, 'create_video_post', params, self.chave, self.http)
        return identificador(r) or 'sem id na resposta'
