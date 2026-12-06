"""Identidade e leitura de contas do canal. O diagnóstico não chama o publicador."""
import json
import re
import unicodedata
from datetime import date, datetime, timedelta
from http.client import HTTPException, HTTPSConnection
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit

from tronqueira import agenda_youtube, meta, youtube

CANAL_ID = 'UCePukwDVZTfDIVCHhbu0Lgg'
PAGINA_NOME = 'Histórias da Tronqueira'
APP_NOME = 'Tronqueira Publicador'
SEGREDO_META = 'META_CONEXAO_LEITURA'
ESTADOS = {
    'ok': 'Confirmado',
    'aguarda': 'Aguardando acesso',
    'depende': 'Aguardando a etapa anterior',
    'diverge': 'Identidade divergente',
    'visibilidade': 'Visibilidade insuficiente',
    'transitorio': 'Nova tentativa automática',
    'configuracao': 'Configuração pendente',
    'inconclusivo': 'Resposta inconclusiva',
}
ROTULOS = {
    'canal': 'YouTube · identidade',
    'analytics': 'YouTube · Analytics',
    'pagina': 'Facebook · Página',
    'vinculo': 'Instagram · vínculo profissional',
    'perfil': 'Instagram · leitura do perfil',
    'app': 'Meta · aplicativo emissor',
}


def resultado(estado, detalhe):
    return {'estado': estado, 'evidencia': detalhe}


class Falha(Exception):
    def __init__(self, estado, detalhe, motivo=None):
        super().__init__(detalhe)
        self.resultado = resultado(estado, detalhe)
        self.motivo = motivo


def numero(valor):
    return isinstance(valor, str) and re.fullmatch(r'[0-9]{1,32}', valor) is not None


def nome_normalizado(valor):
    return ' '.join(unicodedata.normalize('NFC', valor).casefold().split()) if isinstance(valor, str) else ''


def falha_http(status, corpo):
    erro = corpo.get('error') if isinstance(corpo, dict) else None
    dados = erro if isinstance(erro, dict) else {}
    motivos = {v.get('reason') for v in (dados.get('errors') or []) if isinstance(v, dict)}
    codigo = dados.get('code')
    if status == 429 or status >= 500 or dados.get('is_transient') or codigo in (1, 2, 4, 17, 32, 613) or motivos & {
        'quotaExceeded', 'dailyLimitExceeded', 'rateLimitExceeded', 'userRateLimitExceeded'
    }:
        return Falha('transitorio', 'Cota, limite de chamadas ou falha temporária do provedor.')
    if status == 401 or codigo in (102, 190) or erro == 'invalid_grant':
        return Falha('aguarda', 'A credencial foi recusada ou revogada. Renovar a conexão no provedor.')
    if status == 404 and 'playlistNotFound' in motivos:
        return Falha('inconclusivo', 'A playlist de envios não está disponível.', 'playlistNotFound')
    if status == 403 or codigo in (10, 200):
        return Falha('visibilidade', 'O provedor recusou a leitura com as permissões atuais.')
    return Falha('inconclusivo', f'O provedor devolveu HTTP {status}. Nenhuma identidade foi confirmada.')


def ler_google(funcao, *args):
    try:
        return funcao(*args)
    except HTTPError as erro:
        try:
            corpo = json.loads(erro.read())
        except (ValueError, OSError):
            corpo = {}
        raise falha_http(erro.code, corpo) from None
    except (URLError, OSError, HTTPException):
        raise Falha('transitorio', 'Conexão indisponível durante a leitura do Google.') from None
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Falha('inconclusivo', 'A resposta do Google não trouxe os campos esperados.') from None


def verificar_youtube(env, pauta=None):
    resultado_yt = {'analytics': resultado('depende', 'A identificação do canal precede a consulta.')}
    if pauta:
        resultado_yt['agenda_youtube'] = resultado('depende', 'A consulta da agenda depende da identidade do canal.')
    try:
        if not all(env.get(chave) for chave in ('YT_CLIENT_ID', 'YT_CLIENT_SECRET', 'YT_REFRESH_TOKEN')):
            raise Falha('aguarda', 'Falta a conexão Google do canal.')
        token = ler_google(youtube.token)
        canal = ler_google(youtube.meu_canal, token)
        if not isinstance(canal, dict) or not canal.get('id'):
            raise Falha('visibilidade', 'A consulta autenticada não mostrou um canal.')
        if canal['id'] != CANAL_ID:
            raise Falha('diverge', 'A credencial retornou outro canal. Conferir a conta Google selecionada.')
        resultado_yt['canal'] = resultado('ok', f'ID autenticado {CANAL_ID}.')
    except Falha as erro:
        resultado_yt['canal'] = erro.resultado
        return resultado_yt

    hoje = date.today()
    try:
        consulta = {'ids': 'channel==MINE', 'startDate': str(hoje - timedelta(days=28)),
                    'endDate': str(hoje), 'metrics': 'views,estimatedMinutesWatched'}
        rel = ler_google(youtube.get, youtube.ANALYTICS, consulta, token)
        colunas = rel.get('columnHeaders') if isinstance(rel, dict) else None
        if (not isinstance(colunas, list) or [c.get('name') for c in colunas if isinstance(c, dict)]
                != ['views', 'estimatedMinutesWatched'] or not isinstance(rel.get('rows', []), list)):
            raise Falha('inconclusivo', 'A resposta não confirmou as duas métricas solicitadas.')
        resultado_yt['analytics'] = resultado('ok', 'Relatório autenticado de visualizações e minutos assistidos.')
    except Falha as erro:
        resultado_yt['analytics'] = erro.resultado
    if pauta:
        def consultar(recurso, parametros):
            try:
                resposta = ler_google(youtube.get, f'{youtube.API}/{recurso}', parametros, token)
            except Falha as erro:
                if recurso == 'playlistItems' and erro.motivo == 'playlistNotFound':
                    raise agenda_youtube.ListaDeEnviosIndisponivel from None
                raise
            if not isinstance(resposta, dict):
                raise Falha('inconclusivo', 'A consulta de agendamento retornou uma resposta inválida.')
            return resposta
        try:
            resultado_yt['agenda_youtube'] = agenda_youtube.conferir(pauta, CANAL_ID, consultar)
        except Falha as erro:
            resultado_yt['agenda_youtube'] = erro.resultado
    return resultado_yt


def graph(caminho, parametros, token):
    """GET no host da versão usada pelo projeto. A paginação nunca segue URLs recebidas."""
    if not isinstance(token, str) or not re.fullmatch(r'[!-~]+', token):
        raise Falha('configuracao', 'A credencial Meta está vazia ou malformada.')
    base = urlsplit(meta.GRAPH)
    conexao = HTTPSConnection(base.hostname, timeout=20)
    try:
        conexao.request('GET', f'{base.path}/{caminho}?{urlencode(parametros)}',
                        headers={'Authorization': f'Bearer {token}'})
        resposta = conexao.getresponse()
        try:
            corpo = json.loads(resposta.read())
        except (ValueError, UnicodeError):
            corpo = None
        if resposta.status != 200 or (isinstance(corpo, dict) and 'error' in corpo):
            raise falha_http(resposta.status, corpo)
        if not isinstance(corpo, dict):
            raise Falha('inconclusivo', 'A Meta devolveu uma resposta inválida.')
        return corpo
    except (OSError, HTTPException):
        raise Falha('transitorio', 'Conexão indisponível durante a leitura da Meta.') from None
    finally:
        conexao.close()


def descobrir_pagina(token_usuario, pagina_esperada=None):
    """Procura em todas as páginas concedidas e nunca escolhe entre homônimos."""
    parametros = {'fields': 'id,name,access_token', 'limit': 100}
    candidatas, cursores = {}, set()
    while True:
        lote = graph('me/accounts', parametros, token_usuario)
        if not isinstance(lote.get('data'), list):
            raise Falha('inconclusivo', 'A lista de Páginas não foi devolvida.')
        for pagina in lote['data']:
            if not isinstance(pagina, dict) or not numero(pagina.get('id')):
                raise Falha('inconclusivo', 'A lista trouxe uma Página sem identificação.')
            corresponde = (pagina['id'] == pagina_esperada if pagina_esperada else
                           nome_normalizado(pagina.get('name')) == nome_normalizado(PAGINA_NOME))
            if corresponde:
                candidatas[pagina['id']] = pagina
        paginacao = lote.get('paging') or {}
        if not paginacao.get('next'):
            break
        cursor = (paginacao.get('cursors') or {}).get('after')
        if not isinstance(cursor, str) or not cursor or cursor in cursores:
            raise Falha('inconclusivo', 'A paginação não permitiu concluir a busca com segurança.')
        cursores.add(cursor)
        parametros = {**parametros, 'after': cursor}
    if not candidatas:
        raise Falha('visibilidade', 'A Página do canal não apareceu na seleção concedida. Conferir a seleção na Meta.')
    if len(candidatas) > 1:
        raise Falha('diverge', 'Há Páginas homônimas. Repita a conexão com --pagina-id e o ID correto.')
    pagina = next(iter(candidatas.values()))
    if not isinstance(pagina.get('access_token'), str) or not pagina['access_token']:
        raise Falha('visibilidade', 'A Meta não forneceu acesso à Página selecionada.')
    return pagina


def conferir_app(token_pagina, token_inspetor, esperado=None):
    dados = graph('debug_token', {'input_token': token_pagina}, token_inspetor).get('data') or {}
    if dados.get('is_valid') is not True:
        raise Falha('aguarda', 'A inspeção da Meta não confirmou uma credencial válida.')
    if dados.get('type') != 'PAGE' or not numero(dados.get('app_id')):
        raise Falha('inconclusivo', 'Tipo de token de Página ou ID do aplicativo não confirmado.')
    if esperado:
        if dados['app_id'] != esperado:
            raise Falha('diverge', 'O aplicativo que emitiu o token tem outro ID.')
    elif nome_normalizado(dados.get('application')) != nome_normalizado(APP_NOME):
        raise Falha('diverge', 'Escolha o aplicativo Tronqueira Publicador antes de conceder acesso.')
    # Token de Página tirado de um token de usuário de curta duração (o padrão do Graph API Explorer) vence em
    # cerca de 1 h; só o tirado de um token de usuário estendido não vence (expires_at = 0).
    if dados.get('expires_at') not in (0, None):
        raise Falha('configuracao', 'O token de Página tem validade e pararia de funcionar em horas. Estenda o token '
                    'de usuário no Access Token Debugger (Extend Access Token) e repita a conexão com ele.')
    return dados['app_id']


def dados_meta(env):
    segredo = env.get(SEGREDO_META)
    if segredo:
        try:
            cfg = json.loads(segredo)
        except ValueError:
            cfg = None
        if not isinstance(cfg, dict) or not isinstance(cfg.get('token'), str) or not cfg['token'] or not numero(cfg.get('pagina')):
            raise Falha('configuracao', 'Refazer a conexão de leitura pelo assistente.')
        if any(k in cfg and not numero(cfg[k]) for k in ('instagram', 'app')):
            raise Falha('configuracao', 'A conexão contém um ID inválido. Refazer a conexão pelo assistente.')
        return cfg
    token_dedicado = env.get('META_TOKEN_PAGINA_LEITURA')
    if not token_dedicado and not env.get('META_PAGE_TOKEN'):
        raise Falha('aguarda', 'Falta uma credencial de leitura da Página da Meta.')
    pagina = env.get('META_PAGE_ID')
    if (pagina or not token_dedicado) and not numero(pagina):
        raise Falha('configuracao', 'Conectar pelo assistente para identificar a Página do token existente.')
    cfg = {'pagina': pagina, 'token': token_dedicado or env['META_PAGE_TOKEN']}
    for campo, chave in [('instagram', 'META_IG_ID'), ('app', 'META_APP_ID')]:
        if env.get(chave):
            if not numero(env[chave]):
                raise Falha('configuracao', 'Há um ID inválido na configuração existente da Meta.')
            cfg[campo] = env[chave]
    return cfg


def verificar_meta(env, referencias=None):
    referencias = referencias or {}
    m = {chave: resultado('depende', 'Depende de acesso à Página correta.') for chave in ('vinculo', 'perfil', 'app')}
    try:
        cfg = dados_meta(env)
        token = cfg['token']
        pagina = graph('me', {'fields': 'id,name,category'}, token)
        if not numero(pagina.get('id')) or not pagina.get('category'):
            raise Falha('inconclusivo', 'A Meta não devolveu a identidade de uma Página.')
        esperada = cfg.get('pagina') or referencias.get('pagina')
        if esperada and pagina['id'] != esperada:
            raise Falha('diverge', 'O ID autenticado não corresponde à Página registrada.')
        if not esperada and nome_normalizado(pagina.get('name')) != nome_normalizado(PAGINA_NOME):
            raise Falha('diverge', 'O token selecionado pertence a uma Página com outro nome. Usar o assistente.')
        pagina_id = pagina['id']
        m['pagina'] = {**resultado('ok', f'Página autenticada {pagina_id}.'), 'id': pagina_id}
    except Falha as erro:
        m['pagina'] = erro.resultado
        return m

    if cfg.get('app'):
        m['app'] = resultado('inconclusivo', 'ID esperado registrado. Acesso de inspeção do emissor pendente.')
    else:
        m['app'] = resultado('configuracao', 'Aplicativo do projeto ainda sem ID de referência.')
    # O token de Página não é credencial de inspeção. Na conexão, o assistente usa o
    # token do administrador e vincula o comprovante ao próprio token guardado.
    if env.get(SEGREDO_META) and cfg.get('app') and cfg.get('app_verificado_em'):
        try:
            instante = datetime.fromisoformat(cfg['app_verificado_em'])
            m['app'] = resultado('ok', f"Emissor {cfg['app']} verificado na conexão em {instante.date().isoformat()}.")
        except (TypeError, ValueError):
            pass

    try:
        ligacao = graph(pagina_id, {'fields': 'id,instagram_business_account'}, token)
        if ligacao.get('id') != pagina_id:
            raise Falha('inconclusivo', 'A resposta de vínculo não identificou a mesma Página.')
        perfil = ligacao.get('instagram_business_account') or {}
        ig_id = perfil.get('id') if isinstance(perfil, dict) else None
        if not numero(ig_id):
            raise Falha('visibilidade', 'A Meta não expôs um Instagram profissional. Conferir vínculo e permissões.')
        ig_esperado = cfg.get('instagram')
        if not ig_esperado and referencias.get('pagina') == pagina_id:
            ig_esperado = referencias.get('vinculo')
        if ig_esperado and ig_esperado != ig_id:
            raise Falha('diverge', 'O Instagram vinculado mudou em relação ao ID registrado.')
        m['vinculo'] = {**resultado('ok', f'Instagram profissional {ig_id} vinculado à Página.'), 'id': ig_id}
    except Falha as erro:
        m['vinculo'] = erro.resultado
        return m
    try:
        perfil = graph(ig_id, {'fields': 'id,username'}, token)
        if perfil.get('id') != ig_id or not isinstance(perfil.get('username'), str) or not perfil['username']:
            raise Falha('inconclusivo', 'A resposta não confirmou o perfil solicitado.')
        m['perfil'] = resultado('ok', f'Perfil {ig_id} acessível por leitura autenticada.')
    except Falha as erro:
        m['perfil'] = erro.resultado
    return m
