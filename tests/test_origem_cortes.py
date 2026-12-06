from datetime import date
import sqlite3

from urllib.error import URLError

from scripts.metricas import relatorio_origem_cortes
from tronqueira import metricas


def test_origem_de_cortes_na_coorte():
    con = sqlite3.connect(':memory:')
    metricas.preparar(con)
    for vid, titulo, dia, curto in [('L', 'Longo', '2026-11-20', 0), ('X', 'Outro', '2026-11-19', 0),
                                    ('N', 'Novo', '2026-11-21', 0), ('A', 'Antigo', '2026-11-13', 0),
                                    ('S', 'Iansã #shorts', '2026-11-19', 1)]:
        con.execute('INSERT INTO videos_canal VALUES (?,?,?,?,?)', (vid, titulo, dia, 60, curto))

    def get(url, p, tk):
        assert p['maxResults'] == 25 and p['sort'] == '-views'
        if p['filters'].startswith('video==X;'):
            raise URLError('indisponível')
        assert p['filters'] == 'video==L;insightTrafficSourceType==RELATED_VIDEO'
        assert (p['startDate'], p['endDate']) == ('2026-11-20', '2026-11-27')
        return {'rows': [['EXTERNO', 100], ['S', 3]]}

    md = relatorio_origem_cortes(con, '', date(2026, 11, 29), get)
    assert 'S → L: 3' in md and 'EXTERNO' not in md and 'X: consulta indisponível' in md
    vazio = relatorio_origem_cortes(con, '', date(2026, 11, 29), lambda *_: {})
    assert 'nenhum corte próprio identificado' in vazio
