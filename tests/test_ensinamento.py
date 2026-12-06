from tronqueira import portao_fontes as pf
from tronqueira.roteiro import _ja_ditos

C = {'CLM-E01-004': {'pauta_id': 'E01', 'status': 'attested', 'narrative_use': 'atribuir', 'sensitivity': None,
                     'protected_narrative': 0, 'narrative_origin': None},
     'CLM-E01-002': {'pauta_id': 'E01', 'status': 'supported', 'narrative_use': 'afirmar', 'sensitivity': None,
                     'protected_narrative': 0, 'narrative_origin': None}}


def _b(n, fontes, narr='Dizem que ele guarda entradas e abre e fecha caminhos, e o homem ouviu calado na esquina.'):
    return {'ordem': n, 'narracao': narr, 'tela': {'imagem': 'a esquina à noite'}, 'fontes': fontes}


def test_ensinamento_citado_em_dois_blocos_reprova_no_segundo():
    rot = {'pauta_id': 'E01', 'categoria': 'Ficção com entidade',
           'blocos': [_b(6, ['CLM-E01-004']), _b(20, ['CLM-E01-004']), _b(32, ['CLM-E01-004'])]}
    r15 = [e for e in pf.avaliar(rot, C)['erros'] if e['regra'] == 'R15']
    assert [e['bloco'] for e in r15] == [20, 32] and 'bloco 6' in r15[0]['msg']


def test_fato_do_enredo_pode_voltar_em_outro_bloco():
    rot = {'pauta_id': 'E01', 'categoria': 'Ficção com entidade',
           'blocos': [_b(3, ['CLM-E01-002'], 'O terreiro chamava assim os guardiões das ruas.'),
                      _b(9, ['CLM-E01-002'], 'Os mesmos nomes voltaram à boca do povo naquela noite.')]}
    assert not [e for e in pf.avaliar(rot, C)['erros'] if e['regra'] == 'R15']


def test_atos_seguintes_recebem_os_ensinamentos_ja_ditos():
    atos = [[{'fontes': []}, {'fontes': ['CLM-E01-004', 'CLM-E01-002']}], [{'fontes': ['CLM-E01-004']}]]
    assert _ja_ditos(atos, C) == [{'afirmacao': 'CLM-E01-004', 'bloco': 2}]
