import json

from tronqueira import db, revisao_corte as rc

USO = {'input_tokens': 10, 'output_tokens': 10}
BOM = {'entende_sozinho': True, 'gancho': True, 'recompensa': True, 'final': True, 'titulo_fiel': True,
       'capa_fiel': True, 'detalhe_inventado': False, 'nota': 4, 'motivo': 'ok'}
ROT = {'blocos': [{'ordem': i, 'narracao': f'narração do bloco {i}'} for i in range(1, 11)]}


def test_revisor_ve_so_o_trecho_titulo_e_capa():
    vistos = []

    def chamar(modelo, sistema, usuario, max_saida):
        vistos.append(json.loads(usuario))
        return BOM, USO
    bons, ruins = rc.filtrar(db.conectar(':memory:'), 'EP-T', {**ROT, 'titulo_de_trabalho': 'SEGREDO'},
                             [{'bloco_inicial': 3, 'bloco_final': 5, 'titulo': 'Título', 'capa': ['A', 'capa']}], chamar)
    assert len(bons) == 1 and not ruins
    p = vistos[0]
    assert p['narracao_do_video'] == 'narração do bloco 3 narração do bloco 4 narração do bloco 5'
    assert p['capa'] == 'A / capa' and 'SEGREDO' not in json.dumps(p, ensure_ascii=False)


def test_reprova_sem_recompensa_detalhe_inventado_ou_nota_baixa():
    assert rc.julgar(BOM) == []
    erros = rc.julgar({**BOM, 'recompensa': False, 'detalhe_inventado': True, 'nota': 2})
    assert 'só promete, não entrega nada antes do fim' in erros
    assert 'título ou capa inventam detalhe' in erros and 'nota 2 (mínimo 3)' in erros


def test_sem_parecer_valido_nao_aprova_e_tenta_duas_vezes():
    chamadas = []

    def chamar(modelo, sistema, usuario, max_saida):
        chamadas.append(1)
        return {'nota': 'alta'}, USO
    r = rc.revisar(db.conectar(':memory:'), 'EP-T:cortes:revisao:b03-b05', ['x'], 't', None, chamar)
    assert r['ok'] is False and len(chamadas) == 2 and r['erros'] == ['revisão cega sem parecer válido']


def test_corte_reprovado_sai_com_o_motivo():
    def chamar(modelo, sistema, usuario, max_saida):
        return {**BOM, 'entende_sozinho': False, 'motivo': 'não se sabe quem é ela'}, USO
    bons, ruins = rc.filtrar(db.conectar(':memory:'), 'EP-T', ROT,
                             [{'bloco_inicial': 6, 'bloco_final': 8, 'titulo': 't', 'capa': None}], chamar)
    assert not bons and ruins[0]['revisao']['erros'] == ['não se entende sozinho']


def test_parecer_com_true_e_nota_em_texto_vale_como_parecer():
    # 13/12: o EP-0015 (b08-b12) e o EP-0016 (b23-b27) tiveram nota "5" e tudo "true", e saíram sem corte
    texto = {k: ('false' if k == 'detalhe_inventado' else 'true') for k in rc.PERGUNTAS}
    chamadas = []

    def chamar(modelo, sistema, usuario, max_saida):
        chamadas.append(1)
        return {**texto, 'nota': '5', 'motivo': 'ok'}, USO
    r = rc.revisar(db.conectar(':memory:'), 'EP-T:cortes:revisao:b08-b12', ['x'], 't', None, chamar)
    assert r['ok'] is True and len(chamadas) == 1 and r['parecer']['nota'] == 5


def test_texto_ambiguo_continua_invalido_e_false_em_texto_reprova():
    assert not rc.valido(rc.normalizar({**BOM, 'gancho': 'sim'}))
    assert not rc.valido(rc.normalizar({**BOM, 'nota': True}))
    p = rc.normalizar({**BOM, 'recompensa': 'False', 'nota': '3'})
    assert rc.valido(p) and rc.julgar(p) == ['só promete, não entrega nada antes do fim']
