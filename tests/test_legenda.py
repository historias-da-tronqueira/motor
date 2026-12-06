"""Conserto de tempos impossíveis na legenda (EP-0001, legendas 151 e 152)."""
from tronqueira import legenda

SRT = """149
00:06:11,930 --> 00:06:13,040
Não olhou para trás,

150
00:06:13,150 --> 00:06:21,130
nem para o homem que a tinha tomado,

151
00:06:21,170 --> 00:06:21,130
nem para as que a tinham ferido.

152
00:06:21,170 --> 00:06:21,130
Atravessou o terreiro e entrou outra vez

153
00:06:21,170 --> 00:06:22,860
na floresta, de onde um dia tinha saído.
"""


def test_redistribui_a_janela_da_anterior_esticada_e_mantem_a_ordem():
    b, n = legenda.consertar(legenda.ler(SRT))
    assert n == 3                                         # a 150 esticada entra junto com as duas quebradas
    for (a, z, _), (a2, _, _) in zip(b, b[1:]):
        assert z > a and a2 >= z                          # nenhuma ao contrário, nenhuma sobreposta
    assert all(z - a >= legenda.MIN_S for a, z, _ in b)
    assert abs(b[1][0] - 373.15) < 0.01 and b[3][1] <= b[4][0]   # começa onde a 150 começava, termina antes da 153
    assert b[4] == [381.17, 382.86, 'na floresta, de onde um dia tinha saído.']


def test_legenda_boa_nao_muda():
    srt = "1\n00:00:01,000 --> 00:00:03,000\nOlá\n\n2\n00:00:03,100 --> 00:00:05,000\nmundo\n"
    b, n = legenda.consertar(legenda.ler(srt))
    assert n == 0 and legenda.escrever(b).strip() == srt.strip()
