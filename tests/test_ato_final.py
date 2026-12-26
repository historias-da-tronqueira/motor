"""X14: o último ato não pode recontar com outras palavras o que a história já contou (EP-0035, 26/12/2026)."""
from tronqueira.execucao import MAX_RECONTA, ato_final_reconta, avaliar_execucao

ANTES = ['O pescador acordou na areia e a canoa tinha sumido da praia.',
         'Olhou para o mar e viu o irmão remando sozinho na canoa roubada.',
         'Sentiu raiva, mas ergueu o remo quebrado e chamou o vento da barra.',
         'O vento empurrou a canoa de volta e o irmão desceu envergonhado.',
         'O pescador perdoou o irmão e os dois dividiram a rede cheia.']
RECONTA = ['O pescador acordou com areia na boca e a canoa tinha sumido.',
           'No mar, viu o irmão remando sozinho na canoa que era dele.',
           'O vento trouxe a canoa de volta, e o pescador perdoou o irmão.']
AVANCA = ['Naquela noite, a mãe acendeu a lamparina e contou de onde vinha aquele remo.',
          'Era do avô, que jurou nunca atravessar o canal em lua cheia.',
          'De manhã, os rapazes enterraram a peça embaixo da gameleira, em silêncio.']
FIM = 'A vela apagou. Mas a história continua andando por aí.'


def _roteiro(final):
    return [{'ordem': n, 'ato': a, 'narracao': t} for n, (a, t) in enumerate(
        [(1, 'Uma voz chama no escuro da vila.'), *((2, t) for t in ANTES), *((3, t) for t in final), (3, FIM)], 1)]


def _x14(blocos):
    return [e for e in avaliar_execucao(blocos) if e['regra'] == 'X14']


def test_ato_final_que_reconta_volta_para_o_roteirista_no_ato_certo():
    e = _x14(_roteiro(RECONTA))
    assert len(e) == 1 and e[0]['bloco'] == 7                # o primeiro bloco do último ato: é ele que será reescrito


def test_ato_final_que_avanca_passa():
    assert not _x14(_roteiro(AVANCA)) and ato_final_reconta(_roteiro(AVANCA)) < MAX_RECONTA / 2


def test_final_curto_ou_roteiro_sem_atos_nao_e_medido():
    assert ato_final_reconta(_roteiro(RECONTA[:1])) == 0.0
    assert ato_final_reconta([{'ordem': 1, 'narracao': 'a'}, {'ordem': 2, 'narracao': 'a'}]) == 0.0
