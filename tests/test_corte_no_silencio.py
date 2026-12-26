"""O corte entre blocos nunca fica dentro da fala quando há silêncio por perto (EP-0035, 26/12/2026)."""
from tronqueira.midia import encostar_no_silencio

SIL = [(4.6, 5.4), (9.9, 10.6), (20.0, 20.6)]


def test_corte_no_silencio_fica_e_corte_na_fala_vai_ao_mais_proximo():
    cortes, mudou = encostar_no_silencio([0.0, 5.3, 10.7, 25.0], SIL)
    assert cortes == [0.0, 5.3, 10.25, 25.0] and mudou == [[10.7, 10.25]]
    assert encostar_no_silencio([0.0, 3.6, 25.0], SIL)[0][1] == 5.0           # um segundo antes da pausa, como no servidor


def test_sem_silencio_perto_ou_atropelando_o_vizinho_nao_mexe():
    assert encostar_no_silencio([0.0, 15.0, 25.0], SIL) == ([0.0, 15.0, 25.0], [])
    assert encostar_no_silencio([0.0, 5.0, 5.6, 25.0], SIL)[0] == [0.0, 5.0, 5.6, 25.0]     # o único silêncio já é do corte anterior
    assert encostar_no_silencio([0.0, 25.0], []) == ([0.0, 25.0], [])
