import copy

import pytest

from tronqueira import growth_conversao as G, cortes, meta, shorts


def entrada(comercial=False):
    d = {"id": "livro-teste", "tipo": "livro", "placement": "bio_shared", "escopo": "destino",
         "aprovado": True, "rota_verificada": True, "evidencia": "fixture", "regra_atribuicao": "regra-teste",
         "verificado_em": "2026-12-08T00:00:00-03:00", "valido_ate": "2027-01-01T00:00:00-03:00",
         "url": "https://example.org/livro?origem=teste", "tracking": "owned_utm",
         "utm_autorizado": True, "host_proprio": "example.org"}
    return {"schema": 1, "kind": "fixture", "experiment_id": "GROWTH-CTA-T01",
            "sealed_at": "2026-12-09T00:00:00-03:00", "seed": "semente-fixa", "hypothesis": "teste",
            "primary_metric": "seguidores_por_mil_views",
            "arms": {"A": {"cta": "canal"}, "B": {"cta": "livro", "destination": d} if comercial else {"cta": "seguir"}},
            "units": [{"publication_id": "p"+str(i), "pair_id": "par1", "creative_id": "c"+str(i),
                       "platform": "instagram", "scheduled_at": f"2026-12-{10+i}T15:00:00-03:00"} for i in (1, 2)]}


def test_determinismo_pares_e_protecao_selo():
    e = entrada()
    p = G.planejar(e)
    assert p == G.planejar(e) and not p["autoriza_publicacao"]
    assert {x["arm"] for x in p["publications"]} == {"A", "B"}
    assert all(x["destination_id"] is None for x in p["publications"])
    p["publications"][0]["cta_code"] = "livro"
    with pytest.raises(ValueError):
        G.conferir_plano(p)
    e["units"][1]["platform"] = "facebook"
    with pytest.raises(ValueError):
        G.planejar(e)


def test_rota_comercial_e_utm_sem_falsa_atribuicao():
    e = entrada(True)
    p = G.planejar(e)
    b = next(x for x in p["publications"] if x["arm"] == "B")
    assert "utm_content=livro-teste" in b["proposed_url"] and "origem=teste" in b["proposed_url"]
    assert b["publication_id"] not in b["proposed_url"]
    d = e["arms"]["B"]["destination"]
    d["aprovado"] = False
    with pytest.raises(ValueError):
        G.planejar(e)
    d["aprovado"] = True
    d["url"] += "&utm_source=existente"
    with pytest.raises(ValueError):
        G.planejar(e)
    d["url"] = "https://example.org/livro"
    d["tracking"] = "none"
    with pytest.raises(ValueError):
        G.planejar(e)
    d["tracking"] = "native"
    assert next(x for x in G.planejar(e)["publications"] if x["arm"] == "B")["proposed_url"] == d["url"]
    for u in e["units"]:
        u["platform"] = "youtube"
    with pytest.raises(ValueError):
        G.planejar(e)


def recibos(p):
    return [{"publication_id": u["publication_id"], "plan_sha256": p["plan_sha256"],
             "platform": u["platform"], "native_id": "native-"+u["publication_id"],
             "published_at": u["scheduled_at"], "cta_code": u["cta_code"], "asset_variant": u["asset_variant"],
             "asset_sha256": ("a" if u["arm"] == "A" else "b")*64, "source_ref": "recibo sintético"}
            for u in p["publications"]]


def test_social_janela_exata_pareada_e_null():
    p = G.planejar(entrada())
    rs = recibos(p)
    ss = [{"publication_id": r["publication_id"], "native_id": r["native_id"], "platform": r["platform"],
           "collected_at": r["published_at"].replace("12-11", "12-12") if "12-11" in r["published_at"] else r["published_at"].replace("12-12", "12-13"),
           "scope": "publicacao", "source": "teste", "source_ref": "teste", "coverage_complete": True,
           "metrics": {"views": 100, "seguidores_atribuidos": 2 if r["cta_code"] == "seguir" else 0}}
          for r in rs]
    out = G.avaliar_social(p, rs, ss)
    assert out["comparacoes"][0]["mediana_B_menos_A"] == 20 and not out["autoriza_promocao"]
    assert out["cobertura_dias"]["1"]["unidades_com_valor"] == 2
    assert out["cobertura_dias"]["7"]["unidades_com_valor"] == 0
    ss[0]["metrics"]["seguidores_atribuidos"] = None
    assert G.avaliar_social(p, rs, ss)["comparacoes"][0]["n_pares"] == 0
    ss[0]["scope"] = "conta"
    with pytest.raises(ValueError):
        G.avaliar_social(p, rs, ss)
    ss[0]["scope"] = "publicacao"
    ss[0]["collected_at"] = "2026-12-30T15:00:00-03:00"
    with pytest.raises(ValueError):
        G.avaliar_social(p, rs, ss)
    rs[1]["asset_sha256"] = rs[0]["asset_sha256"]
    with pytest.raises(ValueError):
        G.avaliar_social(p, rs, [])


def coorte(p):
    return {"cohort_id": "coorte1", "destination_id": "livro-teste", "scope": "destino",
            "plan_sha256": p["plan_sha256"], "currency": "BRL", "source_ref": "fixture",
            "regra_atribuicao": "regra-teste", "start": "2026-12-11T00:00:00-03:00",
            "end": "2026-12-20T00:00:00-03:00", "as_of": "2026-12-30T00:00:00-03:00",
            "verified": True, "mature": True, "coverage_complete": True, "eligible_clicks": 100,
            "validated_first_customers": 2, "validated_orders": 3,
            "net_earnings_cents": 5000, "net_cash_received_cents": 1000, "cash_expenses_cents": 500,
            "costs": {"aquisicao": 100, "operacao": 200, "tributos_nao_descontados": 0, "trabalho": 500}}


def test_economia_centavos_caixa_maturacao_e_sem_dupla_contagem():
    p = G.planejar(entrada(True))
    c = coorte(p)
    a = G.avaliar_economia(p, [c])["coortes"][0]
    assert a["contribution_cents"] == 4200 and a["epc_cents"] == 50 and a["cash_roi"] == 1
    assert a["first_customer_rate"] == .02 and a["validated_orders"] == 3
    assert not a["atribuicao_por_publicacao"] and not a["atribuicao_causal_ao_experimento"]
    c["costs"]["trabalho"] = None
    assert G.avaliar_economia(p, [c])["coortes"][0]["contribution_cents"] is None
    c["mature"] = False
    assert G.avaliar_economia(p, [c])["coortes"][0]["epc_cents"] is None
    with pytest.raises(ValueError):
        G.avaliar_economia(p, [c, {**c, "cohort_id": "coorte2"}])
    c["scope"] = "publicacao"
    with pytest.raises(ValueError):
        G.avaliar_economia(p, [c])


def test_adaptadores_preservam_legado_e_um_cta():
    original = cortes.legenda_ass([], [], 70)
    assert original == cortes.legenda_ass([], [], 70, cta_code="canal")
    a = cortes.legenda_ass([], [], 70, cta_code="seguir")
    assert "SIGA PARA MAIS" in a and "A HISTÓRIA COMPLETA" not in a
    assert meta.legenda_corte("t", "l") == meta.legenda_corte("t", "l", cta_code="canal")
    assert "Publicidade" in meta.legenda_corte("t", "l", cta_code="parceiro")
    assert "história completa" not in meta.legenda_corte("t", "l", cta_code="livro").lower()
    assert shorts.descricao_short("l", "video") == shorts.descricao_short("l", "video", cta_code="canal")
    assert "https://" not in shorts.descricao_short("l", "video", cta_code="seguir")
    with pytest.raises(ValueError):
        shorts.descricao_short("l", "video", cta_code="livro")
    with pytest.raises(ValueError):
        cortes.legenda_ass([], [], 70, cta_code="{\\pos(1,1)}")
    assert cortes.indices({"blocos": [{"ordem": 1}]},
                          {"bloco_inicial": 1, "bloco_final": 1, "cta_code": "seguir"})["cta_code"] == "seguir"


def test_previa_deriva_render_e_legenda_do_mesmo_plano():
    p = G.planejar(entrada(True))
    b = next(x for x in p["publications"] if x["arm"] == "B")
    a = G.preparar_publicacao(p, b["publication_id"], "corte", "longo")
    assert a["render_kwargs"] == {"cta_code": "livro"} and "Livro vol. 1" in a["caption"]
    assert a["plan_sha256"] == p["plan_sha256"] and a["asset_variant"] == b["asset_variant"]
    assert not a["autoriza_publicacao"]
    with pytest.raises(ValueError):
        G.preparar_publicacao(p, "fora", "corte", "longo")
