import re


CLAIMS = {'CLM-E25-006': {'pauta_id': 'E25', 'status': 'supported', 'narrative_use': 'afirmar',
                          'proposition': 'Meyer situa Antônia Maria de Beja em Recife por volta de 1718; seu percurso exato de degredo é incerto.'},
          'CLM-E25-001': {'pauta_id': 'E25', 'status': 'supported', 'narrative_use': 'afirmar',
                          'proposition': 'María de Padilla foi amante de Pedro I de Castela e teve filhos com ele.'}}


def test_so_id_exato_resolve_texto_aproximado_so_sugere():
    from tronqueira.portao_fontes import resolver_fonte, sugerir_fonte
    # auditoria S03-03: antes o texto aproximado virava o ID e aprovava o bloco
    assert resolver_fonte('Meyer: Antônia Maria de Beja em Recife por volta de 1718', CLAIMS, 'E25') is None
    assert sugerir_fonte('Meyer: Antônia Maria de Beja em Recife por volta de 1718', CLAIMS, 'E25') == 'CLM-E25-006'
    assert resolver_fonte('fonte CLM-E25-001', CLAIMS, 'E25') == 'CLM-E25-001'
    assert resolver_fonte('Qualquer coisa sobre Ogum', CLAIMS, 'E25') is None


def test_texto_no_lugar_do_id_reprova_com_sugestao():
    from tronqueira.portao_fontes import avaliar
    rot = {'pauta_id': 'E25', 'categoria': 'Interpretação de autor ou corrente',
           'blocos': [{'ordem': 1, 'tela': {'imagem': 'porto'}, 'narracao': 'Ela chegou ao Recife.',
                       'fontes': ['Meyer: Antônia Maria de Beja em Recife por volta de 1718']}]}
    r = avaliar(rot, CLAIMS)
    assert not r['ok'] and r['erros'][0]['regra'] == 'R1' and 'talvez CLM-E25-006' in r['erros'][0]['msg']


def test_apoiada_com_uso_atribuir_exige_marca_oral():
    from tronqueira.portao_fontes import avaliar
    claims = {'CLM-E25-009': {'pauta_id': 'E25', 'status': 'supported',
                              'narrative_use': "atribuir ('segundo X', 'contam que')", 'proposition': 'x'}}

    def rot(narr):
        return {'pauta_id': 'E25', 'categoria': 'Lenda popular',
                'blocos': [{'ordem': 1, 'tela': {'imagem': 'rua'}, 'narracao': narr, 'fontes': ['CLM-E25-009']}]}
    r = avaliar(rot('Ela foi rainha de Sevilha.'), claims)
    assert not r['ok'] and r['erros'][0]['regra'] == 'R5' and 'atribuída' in r['erros'][0]['msg']
    assert avaliar(rot('Contam que ela foi rainha de Sevilha.'), claims)['ok']


def test_dossie_manda_atribuir_mesmo_com_fonte_forte():
    from tronqueira.portao_fontes import atribuir
    assert atribuir('atribuir') and atribuir("atribuir ('segundo X', 'contam que')")
    assert not atribuir('afirmar') and not atribuir(None)
