"""Imersão (titular, 07/12/2026): a versão se diz uma vez por ato ou pela boca de quem estava na cena; o narrador não
fecha a história com ressalva de quem comenta a prova. Pessoa real continua atribuída no próprio trecho."""
from tronqueira.portao_fontes import avaliar

CLAIMS = {
    'CLM-X-001': {'pauta_id': 'X', 'status': 'supported', 'narrative_use': 'atribuir', 'proposition': 'a',
                  'sensitivity': None},
    'CLM-X-002': {'pauta_id': 'X', 'status': 'supported', 'narrative_use': 'atribuir', 'proposition': 'b',
                  'sensitivity': None},
    'CLM-X-003': {'pauta_id': 'X', 'status': 'supported', 'narrative_use': 'atribuir', 'proposition': 'c',
                  'sensitivity': 'pessoa_real'},
}


def _rot(*blocos):
    return {'pauta_id': 'X', 'categoria': 'Lenda popular',
            'blocos': [{'ordem': i + 1, 'ato': ato, 'tela': {'imagem': 'cena'}, 'narracao': narr, 'fontes': fontes}
                       for i, (ato, narr, fontes) in enumerate(blocos)]}


def _regras(r):
    return sorted({e['regra'] for e in r['erros']})


def test_moldura_uma_vez_no_ato_vale_para_os_trechos_seguintes():
    r = avaliar(_rot((1, 'É assim que contam aquela noite: o vulto entrou pela porta.', ['CLM-X-001']),
                     (1, 'O vulto atravessou a sala e parou diante da mesa.', ['CLM-X-002'])), CLAIMS)
    assert r['ok'], r['erros']


def test_moldura_nao_atravessa_para_outro_ato():
    r = avaliar(_rot((1, 'É assim que contam aquela noite: o vulto entrou pela porta.', ['CLM-X-001']),
                     (2, 'O vulto atravessou a sala e parou diante da mesa.', ['CLM-X-002'])), CLAIMS)
    assert _regras(r) == ['R5']


def test_pessoa_real_atribui_no_proprio_trecho_pela_voz_da_cena():
    sem = avaliar(_rot((1, 'Contam que naquela noite tudo mudou.', ['CLM-X-001']),
                       (1, 'A médium foi chamada de charlatã.', ['CLM-X-003'])), CLAIMS)
    com = avaliar(_rot((1, 'Contam que naquela noite tudo mudou.', ['CLM-X-001']),
                       (1, 'Os jornais da semana chamavam a médium de charlatã.', ['CLM-X-003'])), CLAIMS)
    assert _regras(sem) == ['R5'] and com['ok'], com['erros']


def test_fechamento_com_ressalva_de_jornalista_reprova():
    r = avaliar(_rot((3, 'O que mudou de verdade, ninguém prova. O que se viu, ninguém esquece.', [])), CLAIMS)
    assert _regras(r) == ['R16']


def test_misterio_sem_ressalva_passa():
    r = avaliar(_rot((3, 'O que se viu naquela noite, ninguém esquece. E a vela, enfim, se apaga.', [])), CLAIMS)
    assert r['ok'], r['erros']
