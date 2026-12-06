import base64

from tronqueira import db, elenco, midia

ROT = {'escaleta': {'personagens': [{'nome': 'Seu Zé', 'aparencia': 'homem de 60 anos, barba branca'},
                                    {'nome': 'seu zé', 'aparencia': 'repetido'}, {'nome': 'Sem aparência'}]},
       'blocos': [{'ordem': 1, 'luz': 'terror'}]}
PNG = base64.b64encode(b'\x89PNG fake').decode()


def test_elenco_sem_repetir_e_so_com_aparencia():
    assert [p['chave'] for p in elenco.elenco(ROT)] == ['seu-ze']


def test_retrato_pago_uma_vez_e_referencia_entra_na_cena(tmp_path):
    con = db.conectar(':memory:')
    pedidos = []

    def post(url, corpo, **k):
        pedidos.append(corpo)
        return {'candidates': [{'content': {'parts': [{'inlineData': {'mimeType': 'image/png', 'data': PNG}}]}}]}
    r = elenco.gerar_retratos(con, 'EP-T', ROT, 'umbanda', tmp_path, post=post)
    assert list(r) == ['seu-ze'] and len(pedidos) == 1
    assert elenco.gerar_retratos(con, 'EP-T', ROT, 'umbanda', tmp_path, post=post) == r and len(pedidos) == 1
    partes, instrucao = elenco.referencias({'tela': {'personagens': ['Seu Zé', 'Outro']}}, r)
    assert len(partes) == 1 and partes[0]['inlineData']['mimeType'] == 'image/png'
    assert 'reference image 1 is Seu Zé' in instrucao
    assert elenco.referencias({'tela': {'personagens': ['Seu Zé']}}, None) == ([], '')


def test_imagem_da_cena_leva_o_retrato_so_quando_ha_retratos(tmp_path):
    ret = tmp_path / 'seu-ze.png'
    ret.write_bytes(b'\x89PNG fake')
    corpos = []

    def post(url, corpo, **k):
        corpos.append(corpo)
        return {}
    bloco = {'ordem': 3, 'tela': {'imagem': 'o velho na porteira', 'personagens': ['Seu Zé']}}
    con = db.conectar(':memory:')
    midia.gerar_imagem_avulsa(con, 'EP-T', bloco, 'umbanda', tmp_path, 1, post=post)
    midia.gerar_imagem_avulsa(con, 'EP-T', bloco, 'umbanda', tmp_path, 2, post=post, retratos={'seu-ze': ret})
    sem, com = corpos[0]['contents'][0]['parts'], corpos[1]['contents'][0]['parts']
    assert len(sem) == 1 and 'text' in sem[0]
    assert len(com) == 2 and 'inlineData' in com[0] and 'Character references' in com[1]['text']


def test_desligado_por_padrao():
    assert elenco.ATIVO is False
