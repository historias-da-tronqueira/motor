"""Aviso de saldo: estimativa de longos restantes por fornecedor e pelo teto, com banco em memória."""
import importlib.util
import json
import sqlite3
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('aviso_saldo', RAIZ / 'scripts' / 'aviso_saldo.py')
av = importlib.util.module_from_spec(spec)
spec.loader.exec_module(av)


def _banco(episodios=(), operacoes=()):
    con = sqlite3.connect(':memory:')
    con.execute('CREATE TABLE cost_events (id INTEGER PRIMARY KEY, op_id TEXT, provider TEXT, units REAL, '
                'cost_cents INTEGER, at TEXT)')
    con.execute('CREATE TABLE operations (op_id TEXT, provider TEXT, status TEXT, estimate_cents INTEGER, '
                'cost_cents INTEGER, result_ref TEXT, attempts INTEGER, created_at TEXT, updated_at TEXT)')
    for ep, prov, cents, at in episodios:
        con.execute('INSERT INTO cost_events (op_id, provider, units, cost_cents, at) VALUES (?,?,?,?,?)',
                    (f'{ep}:x', prov, 1, cents, at))
    for prov, cents, at in operacoes:
        con.execute("INSERT INTO operations VALUES ('x', ?, 'ok', 0, ?, '', 1, ?, ?)", (prov, cents, at, at))
    return con


def _registros(tmp, usd=7.17, brl=113.73):
    (tmp / 'docs/registros').mkdir(parents=True)
    (tmp / 'docs/registros/saldo_anthropic.json').write_text(json.dumps(
        {'recargas': [{'quando': '2026-12-09T18:34:00+00:00', 'usd': usd}]}), encoding='utf-8')
    (tmp / 'docs/registros/saldo_gemini.json').write_text(json.dumps(
        {'recargas': [{'quando': '2026-12-09T18:34:00+00:00', 'brl': brl}]}), encoding='utf-8')
    return tmp


def test_sem_historico_usa_o_custo_medido_de_novembro(tmp_path):
    r = av.avaliar(_banco(), date(2026, 12, 9), _registros(tmp_path))
    ant = next(i for i in r['itens'] if i['fornecedor'] == 'anthropic')
    assert ant['custo_por_longo_brl'] == 3.45 and ant['longos_restantes'] == int(7.17 * 5.6 // 3.45)


def test_gasto_depois_da_leitura_desconta_e_antes_nao(tmp_path):
    con = _banco(operacoes=[('gemini-img', 5000, '2026-12-10T10:00:00'), ('gemini-img', 9999, '2026-12-01T10:00:00')])
    g = av.saldo_fornecedor(con, 'gemini', _registros(tmp_path))
    assert g['saldo_brl'] == 63.73


def test_avisa_quando_sobra_menos_de_uma_semana_e_nao_avisa_com_folga(tmp_path):
    raiz = _registros(tmp_path, usd=3.0)          # 16,80 / 3,45 = 4 longos
    r = av.avaliar(_banco(), date(2026, 12, 9), raiz)
    assert r['avisar'] and [c['fornecedor'] for c in r['curtos']] == ['anthropic']
    folga = av.avaliar(_banco(), date(2026, 12, 9), _registros(tmp_path / 'b', usd=50))
    assert not folga['avisar']


def test_teto_desconta_o_mes_e_ignora_livro(tmp_path):
    con = _banco(episodios=[('EP-0013', 'claude', 27000, '2026-12-05'), ('LIVRO-1', 'x', 9000, '2026-12-05'),
                            ('EP-0012', 'claude', 9000, '2026-11-30')])
    t = av.teto(con, date(2026, 12, 9))       # teto de R$ 280 desde 13/12/2026: sobram R$ 10, menos que um longo
    assert t['gasto_brl'] == 270.0 and t['longos_restantes'] == 0


def test_custo_por_longo_usa_os_episodios_completos(tmp_path):
    con = _banco(episodios=[('EP-0011', 'claude-s', 400, 'a'), ('EP-0011', 'gemini-i', 700, 'a'),
                            ('EP-0012', 'claude-s', 300, 'a'), ('EP-0012', 'gemini-i', 500, 'a'),
                            ('EP-0014', 'claude-s', 185, 'a')])      # roteiro abandonado: não entra na média
    assert av.custo_por_longo(con, 'claude-%', 9) == 3.5
    assert av.custo_por_longo(con, None, 9) == 9.5


def test_texto_em_reais_com_virgula(tmp_path):
    r = av.avaliar(_banco(), date(2026, 12, 9), _registros(tmp_path))
    t = av.texto(r)
    assert 'US$ 7,17' in t and 'R$ 113,73' in t and 'sobram R$ 280,00' in t
