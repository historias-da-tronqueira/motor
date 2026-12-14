from tronqueira import continuidade as ct
from tronqueira.montagem import prompt_imagem

ESC = {'cenarios': [{'id': 'c1', 'descricao': 'barracão de chão batido, paredes caiadas, lamparinas'},
                    {'id': 'c2', 'descricao': 'encruzilhada de terra sob uma gameleira', 'epoca': 'interior de Goiás, anos 1950'}],
       'personagens': [{'nome': 'Seu Zé', 'aparencia': 'homem de 60 anos'}]}


def _b(n, cen, hora, **kw):
    return {'ordem': n, 'tela': {'imagem': 'cena', 'cenario': cen, 'hora': hora, **kw}}


def test_cenario_inexistente_personagem_fora_do_elenco_e_hora_que_pula():
    blocos = [_b(1, 'c1', 'noite', personagens=['Seu Zé']), _b(2, 'c1', 'dia', personagens=['Dona Maria']),
              _b(3, 'c9', 'noite')]
    regras = [(e['bloco'], e['regra']) for e in ct.conferir(ESC, blocos)]
    assert (2, 'C3') in regras and (2, 'C2') in regras and (3, 'C1') in regras and len(regras) == 3


def test_passagem_de_tempo_marcada_libera_a_troca_de_hora():
    blocos = [_b(1, 'c1', 'noite'), _b(2, 'c1', 'amanhecer', passagem_de_tempo=True), _b(3, 'c2', 'dia')]
    assert ct.conferir(ESC, blocos) == []


def test_roteiro_antigo_sem_cenarios_nao_e_conferido():
    assert ct.conferir({}, [_b(1, 'x', 'noite'), _b(2, 'x', 'dia')]) == []


def test_descricao_fixa_hora_e_estado_entram_no_prompt():
    b = ct.carimbar([_b(4, 'c2', 'noite', continuidade='roupa molhada da chuva')], ESC)[0]
    p = prompt_imagem(b, 'umbanda')
    assert 'encruzilhada de terra sob uma gameleira' in p and 'interior de Goiás, anos 1950' in p
    assert 'Time of day: night' in p and 'Continuity: roupa molhada da chuva' in p


def test_hora_que_pula_sem_aviso_na_narracao_fica_na_hora_anterior():
    blocos = [_b(1, 'c1', 'noite'), _b(2, 'c1', 'dia'), _b(3, 'c2', 'dia')]
    avisos = ct.corrigir_hora(ESC, blocos)
    assert blocos[1]['tela']['hora'] == 'noite' and len(avisos) == 1
    assert ct.conferir(ESC, blocos) == []


def test_narracao_que_fala_do_tempo_vira_passagem_de_tempo():
    blocos = [_b(1, 'c1', 'noite'), {**_b(2, 'c1', 'amanhecer'), 'narracao': 'Quando amanheceu, o barracão estava vazio.'}]
    ct.corrigir_hora(ESC, blocos)
    assert blocos[1]['tela']['hora'] == 'amanhecer' and blocos[1]['tela']['passagem_de_tempo'] is True
    assert ct.conferir(ESC, blocos) == []


def test_corrigir_nao_mexe_em_cenario_errado_nem_em_roteiro_antigo():
    blocos = [_b(1, 'c1', 'noite'), _b(2, 'c9', 'dia')]
    assert ct.corrigir_hora(ESC, blocos) == [] and blocos[1]['tela']['hora'] == 'dia'
    assert ct.corrigir_hora({}, [_b(1, 'x', 'noite'), _b(2, 'x', 'dia')]) == []


def test_aparencia_do_personagem_vai_para_o_pedido_de_cada_cena():
    from tronqueira import continuidade, montagem
    esc = {'personagens': [{'nome': 'Seu Aurélio', 'aparencia': 'homem de 70 anos, pele negra, barba branca, chapéu de palha.'},
                           {'nome': 'Dona Lúcia', 'aparencia': 'mulher de 40 anos, vestido azul'}]}
    blocos = [{'ordem': 1, 'tela': {'imagem': 'ele na varanda', 'personagens': ['Seu Aurélio']}},
              {'ordem': 2, 'tela': {'imagem': 'os dois na cozinha', 'personagens': ['seu aurelio', 'Dona Lúcia']}},
              {'ordem': 3, 'tela': {'imagem': 'a estrada vazia'}}]
    continuidade.carimbar(blocos, esc)
    p1, p2, p3 = (montagem.prompt_imagem(b) for b in blocos)
    assert 'Seu Aurélio: homem de 70 anos, pele negra, barba branca, chapéu de palha' in p1
    assert 'Dona Lúcia: mulher de 40 anos' in p2 and 'Seu Aurélio' in p2
    assert 'Characters in this scene' not in p3
