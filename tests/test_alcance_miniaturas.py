import sqlite3
from datetime import date
from unittest.mock import Mock
from urllib.error import HTTPError

import unittest

from scripts.rotacionar_miniaturas import gravar_janela
from tronqueira import experimentos
from tronqueira.alcance_miniaturas import AlcanceMiniaturas

ESTREIA = date(2026, 11, 27)
HOJE = date(2026, 12, 3)


def gravar(con, fonte):
    gravar_janela(con, fonte, 'vid', 'A', 1, 'retrato', ESTREIA, HOJE)


class TestAlcance(unittest.TestCase):
    def test_relatorios_diarios_ponderados_revisados_e_sem_duplicacao(self):
        def get(url, params, token):
            if url.endswith('/jobs'):
                if 'pageToken' not in params:
                    return {'nextPageToken': 'pagina2'}
                return {'jobs': [{'id': 'alcance', 'reportTypeId': 'channel_reach_basic_a1'}]}
            assert url.endswith('/jobs/alcance/reports')
            inicio = params['startTimeAtOrAfter']
            assert inicio.endswith('T08:00:00Z')
            dia = inicio[:10]
            return {'reports': [
                {'startTime': inicio, 'createTime': '2026-12-02T00:00:00Z', 'downloadUrl': dia},
                {'startTime': inicio, 'createTime': '2026-12-01T00:00:00Z', 'downloadUrl': 'substituido'},
            ]}

        def baixar(dia, token):
            imp, ctr = {'2026-11-27': (100, 5), '2026-11-28': (300, 1), '2026-11-29': (0, 0)}[dia]
            return ('date,video_id,video_thumbnail_impressions,video_thumbnail_impressions_ctr\n'
                    f'{dia},vid,{imp},{ctr}\n{dia},outro,900,90\n')

        fonte = AlcanceMiniaturas('teste', get, Mock(side_effect=baixar))
        con = sqlite3.connect(':memory:')
        experimentos.preparar(con)
        gravar(con, fonte)
        gravar(con, fonte)
        assert con.execute('SELECT impressoes, ctr FROM miniaturas_janelas').fetchall() == [(400, 2)]
        assert fonte.baixar.call_count == 3


    def test_sem_acesso_ou_relatorio_nao_grava_zero(self):
        for resposta in ({'jobs': []}, HTTPError('jobs', 403, 'Forbidden', {}, None)):
            with self.subTest(resposta=resposta):
                get = Mock(side_effect=[resposta])
                con = sqlite3.connect(':memory:')
                experimentos.preparar(con)
                gravar(con, AlcanceMiniaturas('teste', get))
                self.assertEqual(con.execute('SELECT count(*) FROM miniaturas_janelas').fetchone(), (0,))


    def test_janela_incompleta_continua_pendente(self):
        fonte = AlcanceMiniaturas('teste')
        fonte._dia = Mock(side_effect=[{'vid': (100, 5)}, {}])
        assert fonte.janela('vid', ESTREIA, date(2026, 11, 29)) is None
