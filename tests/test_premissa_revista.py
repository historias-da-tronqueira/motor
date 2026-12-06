from tronqueira import roteiro


def test_premissa_revista_do_exu_tem_um_so_eixo():
    p = roteiro._premissa_revista('I02')
    assert p and 'Eixo único' in p and 'terceira versão recolhida no Recife' in p


def test_pauta_sem_revisao_fica_com_a_do_veredito():
    assert roteiro._premissa_revista('I17') is None
