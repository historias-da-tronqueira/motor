import sqlite3
from datetime import date

from tronqueira import experimentos as X
from tronqueira.roteiro import ABERTURAS

E = date(2026, 12, 4)


def test_ordem_alterna_entre_episodios():
    assert X.ordem(0) == {'A': 1, 'B': 2}
    assert X.ordem(1) == {'A': 2, 'B': 1}


def test_fases_do_teste_de_miniatura():
    assert X.plano(0, E, date(2026, 12, 3), 3)['numero'] == 1          # agendado: já com A
    assert X.plano(1, E, date(2026, 12, 3), 3)['numero'] == 2
    assert X.plano(0, E, date(2026, 12, 6), 3) == {'numero': 1, 'fase': 'A'}   # dia 2
    assert X.plano(0, E, date(2026, 12, 7), 3) == {'numero': 2, 'fase': 'B'}   # dia 3
    assert X.plano(0, E, date(2026, 12, 11), 3) == {'numero': 2, 'fase': 'B'}  # dia 7: espera os dados
    assert X.plano(0, E, date(2026, 12, 12), 2, {}) == {'numero': 1, 'fase': 'sem_dados'}


def test_com_uma_miniatura_nao_ha_teste():
    assert X.plano(1, E, date(2026, 12, 5), 1) == {'numero': 1, 'fase': 'padrao'}


def test_vencedora_exige_impressoes_nas_duas_janelas():
    a = {'numero': 2, 'impressoes': 3000, 'ctr': 6.1}
    b = {'numero': 1, 'impressoes': 2500, 'ctr': 4.0}
    assert X.resultado({'A': a, 'B': b}) == {'numero': 2, 'resultado': 'vencedora'}
    assert X.vencedora({'A': a, 'B': {**b, 'ctr': 7.0}}) == 1
    assert X.resultado({'A': a, 'B': {**b, 'impressoes': 30}}) == {'numero': 1, 'resultado': 'sem_dados'}


def test_diferenca_pequena_e_inconclusiva_e_empate_nao_favorece_a():
    a = {'numero': 2, 'impressoes': 500, 'ctr': 6.1}
    b = {'numero': 1, 'impressoes': 400, 'ctr': 4.0}
    assert X.resultado({'A': a, 'B': b}) == {'numero': 1, 'resultado': 'inconclusivo'}   # z ≈ 1,4
    assert X.resultado({'A': a, 'B': {**b, 'numero': 3, 'ctr': 6.1, 'impressoes': 500}}) == \
        {'numero': 1, 'resultado': 'inconclusivo'}
    assert X.plano(0, E, date(2026, 12, 12), 2, {'A': a, 'B': b})['fase'] == 'inconclusivo'


def test_janelas_de_tres_dias():
    assert X.janela(E, 'A') == (date(2026, 12, 4), date(2026, 12, 6))
    assert X.janela(E, 'B') == (date(2026, 12, 7), date(2026, 12, 9))


def _banco(prontos):
    con = sqlite3.connect(':memory:')
    con.executescript('CREATE TABLE topics (pauta_id TEXT, abertura TEXT);'
                      'CREATE TABLE episodes (episode_id TEXT, pauta_id TEXT, abertura TEXT, state TEXT);')
    for i, (ab_topico, ab_ep, estado) in enumerate(prontos):
        con.execute('INSERT INTO topics VALUES (?,?)', (f'P{i}', ab_topico))
        con.execute('INSERT INTO episodes VALUES (?,?,?,?)', (f'EP-{i}', f'P{i}', ab_ep, estado))
    return con


def test_gancho_vai_para_o_tipo_menos_usado():
    con = _banco([('Cena no meio da ação', None, 'VALIDADO'), ('Fato surpreendente', None, 'PUBLICADO'),
                  ('Voz de personagem', None, 'VALIDADO'), ('Pergunta', None, 'FALHA')])
    assert X.abertura_do_teste(con, 'Cena no meio da ação', list(ABERTURAS)) == 'Pergunta'


def test_gancho_no_empate_fica_o_padrao_da_pauta():
    con = _banco([('Cena no meio da ação', 'Pergunta', 'VALIDADO')])   # a abertura do episódio vale sobre a da pauta
    assert X.abertura_do_teste(con, 'Voz de personagem', list(ABERTURAS)) == 'Voz de personagem'
    assert X.contagem_aberturas(con, list(ABERTURAS))['Pergunta'] == 1


def test_resumos_nao_quebram_sem_dados():
    con = _banco([])
    assert X.resumo_t1(con)[0].startswith('- T1')
    assert X.resumo_t3(con, [])[0].startswith('- T3')


def test_simulacao_nao_grava_janela():
    import sqlite3
    from scripts.rotacionar_miniaturas import gravar_janela

    class Alcance:
        def janela(self, vid, ini, fim):
            return (500, 5.0)
    con = sqlite3.connect(':memory:')
    X.preparar(con)
    gravar_janela(con, Alcance(), 'v1', 'A', 1, 'f', E, date(2026, 12, 20), simular=True)
    assert con.execute('SELECT COUNT(*) FROM miniaturas_janelas').fetchone()[0] == 0
    gravar_janela(con, Alcance(), 'v1', 'A', 1, 'f', E, date(2026, 12, 20))
    assert con.execute('SELECT COUNT(*) FROM miniaturas_janelas').fetchone()[0] == 1
