"""Cota mensal do Metricool, estados de entrega e a fila do TikTok e do Threads."""
import json
import sqlite3
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

import pytest

from tronqueira import cotas as C, entregas as E, fila_redes as F

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
LIMITE = 'You have reached your Metricool account limit.'
T = lambda s: datetime.fromisoformat(s).replace(tzinfo=C.FUSO)  # noqa: E731


def post(i, quando, *redes, status='PUBLISHED', detalhe=None):
    return {'id': i, 'publicationDate': {'dateTime': quando, 'timezone': 'America/Sao_Paulo'},
            'providers': [{'network': r, 'status': status, 'detailedStatus': detalhe} for r in redes]}


@pytest.mark.parametrize('entrada, esperado', [
    (dict(status='PUBLISHED', id_nativo='1'), C.DELIVERED),
    (dict(status='completed', url='https://x'), C.DELIVERED),
    (dict(status='PUBLISHED'), C.UNKNOWN),                                  # publicado sem prova não é entrega
    (dict(status='ERROR', detalhe=LIMITE), C.QUOTA_BLOCKED),
    (dict(status='ERROR', detalhe=LIMITE, http=429), C.QUOTA_BLOCKED),
    (dict(status='ERROR', detalhe='authentication failure'), C.AUTH_REQUIRED),
    (dict(status='ERROR', http=401), C.AUTH_REQUIRED),
    (dict(status='ERROR', http=429), C.FAILED_RETRYABLE),
    (dict(status='ERROR', detalhe='spam_risk_too_many_posts'), C.FAILED_RETRYABLE),
    (dict(status='ERROR', detalhe='Read timed out'), C.UNKNOWN),             # pode ter saído: conferir antes
    (dict(status='ERROR', http=503), C.UNKNOWN),
    (dict(status='ERROR', detalhe='algo novo'), C.UNKNOWN),
    (dict(status='ERROR', detalhe='Request timeout after 24 hours'), C.UNKNOWN),
    (dict(status='ERROR', detalhe='authentication timeout: result unknown'), C.UNKNOWN),
    (dict(status='ERROR', detalhe='rate limit', id_nativo='7721'), C.UNKNOWN),      # erro, mas com ID: algo saiu
    (dict(status='ERROR', detalhe='The post was published but permission to read it was denied'), C.UNKNOWN),
    (dict(status='PENDING', agendado=T('2026-12-25T21:30'), agora=T('2026-12-25T20:00')), C.QUEUED),
    (dict(status='PENDING', agendado=T('2026-12-25T21:30'), agora=T('2026-12-25T22:30')), C.UNKNOWN),
])
def test_estado_de_cada_resposta(entrada, esperado):
    assert C.classificar(**entrada) == esperado


def test_conta_por_rede_e_a_fila_tambem_ocupa():
    posts = [post(i, f'2027-01-{i:02d}T12:05', 'tiktok', 'threads') for i in range(1, 8)]        # 14
    posts.append(post(90, '2027-01-20T12:05', 'pinterest', status='PENDING'))                    # +1 na fila
    r = C.avaliar(posts, T('2027-01-21T12:00'), 3)
    assert (r['publicados'], r['na_fila'], r['saldo'], r['permitido']) == (14, 1, 3, True)
    assert C.avaliar(posts, T('2027-01-21T12:00'), 4)['estado'] == C.QUOTA_BLOCKED


def test_erro_de_cota_fecha_o_mes_inteiro_e_so_ele():
    posts = [post(1, '2026-12-05T18:05', 'tiktok', status='ERROR', detalhe=LIMITE)]
    dez = C.avaliar(posts, T('2026-12-31T23:59'))
    assert not dez['permitido'] and dez['reabre_em'] == '2027-01-01T00:00:00-03:00'
    assert C.avaliar(posts, T('2027-01-01T00:00'))['permitido']


def test_noite_do_ultimo_dia_conta_nos_dois_meses():
    posts = [post(1, '2026-12-31T22:00', 'tiktok')]        # 1º de janeiro em Madri e em UTC
    assert C.uso(posts, '2026-12')['publicados'] == C.uso(posts, '2027-01')['publicados'] == 1


def test_virada_de_dezembro_e_de_mes_comum():
    assert C.virada('2026-12') == T('2027-01-01T00:00') and C.virada('2027-02') == T('2027-03-01T00:00')


def porteiro(tmp_path, dados, *extra, de='2026-11-30', ate='2026-12-31', para='2026-12-26T20:30'):
    if dados is not None:
        (tmp_path / 'p.json').write_text(dados if isinstance(dados, str) else json.dumps(dados))
    r = subprocess.run([sys.executable, str(SCRIPTS / 'cota_metricool.py'), '--posts', str(tmp_path / 'p.json'),
                        '--lido-de', de, '--lido-ate', ate, '--para', para, *extra], capture_output=True, text=True)
    return r.returncode, json.loads(r.stdout)


def test_porteiro_libera_so_com_leitura_completa(tmp_path):
    assert porteiro(tmp_path, {'data': []})[0] == 0
    assert porteiro(tmp_path, {'data': []}, para='2027-01-02T20:30')[0] == 3       # leu dezembro, quer janeiro
    assert porteiro(tmp_path, {'data': []}, de='2026-12-10')[0] == 3
    assert porteiro(tmp_path, {'erro': 'x'})[0] == 3
    assert porteiro(tmp_path, 'não é json')[0] == 3


def test_porteiro_sem_arquivo_ou_com_leitura_velha(tmp_path):
    import os
    assert porteiro(tmp_path, None)[0] == 3
    (tmp_path / 'p.json').write_text('[]')
    os.utime(tmp_path / 'p.json', (0, 0))
    assert porteiro(tmp_path, None)[0] == 3


# --- fila do TikTok e do Threads ---

def corte(ep, n, dia, hora='12:00', titulo=None, enviado=True):
    return {'episodio': ep, 'n': n, 'arquivo': f'corte_{n}.mp4', 'titulo': f'{titulo or f"História {ep} {n}"} #shorts',
            'dia': dia, 'hora': hora, 'enviado': enviado}


def vid(item, rede='TIKTOK', status='completed', quando='2026-12-20T15:07:00Z', **k):
    d = {'publicationId': f"{item['episodio']}{item['n']}{rede}", 'platform': rede, 'status': status,
         'text': f'{F.titulo(item)}. A história completa está no canal', 'scheduledFor': quando}
    return {**d, **({'platformPostId': '77'} if status == 'completed' else {}), **k}


AGORA = T('2026-12-25T21:00')
PLANO = [corte('EP-0001', 1, '2026-12-20'), corte('EP-0002', 1, '2026-12-21'), corte('EP-0003', 1, '2026-12-26'),
         corte('EP-0004', 1, '2026-12-30')]


def fila(vidiq, con=None, plano=PLANO, dias=2, conf=None):
    est, ocup, estr = F.situacao_por_corte(con, plano, vidiq, AGORA, conf)
    r = F.montar(plano, est, ocup, date(2026, 12, 26), dias, AGORA, estr)
    return r, [(i['rede'], i['episodio'], i['publicar_em'][5:16]) for i in r['fila'] if i['rede'] == 'tiktok']


def test_corte_do_dia_primeiro_depois_o_atrasado_e_nada_antes_da_data():
    r, tk = fila([vid(PLANO[0])])
    assert tk == [('tiktok', 'EP-0003', '12-26T12:07'), ('tiktok', 'EP-0002', '12-26T18:07')]
    assert len({i['id'] for i in r['fila']}) == len(r['fila'])


def test_reinicio_no_meio_nao_agenda_de_novo_o_que_ja_entrou():
    parcial = [vid(PLANO[0]), vid(PLANO[2], status='scheduled', quando='2026-12-26T15:07:00Z')]
    assert fila(parcial)[1] == [('tiktok', 'EP-0002', '12-26T18:07')]


def test_entrega_parcial_so_repoe_a_rede_que_falta():
    r, tk = fila([vid(p, rede='THREADS') for p in PLANO[:3]])
    assert {i['rede'] for i in r['fila']} == {'tiktok'} and len(tk) == 3


def test_tempo_esgotado_depois_de_talvez_ter_saido_fica_retido():
    r, tk = fila([vid(PLANO[1], status='failed', failureReason='upstream timeout')])
    assert 'EP-0002' not in {e for _, e, _ in tk}
    assert [(x['rede'], x['episodio']) for x in r['retidos']] == [('tiktok', 'EP-0002')]


def test_recusa_por_cota_ou_por_acesso_volta_para_a_fila():
    con = sqlite3.connect(':memory:')
    E.gravar(con, E.conciliar([post(1, '2026-12-21T12:05', 'tiktok', status='ERROR', detalhe=LIMITE)], AGORA,
                              {'1': {'data': '2026-12-21', 'hora': '12:05', 'episodio': 'EP-0002', 'corte': 'corte_1',
                                     'redes': ['tiktok']}}), AGORA)
    assert 'EP-0002' in {e for _, e, _ in fila([], con)[1]}


def test_metrica_lida_na_rede_vale_como_entrega():
    con = sqlite3.connect(':memory:')
    con.execute('CREATE TABLE metricas_redes (plataforma, post_id, episodio, corte, texto)')
    con.execute("INSERT INTO metricas_redes VALUES ('tiktok', '9', NULL, NULL, 'História EP-0002 1. A história completa')")
    assert 'EP-0002' not in {e for _, e, _ in fila([], con)[1]}


def test_titulo_repetido_nunca_e_agendado_no_palpite():
    plano = PLANO + [corte('EP-0009', 2, '2026-12-22', titulo='História EP-0002 1')]
    assert not {'EP-0002', 'EP-0009'} & {e for _, e, _ in fila([], plano=plano)[1]}


def test_vaga_ocupada_e_vaga_passada_ficam_fora():
    outro = {'publicationId': 'x', 'platform': 'TIKTOK', 'status': 'scheduled', 'text': 'Aviso do canal',
             'scheduledFor': '2026-12-26T15:30:00Z'}
    assert '12-26T12:07' not in {q for *_, q in fila([outro], conf={'ignorar_posts': ['x']})[1]}
    est, oc, _ = F.situacao_por_corte(None, PLANO, [], AGORA)
    r = F.montar(PLANO, est, oc, date(2026, 12, 25), 1, AGORA)
    assert r['fila'] == []


def test_short_que_o_youtube_ainda_nao_tem_nao_sai_antes():
    plano = [corte('EP-0003', 1, '2026-12-26', enviado=False)]
    assert fila([], plano=plano)[0]['fila'] == []


def test_recibo_do_vidiq_entra_na_mesma_tabela_e_diz_sem_cota():
    con = sqlite3.connect(':memory:')
    r = E.conciliar_vidiq([vid(PLANO[0]), vid(PLANO[1], status='draft')], PLANO, AGORA)
    assert E.gravar(con, r, AGORA) == 1
    assert con.execute('SELECT rede, situacao, episodio, corte, id_nativo FROM entregas_redes').fetchall() == [
        ('tiktok', 'entregue', 'EP-0001', 'corte_1', '77')]
    m = E.conciliar([post(5, '2026-12-25T20:30', 'pinterest', status='ERROR', detalhe=LIMITE)], AGORA)
    assert E.estado(m[0], AGORA) == C.QUOTA_BLOCKED
    assert 'PROBLEMA SEM COTA: pinterest' in E.resumo(m) and '01/01/2027' in E.resumo(m)


def test_lista_incompleta_do_vidiq_para_o_script(tmp_path):
    sqlite3.connect(tmp_path / 'b.db').close()
    janela = {'from': '2026-12-01T00:00:00Z', 'to': '2027-01-20T00:00:00Z'}
    posts = [vid(PLANO[0]), vid(PLANO[0], rede='THREADS')]
    lista = lambda **k: (tmp_path / 'v.json').write_text(json.dumps(  # noqa: E731
        {'destinations': posts, 'nextCursor': None, 'window': janela, **k}))
    lista(nextCursor='abc')
    (tmp_path / 'plano.json').write_text(json.dumps({'gerado_em': AGORA.isoformat(), 'cortes': PLANO}))
    cmd = [sys.executable, str(SCRIPTS / 'fila_redes.py'), '--banco', str(tmp_path / 'b.db'), '--vidiq',
           str(tmp_path / 'v.json'), '--plano', str(tmp_path / 'plano.json'), '--inicio', '2026-12-26', '--agora',
           AGORA.isoformat(), '--conferidos', str(tmp_path / 'nada.json')]
    r = subprocess.run(cmd, capture_output=True, text=True)
    assert r.returncode == 1 and 'incompleta' in r.stderr
    for ruim in ({'window': {**janela, 'from': '2026-12-18T00:00:00Z'}}, {'window': {**janela, 'to': '2026-12-27T00:00:00Z'}},
                 {'destinations': posts[:1]}, {'destinations': []}, {'window': None}):
        lista(**ruim)
        assert subprocess.run(cmd, capture_output=True, text=True).returncode == 1, ruim
    lista()
    import os
    os.utime(tmp_path / 'v.json', (0, 0))
    assert subprocess.run(cmd, capture_output=True, text=True).returncode == 1
    lista()
    a, b = (subprocess.run(cmd, capture_output=True, text=True, check=True).stdout for _ in range(2))
    assert a == b and json.loads(a)['fila']          # mesma entrada, mesma fila


def test_guardar_plano_nao_troca_o_bom_por_um_vazio(tmp_path):
    sys.path.insert(0, str(SCRIPTS))
    import guardar_plano
    o, d = tmp_path / 'o.json', tmp_path / 'd.json'
    o.write_text(json.dumps(PLANO))
    assert guardar_plano.main(str(o), str(d)) == 0
    antes = d.read_bytes()
    assert guardar_plano.main(str(o), str(d)) == 0 and d.read_bytes() == antes      # sem commit por hora
    for ruim in ('[]', 'x', json.dumps(PLANO[:1])):
        o.write_text(ruim)
        assert guardar_plano.main(str(o), str(d)) == 1 and d.read_bytes() == antes


# --- achados da revisão adversarial de 25/12/2026 ---

@pytest.mark.parametrize('status', ['PROCESSING', 'QUEUED', 'WAITING', None])
def test_estado_desconhecido_ocupa_vaga(status):
    posts = [post(i, '2027-01-10T12:05', 'tiktok', status=status) for i in range(18)]
    assert not C.avaliar(posts, T('2027-01-12T12:00'))['permitido']


def test_post_sem_data_ou_sem_rede_invalida_a_leitura():
    for ruim in ({'id': 1, 'providers': [{'network': 'tiktok'}]}, {**post(1, '2027-01-10T12:05'), 'providers': []}):
        assert C.avaliar([ruim], T('2027-01-12T12:00'))['estado'] == C.UNKNOWN


def test_post_da_noite_do_dia_31_tambem_respeita_janeiro():
    posts = [post(i, '2027-01-10T12:05', 'tiktok', status='PENDING') for i in range(20)]
    assert not C.avaliar(posts, T('2026-12-31T22:00'))['permitido']
    assert C.avaliar(posts, T('2026-12-31T12:00'))['permitido']


def test_porteiro_exige_a_vespera_e_estranha_arquivo_trocado(tmp_path):
    jan = dict(ate='2027-01-31', para='2027-01-05T20:30')
    assert porteiro(tmp_path, {'data': []}, de='2027-01-01', **jan)[0] == 3
    assert porteiro(tmp_path, {'data': []}, de='2026-12-31', **jan)[0] == 0
    assert porteiro(tmp_path, {'data': [post(1, '2026-12-05T12:05', 'tiktok')]}, de='2026-12-31', **jan)[0] == 3


def test_post_que_nao_casa_com_corte_para_so_aquela_rede():
    r, tk = fila([vid(PLANO[1], text='Novo corte no ar! História EP-0002 1. A história completa')])
    assert tk == [] and r['nao_reconhecidos'][0]['rede'] == 'tiktok' and any(i['rede'] == 'threads' for i in r['fila'])


def test_titulo_curto_nao_casa_com_o_comeco_de_outro():
    plano = [corte('EP-0001', 1, '2026-12-20', titulo='A casa guardou')]
    assert F.corte_do_texto('A casa guardou a conta de cada promessa. A história completa', plano) == []
    assert F.corte_do_texto('A casa guardou. A história completa está no canal', plano) == [('EP-0001', 1)]


def test_titulo_cortado_em_100_casa_com_o_inteiro():
    inteiro = 'O fazendeiro que nunca pediu nada e a conta que já estava escrita na porteira velha da fazenda antiga'
    plano = [{**corte('EP-0001', 1, '2026-12-20'), 'titulo': inteiro[:92].rstrip() + ' #shorts'}]
    assert len(plano[0]['titulo']) >= 99 and F.corte_do_texto(inteiro + '. A história completa', plano) == [('EP-0001', 1)]


def test_nenhum_corte_vencido_some_sem_explicacao():
    plano = [corte('EP-0001', 1, '2026-12-20', titulo='Igual'), corte('EP-0002', 1, '2026-12-21', titulo='Igual'),
             corte('EP-0003', 1, '2026-12-22', enviado=False), {**corte('EP-0004', 1, None), 'quarentena': 'recusado'}]
    r = fila([], plano=plano)[0]
    assert {x['episodio'] for x in r['retidos'] if x['rede'] == 'tiktok'} == {'EP-0001', 'EP-0002', 'EP-0003', 'EP-0004'}


def test_conferencia_solta_o_retido_mas_nao_desfaz_entrega():
    incerto = [vid(PLANO[1], status='failed', failureReason='upstream timeout'), vid(PLANO[0])]
    conf = {'nao_saiu': ['EP-0002:c1:tiktok', 'EP-0001:c1:tiktok']}
    eps = {e for _, e, _ in fila(incerto, conf=conf)[1]}
    assert 'EP-0002' in eps and 'EP-0001' not in eps
    assert 'EP-0002' not in {e for _, e, _ in fila(incerto, conf={'saiu': ['EP-0002:c1:tiktok']})[1]}
    with pytest.raises(ValueError):
        fila([], conf={'saiu': ['EP-2']})


def test_cancelado_no_vidiq_libera_o_corte_no_banco():
    con = sqlite3.connect(':memory:')
    ag = vid(PLANO[1], status='scheduled', quando='2026-12-28T15:07:00Z')
    E.gravar(con, E.conciliar_vidiq([ag], PLANO, AGORA), AGORA)
    assert 'EP-0002' not in {e for _, e, _ in fila([], con)[1]}
    E.gravar(con, E.conciliar_vidiq([{**ag, 'status': 'cancelled'}], PLANO, AGORA), AGORA)
    assert 'EP-0002' in {e for _, e, _ in fila([], con)[1]}


def test_plano_guardado_quebrado_se_recupera(tmp_path):
    sys.path.insert(0, str(SCRIPTS))
    import guardar_plano
    o, d = tmp_path / 'o.json', tmp_path / 'd.json'
    o.write_text(json.dumps(PLANO)); d.write_text('<<<<<<< x')
    assert guardar_plano.main(str(o), str(d)) == 0 and json.loads(d.read_text())['cortes']
