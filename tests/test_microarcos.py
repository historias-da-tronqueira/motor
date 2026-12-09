import copy

from tronqueira import microarcos as M


def candidato(**kw):
    return {"id": "M1", "ato": 2, "tipo_gancho": "conflito",
            **{k: f"texto {k}" for k in M.CAMPOS_TEXTO},
            "claim_ids": ["CLM-TESTE"], **kw}


DOS = {"afirmacoes_usaveis": [{"claim_id": "CLM-TESTE"}]}


def blocos():
    return [{"ordem": i, "ato": 2, "funcao": "conflito",
             "narracao": " ".join(["palavra"] * 30),
             "microarco": {"id": "M1", "papel": p}}
            for i, p in enumerate(("abertura", "progressao", "progressao", "recompensa"), 1)]


def test_opt_in(monkeypatch):
    monkeypatch.delenv("TRONQUEIRA_MICROARCOS", raising=False)
    assert not M.ativo()
    monkeypatch.setenv("TRONQUEIRA_MICROARCOS", "shadow")
    assert M.ativo()
    monkeypatch.setenv("TRONQUEIRA_MICROARCOS", "1")
    assert not M.ativo()


def test_plano_ausente_vazio_e_legado():
    assert M.validar_plano(None, DOS)["estado"] == "ausente"
    assert M.validar_plano([], DOS)["estado"] == "sem_candidatos"
    e = {"titulo": "legado"}
    assert M.preparar_escaleta(e, DOS, False) == (e, None)
    assert M.preparar_escaleta({**e, M.CHAVE: [candidato()]}, DOS, False) == (e, None)
    assert M.candidatos_ato({M.CHAVE: 123}, 2) == []
    rot = {"blocos": blocos()}
    assert M.atualizar(rot) == rot and M.CHAVE not in rot
    assert M.observar_timeline(rot, {}, 61, 90) is None


def test_limites_e_claims_e_sanitizacao_integral():
    for invalido in ([candidato()] * 4, [candidato(), candidato()],
                    [candidato(ato=True)], [candidato(ato=4)],
                    [candidato(tipo_gancho=[])], [candidato(gancho="")],
                    [candidato(claim_ids=["CLM-INVENTADO"])], [candidato(claim_ids=[{}])],
                    [candidato(claim_ids=["CLM-TESTE", "CLM-TESTE"])], [None]):
        e, plano = M.preparar_escaleta({M.CHAVE: invalido}, DOS, True)
        assert plano["estado"] == "invalido" and e[M.CHAVE] == [] and plano["erros"]
    e, plano = M.preparar_escaleta({M.CHAVE: [candidato(nao_autorizado="x")]}, DOS, True)
    assert plano["estado"] == "valido" and "nao_autorizado" not in e[M.CHAVE][0]
    assert M.candidatos_ato(e, 1) == [] and len(M.candidatos_ato(e, 2)) == 1


def test_mapeamento_estima_sem_aprovar_e_recalcula_apos_reescrita():
    plano = M.validar_plano([candidato()], DOS)
    rot = {"blocos": blocos()}
    M.atualizar(rot, plano, 100)
    m = rot[M.CHAVE]["mapeamentos"][0]
    assert m["estado"] == "mapeado" and m["blocos"] == [1, 4] and m["duracao_estimada_s"] == 72
    rot["blocos"].insert(0, {"ordem": 1, "ato": 1, "narracao": "outro", "funcao": "gancho"})
    for i, b in enumerate(rot["blocos"], 1):
        b["ordem"] = i
    M.atualizar(rot)
    assert rot[M.CHAVE]["mapeamentos"][0]["blocos"] == [2, 5]
    rot["blocos"][2].pop("microarco")
    M.atualizar(rot)
    m = rot[M.CHAVE]["mapeamentos"][0]
    assert m["estado"] == "inconsistente" and "nao_contiguo" in m["motivos"] and m["blocos"] is None


def test_mapeamento_papeis_ritual_ato_ausencia():
    plano = M.validar_plano([candidato()], DOS)
    for campo, valor, motivo in (("funcao", "ritual", "ritual"), ("ato", 1, "ato_incorreto"),
                                ("narracao", "", "narracao_ausente"),
                                ("microarco", {"id": "M1", "papel": "recompensa"}, "sequencia_de_papeis")):
        bs = blocos()
        bs[1][campo] = valor
        assert motivo in M.mapear(plano, bs, 100)["mapeamentos"][0]["motivos"]
    bs = blocos()
    for b in bs:
        b.pop("microarco")
    assert M.mapear(plano, bs, 100)["mapeamentos"][0]["estado"] == "nao_realizado"


def test_estimativa_nao_elimina_e_timeline_real_e_vinculo_exato():
    rot = {"blocos": blocos()}
    M.atualizar(rot, M.validar_plano([candidato()], DOS), 140)
    assert "estimativa_fora_de_61_90s" in rot[M.CHAVE]["mapeamentos"][0]["avisos"]
    tl = {"cenas": [{"inicio": i * 18, "duracao_s": 18} for i in range(4)]}
    obs = M.observar_timeline(rot, tl, 61, 90)
    assert obs["candidatos"] == [{"id": "M1", "blocos": [1, 4], "duracao_real_s": 72, "na_janela": True}]
    assert M.identificar(obs, {"bloco_inicial": 1, "bloco_final": 4}) == "M1"
    assert M.identificar(obs, {"bloco_inicial": 2, "bloco_final": 4}) is None
    fora = copy.deepcopy(tl)
    fora["cenas"][-1]["duracao_s"] = 40
    assert not M.observar_timeline(rot, fora, 61, 90)["candidatos"][0]["na_janela"]
    assert M.observar_timeline(rot, {"cenas": []}, 61, 90)["estado"] == "timeline_incompativel"
