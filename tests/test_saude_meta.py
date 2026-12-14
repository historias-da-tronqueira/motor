"""Saúde do token de publicação da Meta: respostas simuladas e token fictício. Nada sai para a rede."""
import io
import json
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

from scripts import saude_meta as script
from tronqueira import saude_meta as saude

RAIZ = Path(__file__).resolve().parents[1]
TOKEN = 'FAKE-token-de-pagina-para-teste-0001'
PAG, IG = '1200', '3400'
AGORA = 1_765_000_000
ENV = {'META_PAGE_TOKEN': TOKEN, 'META_PAGE_ID': PAG, 'META_IG_ID': IG}


def erro(codigo, sub=None, status=400):
    return status, {'error': {'code': codigo, **({'error_subcode': sub} if sub else {})}}


class MetaFalsa:
    """Conexão HTTPS falsa: responde pela rota e registra método, caminho e cabeçalhos."""

    def __init__(self, **troca):
        self.pedidos = []
        self.rotas = {
            'me': (200, {'id': PAG, 'category': 'Criador'}),
            PAG: (200, {'id': PAG, 'instagram_business_account': {'id': IG}}),
            f'{IG}/content_publishing_limit': (200, {'data': [{'quota_usage': 1}]}),
            'debug_token': (200, {'data': {'is_valid': True, 'type': 'PAGE', 'expires_at': 0,
                                           'data_access_expires_at': AGORA + 60 * 86400}}),
        }
        self.rotas.update(troca)

    def __call__(self, host, timeout):
        self.host = host
        return self

    def request(self, metodo, alvo, headers=None):
        partes = urlsplit(alvo)
        self.pedidos.append((metodo, alvo, headers or {}))
        self.atual = self.rotas[partes.path.split('/', 2)[2]]

    def getresponse(self):
        status, corpo = self.atual
        return SimpleNamespace(status=status, read=lambda: json.dumps(corpo).encode())

    def close(self):
        pass


def diagnosticar(env=ENV, **troca):
    m = MetaFalsa(**troca)
    return saude.diagnosticar(env, agora=AGORA, conexao=m), m


class Classificacao(unittest.TestCase):
    def test_subcodigos_e_codigos_viram_estados_distintos(self):
        casos = {(190, 458): 'revogado', (190, 459): 'conta', (190, 460): 'revogado', (190, 463): 'expirado',
                 (190, 464): 'conta', (190, 467): 'revogado', (190, 492): 'revogado', (190, None): 'revogado',
                 (10, None): 'permissao', (200, None): 'permissao', (4, None): 'transitorio',
                 (17, None): 'transitorio', (613, None): 'transitorio', (999, None): 'inconclusivo'}
        for (codigo, sub), estado in casos.items():
            with self.subTest(codigo=codigo, sub=sub):
                self.assertEqual(saude.classificar(*erro(codigo, sub)).estado, estado)
        self.assertEqual(saude.classificar(500, None).estado, 'transitorio')
        self.assertEqual(saude.classificar(429, None).estado, 'transitorio')


class Diagnostico(unittest.TestCase):
    def test_tudo_certo(self):
        r, m = diagnosticar()
        self.assertEqual(r['estado'], 'ok')
        self.assertEqual(r['detalhes']['expira'], 'nunca')
        self.assertIsNone(saude.solicitacao(r))

    def test_token_so_no_cabecalho_e_so_leitura(self):
        _, m = diagnosticar()
        for metodo, alvo, cabecalhos in m.pedidos:
            self.assertEqual(metodo, 'GET')
            self.assertEqual(cabecalhos, {'Authorization': f'Bearer {TOKEN}'})
            self.assertNotIn('publish', alvo.replace('publishing_limit', ''))
            self.assertNotIn('permissions', alvo)
        # o debug_token leva o token na consulta, para a própria Meta, por HTTPS; nada mais leva
        self.assertEqual([a for _, a, _ in m.pedidos if TOKEN in a and 'debug_token' not in a], [])
        self.assertEqual(m.host, 'graph.facebook.com')

    def test_vencimento_proximo_do_acesso_a_dados_pede_reautorizacao_antes(self):
        r, _ = diagnosticar(debug_token=(200, {'data': {'is_valid': True, 'expires_at': 0,
                                                        'data_access_expires_at': AGORA + 5 * 86400}}))
        self.assertEqual(r['estado'], 'atencao')
        self.assertIn('5 dia', r['motivo'])
        self.assertIn('Continuar', saude.solicitacao(r))

    def test_expiracao_revogacao_permissao_e_conta(self):
        casos = {'expirado': erro(190, 463), 'revogado': erro(190, 458), 'permissao': erro(10),
                 'conta': erro(190, 459)}
        for estado, resposta in casos.items():
            with self.subTest(estado=estado):
                r, _ = diagnosticar(me=resposta)
                self.assertEqual(r['estado'], estado)
                self.assertTrue(saude.solicitacao(r))
        r, _ = diagnosticar(debug_token=(200, {'data': {'is_valid': True, 'expires_at': AGORA - 1}}))
        self.assertEqual(r['estado'], 'expirado')
        r, _ = diagnosticar(**{f'{IG}/content_publishing_limit': erro(10)})
        self.assertEqual(r['estado'], 'permissao')

    def test_falha_temporaria_nao_aciona_o_titular(self):
        r, _ = diagnosticar(me=erro(4))
        self.assertEqual(r['estado'], 'transitorio')
        self.assertIsNone(saude.solicitacao(r))
        r, _ = diagnosticar(debug_token=(503, {}))
        self.assertEqual(r['estado'], 'transitorio')

    def test_identidade_e_configuracao(self):
        r, _ = diagnosticar(me=(200, {'id': '999', 'category': 'x'}))
        self.assertEqual(r['estado'], 'identidade')
        r, _ = diagnosticar(**{PAG: (200, {'id': PAG, 'instagram_business_account': {'id': '777'}})})
        self.assertEqual(r['estado'], 'identidade')
        for env in ({}, {**ENV, 'META_PAGE_ID': 'abc'}, {**ENV, 'META_PAGE_TOKEN': 'curto'}):
            with self.subTest(env=sorted(env)):
                self.assertEqual(diagnosticar(env)[0]['estado'], 'configuracao')

    def test_token_de_pagina_sem_inspecao_propria_continua_ok(self):
        r, _ = diagnosticar(debug_token=erro(100))
        self.assertEqual(r['estado'], 'ok')
        self.assertIn('validade', r['detalhes'])

    def test_nenhum_texto_carrega_token_ou_id(self):
        for troca in ({}, {'me': erro(190, 458)}, {'debug_token': (200, {'data': {
                'is_valid': True, 'data_access_expires_at': AGORA + 86400}})}):
            r, _ = diagnosticar(**troca)
            texto = saude.relatorio(r) + (saude.solicitacao(r) or '')
            self.assertNotIn(TOKEN, texto)
            self.assertNotIn(PAG, texto)
            self.assertNotIn(IG, texto)

    def test_solicitacao_tem_os_cinco_itens(self):
        r, _ = diagnosticar(me=erro(190, 463))
        pedido = saude.solicitacao(r)
        for item in ('**Motivo:**', '**Sua ação:**', '**Link oficial:**', '**Se não autorizar:**', '**Depois:**'):
            self.assertIn(item, pedido)
        self.assertLess(len(pedido.splitlines()), 10)


class Script(unittest.TestCase):
    def rodar(self, resultados, arquivo):
        fila = list(resultados)
        esperas = []
        original = saude.diagnosticar
        saude.diagnosticar = lambda env: fila.pop(0)
        try:
            with redirect_stdout(io.StringIO()):
                codigo = script.main(['--solicitacao', str(arquivo)], env={}, espera=esperas.append)
        finally:
            saude.diagnosticar = original
        return codigo, esperas

    def test_saidas(self):
        ok = {'estado': 'ok', 'motivo': 'ok', 'detalhes': {}}
        temp = {'estado': 'transitorio', 'motivo': 't', 'detalhes': {}}
        venc = {'estado': 'expirado', 'motivo': 'e', 'detalhes': {}}
        with tempfile.TemporaryDirectory() as d:
            arquivo = Path(d) / 's.md'
            self.assertEqual(self.rodar([venc], arquivo), (3, []))
            self.assertTrue(arquivo.read_text(encoding='utf-8').startswith('## Meta: autorização necessária'))
            self.assertEqual(self.rodar([ok], arquivo)[0], 0)
            self.assertFalse(arquivo.exists())
            self.assertEqual(self.rodar([temp, temp], arquivo), (0, [5]))
            self.assertEqual(self.rodar([temp, venc], arquivo)[0], 3)


class Workflow(unittest.TestCase):
    def test_verificacao_diaria_usa_so_os_tres_segredos_e_abre_um_aviso_unico(self):
        texto = (RAIZ / '.github/workflows/verificar_contas.yml').read_text(encoding='utf-8')
        trecho = texto.split('Saúde do token de publicação da Meta', 1)[1]
        passo, aviso = trecho.split('Solicitar a autorização do titular', 1)
        self.assertIn('continue-on-error: true', passo)
        self.assertEqual(set(re.findall(r'secrets\.([A-Z_]+)', passo)), {'META_PAGE_TOKEN', 'META_PAGE_ID', 'META_IG_ID'})
        self.assertIn('Meta: sua autorização é necessária', aviso)
        self.assertNotIn('upload-artifact', trecho)   # o armazenamento do Actions está cheio
        self.assertNotIn('META_PAGE_TOKEN', aviso)


if __name__ == '__main__':
    unittest.main()


class ServicoNaNuvem(unittest.TestCase):
    """META-AUTO 3.0: com META_AUTO_URL, a solicitação manda para o link do celular, não para o computador."""

    def test_link_de_renovacao_pelo_celular(self):
        env = {'META_AUTO_URL': 'https://meta-auto.exemplo.workers.dev/'}
        for estado in ('atencao', 'expirado', 'revogado', 'permissao', 'identidade'):
            with self.subTest(estado=estado):
                fazer, link = saude.acao(estado, env)
                self.assertEqual(link, 'https://meta-auto.exemplo.workers.dev/renovar')
                self.assertIn('celular', fazer)
                self.assertNotIn('meta_token_manager', fazer)
        self.assertEqual(saude.acao('configuracao', env)[1], 'https://meta-auto.exemplo.workers.dev/configurar')
        self.assertIn('/renovar', saude.acao('conta', env)[0])

    def test_endereco_invalido_cai_na_ferramenta_local(self):
        for url in ('', 'http://meta-auto.exemplo.workers.dev', 'https://x.dev/renovar?a=1', 'javascript:alert(1)'):
            with self.subTest(url=url):
                self.assertIsNone(saude.servico({'META_AUTO_URL': url}))
                self.assertIn('meta_token_manager', saude.acao('expirado', {'META_AUTO_URL': url})[0])

    def test_solicitacao_usa_a_variavel_do_ambiente(self):
        from unittest import mock
        with mock.patch.dict('os.environ', {'META_AUTO_URL': 'https://meta-auto.exemplo.workers.dev'}):
            texto = saude.solicitacao({'estado': 'expirado', 'motivo': 'venceu', 'detalhes': {}})
        self.assertIn('https://meta-auto.exemplo.workers.dev/renovar', texto)
