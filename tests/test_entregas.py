"""Entrega confirmada nas redes: recibo por post e rede, a partir da leitura do Metricool."""
import sqlite3
from datetime import datetime

from tronqueira import entregas as E

AGORA = datetime(2026, 12, 4, 19, 47, tzinfo=E.FUSO)


def post(mid, quando, *provs):
    return {'id': mid, 'publicationDate': {'dateTime': quando, 'timezone': 'America/Sao_Paulo'},
            'providers': list(provs)}


# forma real devolvida pelo getScheduledPosts em 04/12/2026 (resumida)
POSTS = [
    post(453972781, '2026-12-04T12:05:00', {'network': 'facebook', 'id': '1479599670212888', 'status': 'PUBLISHED',
                                            'publicUrl': 'https://facebook.com/reel/1479599670212888',
                                            'detailedStatus': 'Published'}),
    post(453973696, '2026-12-04T18:05:00', {'network': 'facebook', 'status': 'PENDING', 'detailedStatus': 'Pending'}),
    post(453975550, '2026-12-04T20:30:00', {'network': 'pinterest', 'status': 'PENDING', 'detailedStatus': 'Pending'}),
    post(448543465, '2026-12-04T12:05:00',
         {'network': 'tiktok', 'id': '7715465799053462805', 'status': 'PUBLISHED',
          'publicUrl': 'https://www.tiktok.com/@historiasdatronqueira/video/7715465799053462805'},
         {'network': 'threads', 'status': 'ERROR', 'detailedStatus': 'Media processing failed'}),
]
DIST = {'453972781': {'data': '2026-12-04', 'hora': '12:05', 'episodio': 'EP-0004', 'corte': 'corte_3',
                      'redes': ['facebook']},
        '453973696': {'data': '2026-12-04', 'hora': '18:05', 'episodio': 'EP-0007', 'corte': 'corte_1',
                      'redes': ['facebook']},
        '453974000': {'data': '2026-12-04', 'hora': '12:05', 'episodio': 'EP-0005', 'corte': 'corte_1',
                      'redes': ['instagram']}}


def test_cada_rede_tem_o_seu_recibo():
    r = {(x['metricool_id'], x['rede']): x for x in E.conciliar(POSTS, AGORA, DIST)}
    assert r[('453972781', 'facebook')]['situacao'] == 'entregue'
    assert r[('453972781', 'facebook')]['id_nativo'] == '1479599670212888'
    assert r[('453972781', 'facebook')]['episodio'] == 'EP-0004'
    assert r[('453973696', 'facebook')]['situacao'] == 'atrasado'        # 18h05 + 30 min < 19h47 e ainda PENDING
    assert r[('453975550', 'pinterest')]['situacao'] == 'pendente'       # 20h30 ainda não chegou
    assert r[('448543465', 'tiktok')]['situacao'] == 'entregue'
    assert r[('448543465', 'threads')]['situacao'] == 'falhou'           # multi-destino: uma rede falhou, a outra não
    assert r[('453974000', 'instagram')]['situacao'] == 'sumiu'          # registrado, mas o Metricool não devolveu


def test_published_sem_id_nem_url_nao_conta_como_entregue():
    p = [post(1, '2026-12-04T12:05:00', {'network': 'instagram', 'status': 'PUBLISHED'})]
    assert E.conciliar(p, AGORA)[0]['situacao'] == 'falhou'


def test_entrega_confirmada_nao_volta_atras_e_problemas_sao_listados():
    con = sqlite3.connect(':memory:')
    E.gravar(con, E.conciliar(POSTS, AGORA, DIST), AGORA)
    depois = [post(453972781, '2026-12-04T12:05:00', {'network': 'facebook', 'status': 'PENDING'})]
    E.gravar(con, E.conciliar(depois, AGORA), AGORA)
    assert con.execute("SELECT situacao FROM entregas_redes WHERE metricool_id='453972781'").fetchone() == ('entregue',)
    probs = E.problemas(E.conciliar(POSTS, AGORA, DIST))
    assert {(p['rede'], p['situacao']) for p in probs} == {('facebook', 'atrasado'), ('threads', 'falhou'),
                                                          ('instagram', 'sumiu')}
    texto = E.resumo(E.conciliar(POSTS, AGORA, DIST))
    assert 'PROBLEMA ATRASADO: facebook EP-0007 corte_1' in texto and 'PROBLEMA SUMIU: instagram EP-0005' in texto


def test_registro_da_distribuicao_le_a_tabela(tmp_path):
    md = tmp_path / 'distribuicao.md'
    md.write_text('# x\n\n| Data | Hora | Episódio | Corte | Redes | ID Metricool |\n| --- | --- | --- | --- | --- | --- |\n'
                  '| 2026-12-05 | 12:05 | EP-0005 | corte_1 | instagram, facebook | 453974893 |\n', encoding='utf-8')
    assert E.registro_da_distribuicao(md) == {'453974893': {'data': '2026-12-05', 'hora': '12:05', 'episodio': 'EP-0005',
                                                            'corte': 'corte_1', 'redes': ['instagram', 'facebook']}}


def test_compactar_guarda_so_o_necessario():
    c = E.compactar([{**POSTS[0], 'text': 'A rainha de Sevilha. A história completa...', 'media': ['u']}])
    assert c == [{'id': 453972781, 'publicationDate': POSTS[0]['publicationDate'], 'titulo': 'a rainha de sevilha',
                  'providers': [{'network': 'facebook', 'status': 'PUBLISHED', 'id': '1479599670212888',
                                 'publicUrl': 'https://facebook.com/reel/1479599670212888',
                                 'detailedStatus': 'Published'}]}]


def test_fora_do_periodo_nao_vira_sumiu():
    dist = {'1': {'data': '2026-12-01', 'hora': '12:05', 'episodio': 'EP-0001', 'corte': 'corte_1',
                  'redes': ['tiktok']}}
    assert E.conciliar([], AGORA, dist, desde=datetime(2026, 12, 3, tzinfo=E.FUSO)) == []


def test_mesmo_titulo_duas_vezes_na_mesma_rede_no_mesmo_dia():
    a = {**post(1, '2026-12-05T12:05:00', {'network': 'tiktok', 'status': 'PENDING'}), 'text': 'O orixá que largou o martelo. A história'}
    b = {**post(2, '2026-12-05T18:05:00', {'network': 'tiktok', 'status': 'PENDING'},
                {'network': 'instagram', 'status': 'PENDING'}), 'text': 'O orixá que largou o martelo. Assista'}
    probs = E.problemas(E.conciliar([a, b], AGORA))
    assert [(p['metricool_id'], p['rede'], p['duplicado_de']) for p in probs] == [('2', 'tiktok', '1')]
    assert 'PROBLEMA DUPLICADO: tiktok post 2' in E.resumo(E.conciliar([a, b], AGORA))
