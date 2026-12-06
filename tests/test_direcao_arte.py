from tronqueira import direcao_arte as da
from tronqueira.montagem import PROMPT_BASE, prompt_imagem


def _esc(genero, *luzes, sentimento='medo que fica'):
    return {'direcao_de_arte': {'genero': genero, 'sentimento': sentimento},
            'atos': [{'ato': i + 1, 'luz': l} for i, l in enumerate(luzes)]}


def test_terror_fica_terror_ate_o_climax_e_so_o_fim_pode_clarear():
    d = da.decidir(_esc('terror', 'terror', 'sagrado', 'esperanca'), 3)
    assert d['tons'] == ['terror', 'terror', 'esperanca']
    assert any('clareia uma história de terror' in a for a in d['ajustes'])


def test_terror_aceita_misterio_no_meio_sem_ajuste():
    d = da.decidir(_esc('Terror', 'misterio', 'terror', 'terror'), 3)
    assert d['tons'] == ['misterio', 'terror', 'terror'] and d['ajustes'] == []


def test_mito_pode_ser_luminoso_e_epico():
    d = da.decidir(_esc('mito', 'sagrado', 'épico', 'sagrado'), 3)
    assert d['genero'] == 'mito' and d['tons'] == ['sagrado', 'epico', 'sagrado'] and d['ajustes'] == []


def test_sem_direcao_e_roteiro_antigo_ficam_no_terror_do_canal():
    d = da.decidir({'atos': [{'ato': 1, 'trilha': 'misterio'}]}, 3)
    assert d['genero'] == 'terror' and d['tons'] == ['terror', 'terror', 'terror']
    bloco = {'tela': {'imagem': 'um terreiro à noite'}}
    assert 'dark folk-horror film' in prompt_imagem(bloco) and 'teal and amber' in prompt_imagem(bloco)


def test_tom_fora_da_lista_herda_o_anterior():
    d = da.decidir(_esc('drama', 'melancolia', 'neon roxo', 'esperanca'), 3)
    assert d['tons'] == ['melancolia', 'melancolia', 'esperanca']
    assert any('fora da lista' in a for a in d['ajustes'])


def test_carimbo_leva_o_tom_do_ato_ao_prompt_da_imagem():
    d = da.decidir(_esc('mito', 'sagrado', 'epico', 'sagrado'), 3)
    blocos = da.carimbar([{'ordem': 1, 'ato': 1, 'tela': {'imagem': 'Oxum na beira do rio'}},
                          {'ordem': 2, 'ato': 2, 'tela': {'imagem': 'a guerra no reino'}}], d)
    p1, p2 = prompt_imagem(blocos[0], 'ketu'), prompt_imagem(blocos[1], 'ketu')
    assert 'warm luminous golden light' in p1 and 'folk-horror' not in p1 and 'teal and amber' not in p1
    assert 'mythic epic film' in p2 and 'firelight' in p2
    # o traço e as proibições do canal não mudam com o tom
    for p in (p1, p2):
        assert 'semi-realistic painted look' in p and 'no gore' in p and 'Yoruba' in p


def test_tom_terror_e_exatamente_o_prompt_base_de_13_11():
    from tronqueira.montagem import base_do_tom
    assert base_do_tom('terror') == PROMPT_BASE
    assert all(base_do_tom(t) != PROMPT_BASE for t in da.TONS if t != 'terror')


def test_miniatura_usa_o_tom_que_domina_o_episodio():
    blocos = [{'luz': 'terror'}] * 3 + [{'luz': 'esperanca'}] * 2
    assert da.tom_dominante(blocos) == 'terror'
    assert da.tom_dominante([{}, {}]) == 'terror'
    assert da.tom_dominante([{'luz': 'sagrado'}, {'luz': 'epico'}, {'luz': 'sagrado'}]) == 'sagrado'


def test_epoca_da_cena_manda_no_cenario_e_sem_ela_vale_a_tradicao():
    com = {'tela': {'imagem': 'o malandro na mesa de jogo', 'epoca': 'Lapa, Rio de Janeiro, anos 1940'}}
    sem = {'tela': {'imagem': 'o malandro na mesa de jogo'}}
    p_com, p_sem = prompt_imagem(com, 'ketu'), prompt_imagem(sem, 'ketu')
    assert 'Lapa, Rio de Janeiro, anos 1940' in p_com and 'Yoruba' not in p_com and 'no anachronisms' in p_com
    assert 'Yoruba' in p_sem
    iberia = prompt_imagem({'tela': {'imagem': 'o rei no salão', 'epoca': 'Sevilha, Castela, século XIV'}}, 'umbanda')
    assert 'Iberian Europeans' in iberia
    longa = {'tela': {'imagem': 'x', 'epoca': 'a' * 200}}
    assert 'Yoruba' in prompt_imagem(longa, 'ketu')        # campo fora do tamanho é ignorado
