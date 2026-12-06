import pytest

from tronqueira import db, livro_caixa
from tronqueira.livro_caixa import operacao


def test_livro_tem_limite_proprio_e_nao_conta_no_teto_do_canal(monkeypatch):
    con = db.conectar(':memory:')
    monkeypatch.setitem(livro_caixa.TETOS_PROJETO, 'LIVRO', 50)
    with operacao(con, 'LIVRO-01:cap01:prosa', 'claude', 30) as op:
        op.concluir(30)
    assert livro_caixa.gasto_centavos(con, '2000-01-01') == 0          # fora do teto mensal do canal
    assert livro_caixa.gasto_do_projeto(con, 'LIVRO') == 30
    with pytest.raises(livro_caixa.TetoAtingido):
        with operacao(con, 'LIVRO-01:cap02:prosa', 'claude', 30) as op:
            op.concluir(30)


def test_episodio_continua_no_teto_do_canal():
    con = db.conectar(':memory:')
    with operacao(con, 'EP-0101:roteiro', 'claude', 5) as op:
        op.concluir(5)
    assert livro_caixa.gasto_centavos(con, '2000-01-01') == 5
    assert livro_caixa.projeto_do_op('EP-0101') is None and livro_caixa.projeto_do_op('LIVRO-01') == 'LIVRO'
