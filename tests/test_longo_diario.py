"""Longo diário automático: o que publicar, quando, e o que produzir. Banco e calendário em memória."""
import importlib.util
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('longo_diario', RAIZ / 'scripts' / 'longo_diario.py')
ld = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ld)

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
