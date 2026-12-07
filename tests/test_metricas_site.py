from datetime import date
from pathlib import Path
import importlib.util

spec = importlib.util.spec_from_file_location('metricas_script', Path(__file__).resolve().parents[1] / 'scripts' / 'metricas.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def test_relatorio_site_soma_o_site_e_lista_origens():
    pedidos = []

    def get(url, params, tk):
        pedidos.append(params)
        return {'rows': [['https://historias-da-tronqueira.github.io/episodios/x.html', 7, 30],
                         ['br.pinterest.com', 4, 12], ['historias-da-tronqueira.github.io', 2, 5]]}
    md = m.relatorio_site(None, 'tk', date(2026, 12, 14), get=get)
    assert 'Pelo site do canal: 9 visualizações' in md and 'br.pinterest.com: 4' in md
    assert pedidos[0]['filters'] == 'insightTrafficSourceType==EXT_URL'
    assert pedidos[0]['endDate'] == '2026-12-12' and pedidos[0]['startDate'] == '2026-12-06'


def test_relatorio_site_sem_dados():
    assert 'Nenhuma visualização' in m.relatorio_site(None, 'tk', date(2026, 12, 14), get=lambda *a: {'rows': []})
