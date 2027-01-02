"""Longo diário automático: o que publicar, quando, e o que produzir. Banco e calendário em memória."""
import importlib.util
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('longo_diario', RAIZ / 'scripts' / 'longo_diario.py')
ld = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ld)

@pytest.fixture(autouse=True)
def _sem_filme(monkeypatch):
    """Estes testes são da fila comum; o filme tem os dele em test_filmes.py."""
    monkeypatch.setattr(ld.filmes, 'da_vez', lambda con, agora: None)


MANHA = datetime(2026, 12, 11, 11, 13, tzinfo=timezone.utc)       # 08h13 em Brasília
TARDE = datetime(2026, 12, 11, 17, 13, tzinfo=timezone.utc)       # 14h13
NOITE = datetime(2026, 12, 11, 21, 0, tzinfo=timezone.utc)        # 18h00, tarde demais para hoje
FILA = ['E27', 'F10', 'E41']
CAL = [{'episodio': 'EP-0013', 'data': '2026-12-09'}]


def _banco(episodios=(), pautas=(('E27', 'entidades'), ('F10', 'lendas'), ('E41', 'entidades'), ('Z99', 'lendas'))):
    con = sqlite3.connect(':memory:')
    con.execute('CREATE TABLE episodes (episode_id TEXT, state TEXT, pauta_id TEXT)')
    con.execute('CREATE TABLE topics (pauta_id TEXT, linha TEXT)')
    con.execute('CREATE TABLE pauta_verdicts (pauta_id TEXT)')
    con.executemany('INSERT INTO episodes VALUES (?,?,?)', episodios)
    for p, linha in pautas:
        con.execute('INSERT INTO topics VALUES (?,?)', (p, linha))
        con.execute('INSERT INTO pauta_verdicts VALUES (?)', (p,))
    return con


def _acoes(r):
    return [(a['acao'], a.get('episodio') or a.get('pauta'), a.get('data')) for a in r['acoes']]


def test_sem_estoque_produz_a_proxima_pauta_da_fila():
    assert _acoes(ld.decidir(_banco([('EP-0014', 'FALHA', 'E43')]), CAL, FILA, MANHA, False)) == [
        ('produzir', 'E27', None)]


def test_pauta_que_ja_virou_episodio_nao_volta_nem_reprovada():
    assert _acoes(ld.decidir(_banco([('EP-0015', 'FALHA', 'E27')]), CAL, FILA, MANHA, False)) == [
        ('produzir', 'F10', None)]


def test_validado_sem_data_estreia_hoje_se_ainda_der_tempo():
    r = ld.decidir(_banco([('EP-0015', 'VALIDADO', 'E27')]), CAL, FILA, TARDE, False)
    assert r['acoes'][0] == {'acao': 'publicar', 'episodio': 'EP-0015', 'quando': '2026-12-11T22:00:00Z',
                             'data': '2026-12-11'}
    assert r['acoes'][1] == {'acao': 'produzir', 'pauta': 'F10'}      # estreou hoje: o estoque à frente é zero


def test_depois_das_17h30_vai_para_amanha_e_pula_data_ocupada():
    cal = CAL + [{'episodio': 'EP-0016', 'data': '2026-12-12'}]
    r = ld.decidir(_banco([('EP-0015', 'VALIDADO', 'E27')]), cal, FILA, NOITE, False)
    assert _acoes(r)[0] == ('publicar', 'EP-0015', '2026-12-13')


def test_estoque_em_dia_nao_produz():
    cal = CAL + [{'episodio': 'EP-0015', 'data': '2026-12-12'}, {'episodio': 'EP-0016', 'data': '2026-12-13'}]
    assert _acoes(ld.decidir(_banco(), cal, FILA, MANHA, False)) == [('nada', None, None)]


def test_com_producao_rodando_so_espera_mas_ainda_publica():
    r = ld.decidir(_banco([('EP-0015', 'VALIDADO', 'E27')]), CAL, FILA, TARDE, True)
    assert [a['acao'] for a in r['acoes']] == ['publicar', 'esperar']


def test_fila_esgotada_alterna_a_linha_do_ultimo_longo():
    con = _banco([('EP-0015', 'VALIDADO', 'E27'), ('EP-0016', 'VALIDADO', 'F10'), ('EP-0017', 'FALHA', 'E41')])
    assert ld.proxima_pauta(con, FILA) == 'Z99'


def test_sem_pauta_nenhuma_avisa_e_falha_o_disparo():
    con = _banco([('EP-1', 'FALHA', p) for p in ('E27', 'F10', 'E41', 'Z99')])
    r = ld.decidir(con, CAL, FILA, MANHA, False)
    assert _acoes(r) == [('sem_pauta', None, None)]
    try:
        ld.executar('x/y', r['acoes'])
        assert False, 'devia parar'
    except SystemExit:
        pass


def test_facebook_do_longo_agendado_na_mesma_hora_sem_link_do_youtube(monkeypatch):
    spec2 = importlib.util.spec_from_file_location('publicar_longo', RAIZ / 'scripts' / 'publicar_longo.py')
    pl = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(pl)
    for k in ('META_PAGE_TOKEN', 'META_PAGE_ID', 'META_APP_ID'):
        monkeypatch.setenv(k, 'x')
    chamadas = []

    def envio(arq, titulo, descricao, agendar_em=None):
        chamadas.append((titulo, descricao, agendar_em))
        return 999

    md = {'titulo': 'T', 'descricao': 'linha 1\nAssista: https://youtube.com/watch?v=x\nlinha 3'}
    assert pl.facebook_agendado('EP-0015', md, '2099-01-01T22:00:00Z', envio=envio,
                                baixar_=lambda e, n, p: p / n) == '999'
    assert chamadas == [('T', 'linha 1\nlinha 3', 4070988000)]
    assert pl.facebook_agendado('EP-0015', md, '2000-01-01T22:00:00Z', envio=envio, baixar_=lambda e, n, p: p) is None
    monkeypatch.delenv('META_PAGE_TOKEN')
    assert pl.facebook_agendado('EP-0015', md, '2099-01-01T22:00:00Z', envio=envio) is None


def test_falha_do_facebook_nao_derruba_o_youtube(monkeypatch):
    spec2 = importlib.util.spec_from_file_location('publicar_longo', RAIZ / 'scripts' / 'publicar_longo.py')
    pl = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(pl)
    for k in ('META_PAGE_TOKEN', 'META_PAGE_ID', 'META_APP_ID'):
        monkeypatch.setenv(k, 'x')

    def envio(*a, **k):
        raise RuntimeError('token inválido')

    assert pl.facebook_agendado('EP-0015', {'titulo': 'T'}, '2099-01-01T22:00:00Z', envio=envio,
                                baixar_=lambda e, n, p: p / n) is None


def _banco_com_data(linhas):
    con = _banco()
    con.execute('ALTER TABLE episodes ADD COLUMN created_at TEXT')
    con.executemany('INSERT INTO episodes VALUES (?,?,?,?)', linhas)
    return con


DIA_15 = datetime(2026, 12, 15, 14, 13, tzinfo=timezone.utc)      # 11h13 em Brasília, dentro do ritmo duplo


def test_ritmo_duplo_produz_mesmo_com_estoque_em_dia_ate_duas_por_dia():
    cal = CAL + [{'episodio': 'EP-0020', 'data': '2026-12-16'}, {'episodio': 'EP-0021', 'data': '2026-12-17'}]
    uma = _banco_com_data([('EP-0022', 'VALIDADO', 'Z98', '2026-12-15 11:40:00')])
    assert _acoes(ld.decidir(uma, cal + [{'episodio': 'EP-0022', 'data': '2026-12-18'}], FILA, DIA_15, False)) == [
        ('produzir', 'E27', None)]
    duas = _banco_com_data([('EP-0022', 'VALIDADO', 'Z98', '2026-12-15 11:40:00'),
                            ('EP-0023', 'FALHA', 'Z97', '2026-12-15 13:00:00')])
    r = ld.decidir(duas, cal + [{'episodio': 'EP-0022', 'data': '2026-12-18'}], FILA, DIA_15, False)
    assert _acoes(r) == [('nada', None, None)] and 'máximo 2' in r['acoes'][0]['motivo']


def test_dia_de_brasilia_conta_a_producao_da_madrugada_em_utc_como_do_dia_anterior():
    # 15/12 às 01:00 UTC ainda é 14/12 em Brasília
    con = _banco_com_data([('EP-0022', 'VALIDADO', 'Z98', '2026-12-15 01:00:00'),
                           ('EP-0023', 'VALIDADO', 'Z97', '2026-12-14 20:00:00')])
    assert ld.producoes_hoje(con, DIA_15) == 0
    assert ld.producoes_hoje(con, datetime(2026, 12, 15, 2, 0, tzinfo=timezone.utc)) == 2


def test_depois_de_dezembro_volta_a_regra_do_estoque():
    cal = CAL + [{'episodio': 'EP-0020', 'data': '2027-01-03'}, {'episodio': 'EP-0021', 'data': '2027-01-04'}]
    assert _acoes(ld.decidir(_banco_com_data([]), cal, FILA, datetime(2027, 1, 2, 14, 13, tzinfo=timezone.utc),
                             False)) == [('nada', None, None)]


def test_fila_vazia_escolhe_pela_linha_que_rende_e_pela_procura_do_radar(tmp_path, monkeypatch):
    con = _banco(pautas=(('I18', 'Itãs e voduns'), ('I13', 'Itãs e voduns'), ('E27', 'Entidades'),
                         ('S08', 'Umbanda Sagrada')))
    monkeypatch.setattr(ld, 'notas_do_radar', lambda con: {'I18': 8.1, 'I13': 7.9, 'E27': 9.9, 'S08': 9.9})
    monkeypatch.setattr(ld, 'linha_da_vez', lambda con, linhas, semente: 'Itãs e voduns')
    assert ld.proxima_pauta(con, [], semente='2026-12-14-0') == 'I18'
    assert ld.proxima_pauta(con, ['E27'], semente='2026-12-14-0') == 'E27'      # prioridade manual passa na frente
    monkeypatch.setattr(ld, 'linha_da_vez', lambda con, linhas, semente: None)    # sem dado: maior procura geral
    assert ld.proxima_pauta(con, [], semente='x') == 'E27'                         # Umbanda Sagrada fica de fora


def test_pauta_sem_medida_no_radar_entra_com_a_mediana_da_linha(monkeypatch):
    con = _banco(pautas=(('F10', 'Parábolas'), ('F12', 'Parábolas'), ('F20', 'Parábolas'), ('F21', 'Parábolas')))
    monkeypatch.setattr(ld, 'notas_do_radar', lambda con: {'F12': 4.0, 'F20': 6.0, 'F21': 5.0})
    monkeypatch.setattr(ld, 'linha_da_vez', lambda con, linhas, semente: 'Parábolas')
    p, motivo = ld.pauta_por_dados(con, ['F10', 'F12', 'F21'], {'F10': 'Parábolas', 'F12': 'Parábolas',
                                                              'F21': 'Parábolas'}, 's')
    assert p == 'F21' and 'radar 5.00' in motivo


def _pl():
    spec2 = importlib.util.spec_from_file_location('publicar_longo', RAIZ / 'scripts' / 'publicar_longo.py')
    pl = importlib.util.module_from_spec(spec2)
    spec2.loader.exec_module(pl)
    return pl


def test_so_facebook_agenda_na_pagina_sem_mexer_na_data_do_youtube(tmp_path):
    """20/12: repor na Página os longos de 14 a 20/12 sem subir nada no YouTube nem mudar a data do calendário."""
    import json
    pl = _pl()
    cal = tmp_path / 'cal.json'
    cal.write_text(json.dumps([{'episodio': 'EP-0016', 'data': '2026-12-14', 'youtube_video_id': 'Y16'},
                               {'episodio': 'EP-0015', 'data': '2026-12-13', 'youtube_video_id': 'Y15',
                                'facebook_video_id': 'F15'}]), encoding='utf-8')
    pedidos = []

    def agendar(ep, meta, quando):
        pedidos.append((ep, meta['titulo'], quando))
        return 'F16'

    md = lambda e: {'titulo': 'T ' + e}   # noqa: E731
    assert pl.so_facebook('EP-0016', '2026-12-22T18:00:00Z', cal, md, agendar) == 'F16'
    assert pedidos == [('EP-0016', 'T EP-0016', '2026-12-22T18:00:00Z')]
    item = json.loads(cal.read_text())[0]
    assert item == {'episodio': 'EP-0016', 'data': '2026-12-14', 'youtube_video_id': 'Y16',
                    'facebook_video_id': 'F16', 'facebook_data': '2026-12-22'}
    # já na Página: não agenda de novo
    assert pl.so_facebook('EP-0015', '2026-12-23T18:00:00Z', cal, md, agendar) == 'F15'
    assert pl.so_facebook('EP-0016', '2026-12-23T18:00:00Z', cal, md, agendar) == 'F16'
    assert len(pedidos) == 1
    # fora do calendário ou falha na Meta: nada gravado
    assert pl.so_facebook('EP-0099', '2026-12-23T18:00:00Z', cal, md, agendar) is None
    cal.write_text(json.dumps([{'episodio': 'EP-0018', 'youtube_video_id': 'Y18'}]), encoding='utf-8')
    assert pl.so_facebook('EP-0018', '2026-12-23T18:00:00Z', cal, md, lambda *a: None) is None
    assert 'facebook_video_id' not in json.loads(cal.read_text())[0]


def test_workflow_do_longo_tem_a_via_so_facebook():
    wf = (RAIZ / '.github' / 'workflows' / 'publicar_longo.yml').read_text()
    assert 'so_facebook:' in wf and '--so-facebook' in wf


def _banco_ops(episodios, ops=()):
    con = _banco(episodios)
    con.execute('CREATE TABLE operations (op_id TEXT)')
    con.executemany('INSERT INTO operations VALUES (?)', [(o,) for o in ops])
    return con


def test_sem_producao_manda_os_cortes_extras_de_quem_nunca_teve():
    """21/12/2026: desde 13/12 nenhum episódio recebia os cortes extras."""
    cal = CAL + [{'episodio': 'EP-0021', 'data': '2027-01-05'}, {'episodio': 'EP-0022', 'data': '2027-01-06'},
                 {'episodio': 'EP-0018', 'data': '2027-01-04'}]
    con = _banco_ops([('EP-0021', 'VALIDADO', 'E27'), ('EP-0022', 'VALIDADO', 'F10'), ('EP-0018', 'VALIDADO', 'E41')],
                     ['EP-0018:cortes:extras:v2', 'EP-0021:cortes:t1'])
    agora = datetime(2027, 1, 2, 14, 13, tzinfo=timezone.utc)
    r = ld.decidir(con, cal, FILA, agora, False)
    extras = [a for a in r['acoes'] if a['acao'] == 'cortes_extras']
    assert len(extras) == 1 and extras[0]['episodio'] in ('EP-0021', 'EP-0022')
    assert ld.sem_cortes_extras(con) == ['EP-0022', 'EP-0021']


def test_cortes_extras_nao_entram_com_producao_disparada_ou_ocupada():
    con = _banco_ops([('EP-0014', 'FALHA', 'E43'), ('EP-0021', 'VALIDADO', 'F10')])
    cal = CAL + [{'episodio': 'EP-0021', 'data': '2026-12-10'}]
    assert 'cortes_extras' not in [a['acao'] for a in ld.decidir(con, cal, FILA, MANHA, False)['acoes']]
    assert 'cortes_extras' not in [a['acao'] for a in ld.decidir(con, cal, FILA, MANHA, True)['acoes']]


def _banco_retomada(episodios, eventos=()):
    con = _banco()
    con.execute('ALTER TABLE episodes ADD COLUMN created_at TEXT')
    con.execute('CREATE TABLE episode_events (id INTEGER PRIMARY KEY, episode_id TEXT, to_state TEXT, reason TEXT)')
    con.executemany('INSERT INTO episodes VALUES (?,?,?,?)', episodios)
    con.executemany('INSERT INTO episode_events (episode_id, to_state, reason) VALUES (?,?,?)', eventos)
    return con


def test_episodio_pago_que_parou_nas_imagens_volta_antes_de_pauta_nova():
    """21/12/2026: EP-0032 parou no teto de gasto do Gemini com o roteiro pago."""
    agora = datetime(2026, 12, 22, 11, 13, tzinfo=timezone.utc)
    con = _banco_retomada([('EP-0032', 'MIDIA', 'I12', '2026-12-21 20:14:53')])
    acoes = ld.decidir(con, CAL, FILA, agora, False)['acoes']
    assert [a for a in acoes if a['acao'] == 'retomar'] == [{'acao': 'retomar', 'episodio': 'EP-0032'}]
    assert not {'produzir', 'cortes_extras'} & {a['acao'] for a in acoes}
    assert 'retomar' not in [a['acao'] for a in ld.decidir(con, CAL, FILA, agora, True)['acoes']]


def test_retomada_so_de_falha_por_imagem_recente_e_sem_insistir():
    agora = datetime(2026, 12, 22, 11, 13, tzinfo=timezone.utc)
    imagem = ('EP-0019', 'FALHA', 'faltaram imagens: [4]')
    ep = ('EP-0019', 'FALHA', 'I18', '2026-12-14 07:06:25')
    assert ld.para_retomar(_banco_retomada([ep], [imagem]), agora) == 'EP-0019'
    assert ld.para_retomar(_banco_retomada([ep], [imagem] * 3), agora) is None
    assert ld.para_retomar(_banco_retomada([ep], [('EP-0019', 'FALHA', 'roteiro reprovado após 4 rodadas')]), agora) is None
    velho = ('EP-0019', 'FALHA', 'I18', '2026-12-01 07:06:25')
    assert ld.para_retomar(_banco_retomada([velho], [imagem]), agora) is None
    # parado por falta de crédito espera até 45 dias: a recarga vem com o salário
    credito = ('EP-0019', 'FALHA', 'SaldoFornecedorEsgotado: HTTP 402')
    assert ld.para_retomar(_banco_retomada([velho], [credito] * 9), agora) == 'EP-0019'
    assert ld.para_retomar(_banco_retomada([('EP-0019', 'FALHA', 'I18', '2026-11-01 07:06:25')], [credito]), agora) is None


def test_retomar_dispara_a_producao_do_mesmo_episodio(monkeypatch):
    chamadas = []
    monkeypatch.setattr(ld, '_gh', lambda *a: chamadas.append(a) or '')
    ld.executar('dono/motor', [{'acao': 'retomar', 'episodio': 'EP-0032'}])
    assert 'inputs[episodio]=EP-0032' in chamadas[0] and 'produzir.yml' in chamadas[0][2]


def test_retoma_embalagem_e_roteiro_que_as_regras_de_hoje_aprovam(monkeypatch):
    import tronqueira.roteiro as roteiro
    agora = datetime(2026, 12, 25, 11, 13, tzinfo=timezone.utc)
    ep = ('EP-0035', 'FALHA', 'I16', '2026-12-23 17:55:06')
    assert ld.para_retomar(_banco_retomada([ep], [('EP-0035', 'FALHA', 'embalagem (texto): x')]), agora) == 'EP-0035'
    rot = [('EP-0035', 'FALHA', 'roteiro reprovado após 4 rodadas')]
    monkeypatch.setattr(roteiro, 'reaproveitar_roteiro',
                        lambda con, *a, **k: {'ok': con.execute("SELECT 1 AS um").fetchone()['um'] == 1})
    assert ld.para_retomar(_banco_retomada([ep], rot), agora) == 'EP-0035'
    monkeypatch.setattr(roteiro, 'reaproveitar_roteiro', lambda *a, **k: {'ok': False})
    assert ld.para_retomar(_banco_retomada([ep], rot), agora) is None


def test_roda_como_o_github_roda(tmp_path):
    """Processo separado, fora da raiz e sem PYTHONPATH: em 25/12/2026 um import de tronqueira passou nos testes e
    derrubou a rodada automática, porque a suíte já tinha posto a raiz no caminho."""
    import os
    import subprocess
    import sys
    from pathlib import Path
    raiz = Path(__file__).resolve().parents[1]
    con = _banco_retomada([('EP-0001', 'VALIDADO', 'X01', '2026-12-20 10:00:00')], [])
    banco = tmp_path / 'e.db'
    con.commit()          # com transação aberta, o backup espera para sempre
    with sqlite3.connect(banco) as destino:
        con.backup(destino)
    (tmp_path / 'cal.json').write_text('[]')
    (tmp_path / 'fila.json').write_text('{"ordem": []}')
    env = {k: v for k, v in os.environ.items() if k != 'PYTHONPATH'}
    r = subprocess.run([sys.executable, str(raiz / 'scripts' / 'longo_diario.py'), '--banco', str(banco), '--calendario',
                        str(tmp_path / 'cal.json'), '--fila', str(tmp_path / 'fila.json'), '--ocupada', '--agora',
                        '2026-12-25T11:00:00+00:00'], cwd=tmp_path, env=env, capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert '"publicar"' in r.stdout


def test_sem_credito_no_fornecedor_nao_abre_pauta_nova_e_volta_sozinho():
    """26/12/2026: com o Gemini zerado, o robô pagaria roteiros novos na Anthropic para parar no mesmo lugar."""
    saldo = 'SaldoFornecedorEsgotado: HTTP 402: crédito pré-pago esgotado'

    def banco(*depois):
        con = _banco_retomada([('EP-0038', 'FALHA', 'H03', '2026-12-24 20:02:06'), ('EP-0022', 'VALIDADO', 'F10', '2026-12-10')])
        con.execute('ALTER TABLE episode_events ADD COLUMN at TEXT')
        con.executemany('INSERT INTO episode_events (episode_id, to_state, reason, at) VALUES (?,?,?,?)',
                        [('EP-0038', 'FALHA', saldo, '2026-12-26T15:00:00+00:00')] * 4 + list(depois))
        return con
    cal = CAL + [{'episodio': 'EP-0022', 'data': '2026-12-12'}]
    logo = datetime(2026, 12, 26, 20, 13, tzinfo=timezone.utc)
    acoes = {a['acao'] for a in ld.decidir(banco(), cal, FILA, logo, False)['acoes']}
    assert 'sem_saldo' in acoes and not {'produzir', 'retomar', 'cortes_extras'} & acoes
    amanha = datetime(2026, 12, 27, 14, 13, tzinfo=timezone.utc)      # depois de 12 h testa; quatro quedas não travam o episódio
    assert {'acao': 'retomar', 'episodio': 'EP-0038'} in ld.decidir(banco(), cal, FILA, amanha, False)['acoes']
    andou = banco(('EP-0040', 'RENDER', 'mídia completa', '2026-12-26T16:00:00+00:00'))
    assert not ld.sem_saldo(andou, logo)
