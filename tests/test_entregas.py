"""Entrega confirmada nas redes: recibo por post e rede, a partir da leitura do Metricool e da coleta do Windsor."""
import json
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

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


# --- Instagram e Facebook pelo Windsor: agenda contra o que está no ar ---

def item(ep, n, dia, hora, titulo, redes=None):
    i = {'episodio': ep, 'arquivo': f'corte_{n}.mp4', 'dia': dia, 'hora': hora, 'titulo': f'{titulo} #shorts'}
    return {**i, 'redes': redes} if redes else i


def no_ar(rede, pid, quando_utc, titulo):
    return {'plataforma': rede, 'post_id': pid, 'publicado_em': quando_utc,
            'texto': f'{titulo}. A história completa está no canal Histórias da Tronqueira (link no perfil).'}


def janela(agora='2026-12-13T19:47:00'):
    a = datetime.fromisoformat(agora).replace(tzinfo=E.FUSO)
    return a, datetime(2026, 12, 9, 0, 0, tzinfo=E.FUSO), datetime(2026, 12, 13, 23, 59, tzinfo=E.FUSO)


def por_chave(recibos):
    return {(r['episodio'], r['corte'], r['rede']): r for r in recibos}


def test_corte_no_ar_e_entregue_e_o_que_ninguem_publicou_aparece_como_atrasado():
    agenda = [item('EP-0009', 2, '2026-12-10', '12:00', 'Ela deu tudo o que tinha')]
    posts = [no_ar('instagram', 'ig1', '2026-12-10T15:07:00Z', 'Ela deu tudo o que tinha'),
             no_ar('facebook', 'fb9', '2026-12-10T15:07:00Z', 'Outra peça')]
    r = por_chave(E.conciliar_agenda(agenda, posts, *janela())[0])
    assert r[('EP-0009', 'corte_2', 'instagram')]['situacao'] == 'entregue'
    assert r[('EP-0009', 'corte_2', 'instagram')]['id_nativo'] == 'ig1'
    assert r[('EP-0009', 'corte_2', 'facebook')]['situacao'] == 'atrasado'
    assert 'PROBLEMA ATRASADO: facebook EP-0009 corte_2' in E.resumo(list(r.values()))


def test_reposicao_marcada_segura_o_alarme_ate_a_nova_vaga_passar():
    agenda = [item('EP-0009', 2, '2026-12-10', '12:00', 'Ela deu tudo o que tinha'),
              item('EP-0009', 2, '2026-12-13', '21:00', 'Ela deu tudo o que tinha', ['fb'])]
    posts = [no_ar('facebook', 'x', '2026-12-09T15:00:00Z', 'Outra'), no_ar('instagram', 'y', '2026-12-09T15:00:00Z', 'Outra')]
    antes = por_chave(E.conciliar_agenda(agenda, posts, *janela())[0])[('EP-0009', 'corte_2', 'facebook')]
    assert antes['situacao'] == 'pendente' and 'remarcado' in antes['detalhe']
    depois = por_chave(E.conciliar_agenda(agenda, posts, *janela('2026-12-13T23:00:00'))[0])
    assert depois[('EP-0009', 'corte_2', 'facebook')]['situacao'] == 'atrasado'


def test_reposicao_so_no_facebook_nao_cria_vaga_no_instagram():
    agenda = [item('EP-0003', 2, '2026-12-13', '21:00', 'Ninguém ouviu a porta', ['fb'])]
    posts = [no_ar('facebook', 'x', '2026-12-09T15:00:00Z', 'Outra'), no_ar('instagram', 'y', '2026-12-09T15:00:00Z', 'Outra')]
    assert [r['rede'] for r in E.conciliar_agenda(agenda, posts, *janela())[0]] == ['facebook']


def test_titulo_inteiro_decide_e_nao_so_a_primeira_frase():
    agenda = [item('EP-0005', 2, '2026-12-12', '18:00', 'Ela sumiu. O endereço levou a um muro', ['ig'])]
    posts = [no_ar('instagram', 'ig1', '2026-12-12T21:10:00Z', 'Ela sumiu. O taxista voltou sozinho')]
    assert E.conciliar_agenda(agenda, posts, *janela())[0][0]['situacao'] == 'atrasado'


def test_mesmo_corte_duas_vezes_na_rede_e_duplicado():
    agenda = [item('EP-0011', 1, '2026-12-11', '12:00', 'Sete anos acorrentado', ['ig'])]
    posts = [no_ar('instagram', 'a', '2026-12-11T15:10:00Z', 'Sete anos acorrentado'),
             no_ar('instagram', 'b', '2026-12-11T15:40:00Z', 'Sete anos acorrentado')]
    r = E.conciliar_agenda(agenda, posts, *janela())[0]
    assert E.problemas(r) == r and r[0]['duplicado_de'] == 'a' and 'a, b' in r[0]['detalhe']


def test_rede_sem_leitura_vira_aviso_e_nao_alarme():
    agenda = [item('EP-0011', 1, '2026-12-11', '12:00', 'Sete anos acorrentado')]
    recibos, avisos = E.conciliar_agenda(agenda, [no_ar('instagram', 'a', '2026-12-11T15:10:00Z', 'Sete anos acorrentado')],
                                         *janela())
    assert [r['rede'] for r in recibos] == ['instagram']
    assert any('facebook NÃO CONFERIDO' in a for a in avisos)


def test_post_ja_conferido_pelo_metricool_nao_conta_duas_vezes():
    agenda = [item('EP-0011', 1, '2026-12-11', '12:00', 'Sete anos acorrentado', ['ig'])]
    posts = [no_ar('instagram', 'a', '2026-12-11T15:10:00Z', 'Sete anos acorrentado')]
    metricool = [{'rede': 'instagram', 'titulo': 'sete anos acorrentado', 'situacao': 'entregue',
                  'agendado_para': '2026-12-11T12:05:00-03:00'}]
    assert E.conciliar_agenda(agenda, posts, *janela(), metricool)[0] == []


def test_script_confere_quatro_dias_e_grava_o_recibo_da_agenda(tmp_path):
    (tmp_path / 'posts.json').write_text('[]')
    (tmp_path / 'redes.json').write_text(json.dumps([no_ar('facebook', 'x', '2026-12-09T15:00:00Z', 'Outra')]))
    (tmp_path / 'agenda.json').write_text(json.dumps([item('EP-0009', 2, '2026-12-10', '12:00', 'Ela deu tudo', ['fb'])]))
    script = Path(__file__).resolve().parents[1] / 'scripts' / 'conciliar_entregas.py'
    saida = subprocess.run([sys.executable, str(script), '--banco', 'b.db', '--arquivo', 'posts.json', '--redes',
                            'redes.json', '--agenda', 'agenda.json', '--agora', '2026-12-13T19:47:00-03:00'],
                           cwd=tmp_path, capture_output=True, text=True, check=True).stdout
    assert 'de 2026-12-09 a 2026-12-13' in saida and 'PROBLEMA ATRASADO: facebook EP-0009 corte_2' in saida
    con = sqlite3.connect(tmp_path / 'b.db')
    assert con.execute('SELECT metricool_id, situacao FROM entregas_redes').fetchall() == [('windsor:EP-0009:corte_2',
                                                                                           'atrasado')]
