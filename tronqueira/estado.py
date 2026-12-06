"""Banco de produção: abre o banco persistente (baixado da branch `estado`) e sincroniza o que vem do repositório.

Pautas e lotes de pesquisa aceitos vivem no repositório (data/pautas.jsonl, fila_p/lotes_aceitos/). A cada execução
eles são reimportados; a importação é idempotente (pautas novas entram, pautas existentes guardam o uso; fontes,
afirmações e vereditos são atualizados). O que só existe no banco (episódios, livro-caixa, publicações, métricas)
fica intocado.
"""
from pathlib import Path

from .acervo import importar_lote, importar_pautas
from .db import conectar

RAIZ = Path(__file__).resolve().parents[1]


def abrir_producao(caminho) -> 'sqlite3.Connection':
    con = conectar(str(caminho))
    importar_pautas(con, RAIZ / 'data' / 'pautas.jsonl')
    for z in sorted((RAIZ / 'fila_p' / 'lotes_aceitos').glob('lote*_aceito.zip')):
        importar_lote(con, z, z.name[4:6])
    return con


def resumo_de_gastos(con) -> dict:
    """Gasto do mês e de cada episódio do mês, para o relatório e para a issue de acompanhamento."""
    from . import livro_caixa
    from .db import agora
    _, mes = livro_caixa._inicio_do_dia_e_mes(agora())
    por_ep = {}
    for r in con.execute("""SELECT substr(op_id, 1, instr(op_id, ':') - 1) AS ep,
                                   SUM(CASE WHEN status='ok' THEN cost_cents WHEN status IN ('pending','unknown')
                                            THEN estimate_cents ELSE 0 END) AS c
                            FROM operations WHERE created_at >= ? GROUP BY ep""", (mes,)):
        por_ep[r['ep']] = int(r['c'] or 0)
    return {'mes_centavos': livro_caixa.gasto_centavos(con, mes), 'teto_mes_centavos': livro_caixa.TETO_MES_CENTAVOS,
            'por_episodio_centavos': por_ep}
