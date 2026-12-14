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


def test_ligado_desde_13_12():
    assert elenco.ATIVO is True


def test_referencia_compacta_para_o_lote_e_jpeg_pequeno(tmp_path):
    from PIL import Image
    arq = tmp_path / 'r.png'
    Image.new('RGB', (1536, 1536), (120, 60, 30)).save(arq)
    partes, instr = elenco.referencias({'tela': {'personagens': ['Seu Zé']}}, {'seu-ze': arq}, compacto=True)
    assert partes[0]['inlineData']['mimeType'] == 'image/jpeg'
    assert len(partes[0]['inlineData']['data']) < 60000 and 'Seu Zé' in instr


def test_lote_leva_os_retratos_de_quem_esta_na_cena(tmp_path, monkeypatch):
    from PIL import Image
    from tronqueira import db, midia
    arq = tmp_path / 'r.png'
    Image.new('RGB', (800, 800), (10, 10, 10)).save(arq)
    corpos = []

    def post(caminho, corpo):
        corpos.append(corpo)
        raise RuntimeError('parar depois de capturar o pedido')
    blocos = [{'ordem': 1, 'tela': {'imagem': 'um homem na encruzilhada', 'personagens': ['Seu Zé']}},
              {'ordem': 2, 'tela': {'imagem': 'a estrada vazia'}}]
    try:
        midia.gerar_imagens_lote(db.conectar(':memory:'), 'EP-T', blocos, 'umbanda', tmp_path / 'img', post=post,
                                 retratos={'seu-ze': arq})
    except RuntimeError:
        pass
    pedidos = corpos[0]['batch']['input_config']['requests']['requests']
    p1, p2 = pedidos[0]['request']['contents'][0]['parts'], pedidos[1]['request']['contents'][0]['parts']
    assert 'inlineData' in p1[0] and 'Character references' in p1[-1]['text']
    assert len(p2) == 1 and 'text' in p2[0]
