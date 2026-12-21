import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

spec = importlib.util.spec_from_file_location('radar', Path(__file__).resolve().parents[1] / 'scripts' / 'radar_demanda.py')
radar = importlib.util.module_from_spec(spec)
spec.loader.exec_module(radar)

AGORA = datetime(2026, 12, 5, tzinfo=timezone.utc)


def _video(vid, titulo, views, categoria='24', dur='PT20M', canal='c1', anos=2.0):
    pub = (AGORA - timedelta(days=int(anos * 365))).isoformat().replace('+00:00', 'Z')
    return {'id': vid, 'snippet': {'title': titulo, 'channelTitle': 'Canal ' + canal, 'channelId': canal,
                                   'categoryId': categoria, 'publishedAt': pub},
            'statistics': {'viewCount': str(views)}, 'contentDetails': {'duration': dur}}


def test_ficcao_original_nunca_e_medida_mesmo_com_protagonista():
    # F12: o protagonista "Dois irmãos" passava antes da categoria e achava filmes e resumos de livro
    assert radar.consulta('Dois irmãos', 'Dois irmãos e uma encruzilhada', 'Ficção original') is None
    assert radar.consulta('Exu Tranca Ruas', 'Exu Tranca Ruas', 'Entidade') == 'história de Exu Tranca Ruas'


def test_filmes_musica_e_trailers_ficam_fora():
    vids = [_video('a', 'Dois Irmãos Juraram Vingança FILME COMPLETO', 1_444_577, categoria='1', dur='PT1H46M'),
            _video('b', 'Dois irmãos e o ponto da encruzilhada', 500, categoria='10'),
            _video('c', 'Dois irmãos trailer oficial', 900, categoria='44'),
            _video('d', 'A história dos dois irmãos na umbanda', 7_300)]
    linhas, fora = radar.filtrar(vids, {v['id']: i for i, v in enumerate(vids)}, ['dois', 'irmaos'], {'c1': 5_000}, AGORA)
    assert [x['titulo'] for x in linhas] == ['A história dos dois irmãos na umbanda']
    assert fora == {'Filmes e animação': 1, 'Música': 1, 'Trailers': 1}


def test_um_video_com_mais_de_60_por_cento_marca_sinal_concentrado():
    base = {'canal': 'x', 'anos': 2, 'min': 20, 'titulo': 't', 'categoria': '24', 'views': 0}
    concentrado = radar.metricas([{**base, 'views_dia': 70, 'inscritos': 1_000}, {**base, 'views_dia': 30, 'inscritos': 1_000}])
    espalhado = radar.metricas([{**base, 'views_dia': 50, 'inscritos': 1_000}, {**base, 'views_dia': 50, 'inscritos': 1_000}])
    assert concentrado['sinal'] == 'concentrado' and concentrado['concentracao'] == 0.7
    assert espalhado['sinal'] == 'ok'


def test_inscritos_ocultos_nao_contam_como_canal_pequeno():
    base = {'canal': 'x', 'anos': 2, 'min': 20, 'titulo': 't', 'categoria': '24', 'views': 0}
    m = radar.metricas([{**base, 'views_dia': 50, 'inscritos': None}, {**base, 'views_dia': 50, 'inscritos': 500_000}])
    assert m['espaco'] == 0 and m['desconhecidos'] == 1 and m['procura'] == 100
    assert radar._inscritos({'statistics': {'hiddenSubscriberCount': True}}) is None
    assert radar._inscritos({'statistics': {'subscriberCount': '1200'}}) == 1200


def test_sem_resultado_so_e_refeito_depois_de_30_dias():
    v = radar.VERSAO
    assert radar.precisa_medir(None, AGORA)
    assert radar.precisa_medir({'versao': v - 1, 'videos': 5}, AGORA)
    assert not radar.precisa_medir({'versao': v, 'videos': 5, 'medido_em': (AGORA - timedelta(days=20)).isoformat()}, AGORA)
    # 21/12: a pesquisa não para; medida com 21 dias volta para a fila
    assert radar.precisa_medir({'versao': v, 'videos': 5, 'medido_em': (AGORA - timedelta(days=21)).isoformat()}, AGORA)
    recente = {'versao': v, 'videos': 0, 'medido_em': (AGORA - timedelta(days=10)).isoformat()}
    antigo = {'versao': v, 'videos': 0, 'medido_em': (AGORA - timedelta(days=31)).isoformat()}
    assert not radar.precisa_medir(recente, AGORA)
    assert radar.precisa_medir(antigo, AGORA)
    assert radar.precisa_medir({'versao': v, 'videos': 0}, AGORA)   # v2 sem data: refaz


def test_relatorio_poe_concentrado_no_fim_e_lista_sem_resultado():
    v = radar.VERSAO
    pautas = [{'pauta_id': 'I01', 'titulo': 'Oxalufã', 'linha': 'Orixás', 'consulta': 'história de Oxalufã'},
              {'pauta_id': 'E01', 'titulo': 'Exu Tranca Ruas', 'linha': 'Exus', 'consulta': 'história de Exu Tranca Ruas'},
              {'pauta_id': 'T01', 'titulo': 'Tema vazio', 'linha': 'Temas', 'consulta': 'Tema vazio'}]
    m = lambda nota, sinal: {'versao': v, 'videos': 3, 'nota': nota, 'sinal': sinal, 'concentracao': 0.85 if sinal != 'ok' else 0.4,
                             'procura': 100, 'espaco': 0.5, 'idade': 2, 'top': [], 'consulta': 'q'}
    medidas = {'história de Oxalufã': m(8.4, 'concentrado'), 'história de Exu Tranca Ruas': m(6.3, 'ok'),
               'Tema vazio': {'versao': v, 'videos': 0, 'medido_em': AGORA.isoformat()}}
    texto = radar.relatorio(pautas, medidas)
    assert texto.index('E01 Exu Tranca Ruas') < texto.index('I01 Oxalufã')
    assert 'concentrado (85%)' in texto
    assert 'Sem resultado útil (1' in texto and 'Tema vazio' in texto
