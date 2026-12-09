"""GROWTH-01.5: relatório de prontidão, sem liberar produção ou gastos."""
from . import growth

PORTOES = {
    "tecnico": ("ci_candidato", "revisao_independente", "regressao_legado", "isolamento_custos"),
    "sombra": ("historico_conciliado", "benchmark_cego", "render_real", "publicador_recibos", "rollback_estoque"),
    "piloto": ("plano_prospectivo", "orcamento_aprovado", "autorizacao_titular", "contas_operacionais"),
    "comercial": ("monet_h0_h1", "rota_valida", "atribuicao_economia", "disclosure"),
    "promocao": ("coortes_d1_d7", "economia_madura", "criterios_pre_registrados", "revisao_pos_piloto"),
}


def conferir(candidato, evidencias):
    """Atestações externas, não prova automática. Resultado sempre não autorizativo.

    Vincula cada parecer ao SHA consolidado; fixtures, referências vazias ou
    versões anteriores não são aceitas como prontidão real.
    """
    if (not isinstance(candidato, str) or len(candidato) != 40
            or any(c not in "0123456789abcdef" for c in candidato)):
        raise ValueError("SHA do candidato inválido")
    if not isinstance(evidencias, dict):
        raise ValueError("evidências devem ser um objeto")
    conhecidas = {k for ks in PORTOES.values() for k in ks}
    if set(evidencias) - conhecidas:
        raise ValueError("portão desconhecido")
    out = {}
    for fase, requisitos in PORTOES.items():
        estados = {}
        for k in requisitos:
            e = evidencias.get(k)
            ok = (isinstance(e, dict) and e.get("kind") == "observed"
                  and e.get("status") == "pass" and e.get("candidate_sha") == candidato
                  and isinstance(e.get("source_ref"), str) and bool(e["source_ref"].strip()))
            estados[k] = "atestado" if ok else "pendente"
        out[fase] = {"estado": "atestado" if all(x == "atestado" for x in estados.values()) else "bloqueado",
                     "requisitos": estados}
    return {"candidate_sha": candidato, "fases": out,
            "autoriza_producao": False, "autoriza_publicacao": False,
            "autoriza_gasto": False, "autoriza_promocao": False}


def conferir_historico(lote, con):
    """Importa em conexão descartável fornecida pelo operador (não produção)."""
    growth.validar(lote)
    if lote["tipo"] != "snapshot_descritivo":
        raise ValueError("homologação retrospectiva exige fotografia descritiva")
    n1, n2 = growth.importar(con, lote), growth.importar(con, lote)
    return {"resumo": growth.resumo(lote), "inseridos_primeira_execucao": n1,
            "inseridos_reexecucao": n2, "D1": len(growth.janela(lote, 1)),
            "D7": len(growth.janela(lote, 7)), "autoriza_promocao": False}
