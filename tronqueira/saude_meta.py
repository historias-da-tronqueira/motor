"""Saúde do token de publicação da Meta (META_PAGE_TOKEN): diagnóstico diário, só leitura, sem nada sensível.

Roda dentro da verificação diária das contas (.github/workflows/verificar_contas.yml), no runner, com o segredo
vindo do GitHub. Nenhuma chamada publica, revoga ou altera algo: só GET na Graph API.

Distingue o que a máquina resolve sozinha (falha temporária: tenta de novo amanhã) do que só o titular resolve
(expiração, revogação, perda de permissão, bloqueio da conta), e antecipa o vencimento do acesso a dados. Para o
segundo grupo devolve uma solicitação única: motivo, ação pessoal, link oficial, consequência e o que acontece
depois. Nada do que sai daqui contém token, chave ou ID de conta.
"""
import json
import os
import re
from datetime import datetime, timezone
from http.client import HTTPException, HTTPSConnection
from urllib.parse import urlencode, urlsplit

from tronqueira import meta

AVISO_DIAS = 14   # antecedência para pedir a reautorização antes de o acesso a dados vencer
ESTADOS = {
    'ok': 'Funcionando',
    'atencao': 'Funcionando, com vencimento próximo',
    'transitorio': 'Indisponibilidade temporária da Meta',
    'expirado': 'Token expirado',
    'revogado': 'Autorização revogada ou removida',
    'conta': 'Conta do Facebook pede verificação',
    'permissao': 'Permissão perdida',
    'identidade': 'Token de outra Página ou outro Instagram',
    'configuracao': 'Configuração incompleta',
    'inconclusivo': 'Resposta inconclusiva',
}
PRECISA_TITULAR = {'atencao', 'expirado', 'revogado', 'conta', 'permissao', 'identidade', 'configuracao'}
FERRAMENTA = 'scripts\\meta_token_manager.cmd (Meta Token Manager, no computador do titular)'
# META-AUTO 3.0: endereço HTTPS do serviço na Cloudflare (variável META_AUTO_URL do repositório, sem segredo).
# Com ele, a solicitação aponta para o link de renovação pelo celular; sem ele, para a ferramenta local.
_SERVICO = re.compile(r'^https://[A-Za-z0-9.-]+(?::\d+)?/?$')


def servico(env=None):
    url = ((env if env is not None else os.environ).get('META_AUTO_URL') or '').strip()
    return url.rstrip('/') if _SERVICO.match(url) else None
INTEGRACOES = 'https://www.facebook.com/settings/?tab=business_tools'
FACEBOOK = 'https://www.facebook.com/'
TEMPORARIOS = {1, 2, 4, 17, 32, 341, 368, 613}
SUBCODIGOS = {
    458: ('revogado', 'O app Tronqueira Publicador foi removido das integrações da conta.'),
    459: ('conta', 'A Meta pediu uma verificação de segurança na conta do Facebook.'),
    460: ('revogado', 'A senha do Facebook mudou, e isso invalida o token.'),
    463: ('expirado', 'O token expirou.'),
    464: ('conta', 'A conta do Facebook está com o cadastro não confirmado.'),
    467: ('revogado', 'O token deixou de ser válido (sessão encerrada na Meta).'),
    492: ('revogado', 'A sessão perdeu o acesso à Página (papel na Página retirado).'),
}


def numero(valor):
    return isinstance(valor, str) and re.fullmatch(r'[0-9]{1,32}', valor) is not None


class Problema(Exception):
    def __init__(self, estado, motivo):
        super().__init__(motivo)
        self.estado, self.motivo = estado, motivo


def classificar(status, corpo):
    """HTTP + corpo de erro da Graph API -> Problema com estado e motivo em texto fixo (nunca ecoa a resposta)."""
    erro = corpo.get('error') if isinstance(corpo, dict) else None
    erro = erro if isinstance(erro, dict) else {}
    codigo, sub = erro.get('code'), erro.get('error_subcode')
    if status == 429 or status >= 500 or erro.get('is_transient') or codigo in TEMPORARIOS:
        return Problema('transitorio', 'A Meta respondeu com limite de chamadas ou falha temporária.')
    if sub in SUBCODIGOS:
        return Problema(*SUBCODIGOS[sub])
    if codigo in (102, 190) or status == 401:
        return Problema('revogado', 'A Meta recusou o token (autorização inválida ou retirada).')
    if codigo in (3, 10) or (isinstance(codigo, int) and 200 <= codigo <= 299) or status == 403:
        return Problema('permissao', 'A Meta recusou a leitura com as permissões atuais do token.')
    return Problema('inconclusivo', f'A Meta devolveu HTTP {status} sem um motivo reconhecido.')


def ler(caminho, parametros, token, conexao=HTTPSConnection):
    """GET na versão do projeto; o token vai só no cabeçalho, nunca na URL nem em mensagem."""
    if not isinstance(token, str) or not re.fullmatch(r'[!-~]{8,}', token):
        raise Problema('configuracao', 'O segredo META_PAGE_TOKEN está vazio ou malformado.')
    base = urlsplit(meta.GRAPH)
    c = conexao(base.hostname, timeout=20)
    try:
        c.request('GET', f'{base.path}/{caminho}?{urlencode(parametros)}',
                  headers={'Authorization': f'Bearer {token}'})
        r = c.getresponse()
        try:
            corpo = json.loads(r.read())
        except (ValueError, UnicodeError):
            corpo = None
        if r.status != 200 or (isinstance(corpo, dict) and 'error' in corpo):
            raise classificar(r.status, corpo)
        if not isinstance(corpo, dict):
            raise Problema('inconclusivo', 'A Meta devolveu uma resposta inválida.')
        return corpo
    except (OSError, HTTPException):
        raise Problema('transitorio', 'Conexão com a Meta indisponível.') from None
    finally:
        c.close()


def _dias(epoch, agora):
    return (epoch - agora) / 86400 if epoch else None


def diagnosticar(env, agora=None, conexao=HTTPSConnection):
    """Lê o segredo de publicação e devolve {'estado', 'motivo', 'detalhes'} sem dado sensível."""
    agora = agora if agora is not None else datetime.now(timezone.utc).timestamp()
    token, pagina, ig = env.get('META_PAGE_TOKEN'), env.get('META_PAGE_ID'), env.get('META_IG_ID')
    detalhes = {}
    try:
        if not token:
            raise Problema('configuracao', 'O segredo META_PAGE_TOKEN não está configurado no motor.')
        if not numero(pagina) or not numero(ig):
            raise Problema('configuracao', 'Os segredos META_PAGE_ID e META_IG_ID precisam conter só dígitos.')
        eu = ler('me', {'fields': 'id,category'}, token, conexao)
        if eu.get('id') != pagina or not eu.get('category'):
            raise Problema('identidade', 'O token não se identifica como a Página registrada em META_PAGE_ID.')
        detalhes['pagina'] = 'confirmada'
        vinculo = ler(pagina, {'fields': 'instagram_business_account'}, token, conexao)
        if (vinculo.get('instagram_business_account') or {}).get('id') != ig:
            raise Problema('identidade', 'O Instagram vinculado à Página não é o registrado em META_IG_ID.')
        detalhes['instagram'] = 'vinculado'
        ler(f'{ig}/content_publishing_limit', {'fields': 'quota_usage'}, token, conexao)
        detalhes['publicacao'] = 'permissão de publicar confirmada sem publicar'
        try:   # a validade é complementar: um token de Página nem sempre pode se inspecionar
            dados = ler('debug_token', {'input_token': token}, token, conexao).get('data') or {}
        except Problema as p:
            if p.estado != 'transitorio':
                detalhes['validade'] = 'não informada pela Meta para este tipo de token'
                dados = {}
            else:
                raise
        if dados:
            if dados.get('is_valid') is False:
                raise Problema('revogado', 'A inspeção da Meta marcou o token como inválido.')
            detalhes['tipo'] = str(dados.get('type') or 'não informado')
            expira, acesso = dados.get('expires_at') or 0, dados.get('data_access_expires_at') or 0
            detalhes['expira'] = 'nunca' if not expira else datetime.fromtimestamp(expira, timezone.utc).date().isoformat()
            if acesso:
                detalhes['acesso_a_dados_ate'] = datetime.fromtimestamp(acesso, timezone.utc).date().isoformat()
            if expira and expira <= agora:
                raise Problema('expirado', 'O token passou da data de validade.')
            restam = [d for d in (_dias(expira, agora), _dias(acesso, agora)) if d is not None]
            if restam and min(restam) <= AVISO_DIAS:
                return {'estado': 'atencao', 'detalhes': detalhes,
                        'motivo': f'A autorização vence em {max(0, int(min(restam)))} dia(s).'}
        return {'estado': 'ok', 'motivo': 'Token de publicação válido, Página e Instagram confirmados.',
                'detalhes': detalhes}
    except Problema as p:
        return {'estado': p.estado, 'motivo': p.motivo, 'detalhes': detalhes}


def acao(estado, env=None):
    """O que só o titular pode fazer, com o link oficial ou a interface preparada."""
    url = servico(env)
    if url:
        renovar = url + '/renovar'
        if estado in ('atencao', 'expirado', 'revogado', 'permissao'):
            return ('Abrir o link de renovação no celular e tocar em Continuar na tela da Meta. O serviço troca o '
                    'código, valida e grava o novo token sozinho, sem computador nem comandos.', renovar)
        if estado == 'conta':
            return ('Entrar no Facebook e concluir a verificação que a Meta pedir. Depois, abrir o link de renovação '
                    'no celular: ' + renovar, FACEBOOK)
        if estado == 'identidade':
            return ('Abrir o link de renovação no celular e, na tela da Meta, selecionar a Página e o Instagram do '
                    'canal.', renovar)
        return ('Abrir o painel do serviço no celular e conferir a configuração.', url + '/configurar')
    if estado in ('atencao', 'expirado', 'revogado', 'permissao'):
        return ('Rodar ' + FERRAMENTA + ' e clicar em Continuar na tela de autorização da Meta. A ferramenta faz o '
                'resto: troca o código, valida e grava o novo token.', 'https://www.facebook.com/dialog/oauth (aberta '
                'pela própria ferramenta)')
    if estado == 'conta':
        return ('Entrar no Facebook e concluir a verificação que a Meta pedir. Depois, rodar ' + FERRAMENTA + '.',
                FACEBOOK)
    if estado == 'identidade':
        return ('Rodar ' + FERRAMENTA + ' e, na tela da Meta, selecionar a Página e o Instagram do canal.',
                INTEGRACOES)
    return ('Conferir os segredos META_PAGE_TOKEN, META_PAGE_ID e META_IG_ID do motor rodando ' + FERRAMENTA + '.',
            'https://github.com/historias-da-tronqueira/motor/settings/secrets/actions')


def solicitacao(resultado):
    """Texto único para o titular: só existe quando a recuperação automática não é possível."""
    estado = resultado['estado']
    if estado not in PRECISA_TITULAR:
        return None
    fazer, link = acao(estado)
    consequencia = ('Nada para ainda; sem a reautorização, as publicações no Facebook e no Instagram param no '
                    'vencimento.' if estado == 'atencao' else
                    'As publicações no Facebook e no Instagram estão suspensas; YouTube e o resto seguem normais.')
    return '\n'.join([
        f'## Meta: autorização necessária ({ESTADOS[estado]})', '',
        f'**Motivo:** {resultado["motivo"]}',
        f'**Sua ação:** {fazer}',
        f'**Link oficial:** {link}',
        f'**Se não autorizar:** {consequencia}',
        '**Depois:** a verificação diária confirma sozinha a nova credencial e fecha este aviso; as publicações '
        'voltam na próxima rodada, sem outro passo seu.', ''])


def relatorio(resultado):
    linhas = ['## Meta · token de publicação', '', f"**Estado:** {ESTADOS[resultado['estado']]}",
              f"**Diagnóstico:** {resultado['motivo']}"]
    linhas += [f'- {k}: {v}' for k, v in resultado['detalhes'].items()]
    pedido = solicitacao(resultado)
    if pedido:
        linhas += ['', pedido]
    elif resultado['estado'] == 'transitorio':
        linhas += ['', 'Nenhuma ação sua: a próxima verificação diária tenta de novo.']
    return '\n'.join(linhas) + '\n'
