"""Duração nova só para roteiro novo, e as duas ideias aproveitadas dos PRs GROWTH-01."""
import json
import sqlite3
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / 'scripts'))
sys.path.insert(0, str(RAIZ))
import longo_diario  # noqa: E402
from tronqueira import aprendizado, producao, revisao_corte, roteiro  # noqa: E402


def test_roteiro_escrito_mantem_a_duracao_com_que_nasceu():
    con = sqlite3.connect(':memory:')
    con.execute('CREATE TABLE script_versions (episode_id, version, body_json)')
    con.execute('INSERT INTO script_versions VALUES (?,1,?)', ('EP-0038', json.dumps({'minutos': 7})))
    con.execute('CREATE TABLE episodes (episode_id, state, pauta_id)')
    con.execute("INSERT INTO episodes VALUES ('EP-0039', 'PESQUISA', 'E31')")
    assert producao.minutos_do_episodio(con, 'EP-0038', 11) == 7
    assert producao.minutos_do_episodio(con, 'EP-0039', 11) == 11


def test_o_menor_roteiro_aceito_passa_de_oito_minutos():
    assert 0.8 * longo_diario.MINUTOS > 8
    assert max(roteiro.saida_do_ato(longo_diario.MINUTOS, a) for a in (1, 2, 3)) < 32000


def test_post_sem_fotografia_na_janela_fica_fora():
    con = sqlite3.connect(':memory:')
    aprendizado.preparar(con)
    for pid, dia in (('no_prazo', '2026-12-09'), ('tarde', '2026-12-30')):
        con.execute("INSERT INTO metricas_redes (plataforma, post_id, dia, publicado_em, formato, dados) VALUES "
                    "('tiktok', ?, ?, '2026-12-01T15:00:00+00:00', 'reel', '{\"views\": 5}')", (pid, dia))
    assert {x['post_id'] for x in aprendizado.dataset_redes(con)} == {'no_prazo', 'tarde'}
    assert [x['post_id'] for x in aprendizado.dataset_redes(con, tolerancia_dias=3)] == ['no_prazo']


def test_nota_do_revisor_fica_entre_1_e_5():
    base = {k: True for k in revisao_corte.PERGUNTAS}
    assert revisao_corte.valido({**base, 'nota': 4}) and revisao_corte.valido({**base, 'nota': 3.5})
    assert not any(revisao_corte.valido({**base, 'nota': n}) for n in (0, 9, True, float('nan'), '4'))
