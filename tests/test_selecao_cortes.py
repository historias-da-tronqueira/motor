import copy
import json

import pytest

from tronqueira import microarcos as M, selecao_cortes as S
from tronqueira import revisao_corte as RC


def fixture():
    bs = [{"ordem": i, "ato": 1, "funcao": "conflito", "narracao": f"narrativa {i}",
           "microarco": {"id": "M1", "papel": p}}
          for i, p in enumerate(("abertura", "progressao", "progressao", "recompensa"), 1)]
    bs += [{"ordem": i, "ato": 2, "funcao": "conflito", "narracao": f"narrativa {i}"} for i in range(5, 9)]
    rot = {"episode_id": "EP-SINTETICO", "blocos": bs}
    plano = {"estado": "valido", "erros": [], "candidatos": [{"id": "M1", "ato": 1}]}
    M.atualizar(rot, plano)
    tl = {"cenas": [{"inicio": i * 18, "duracao_s": 18} for i in range(8)]}
    gate = {k: k != "detalhe_inventado" for k in RC.PERGUNTAS}
    gate["nota"] = 4
    cortes = [{"blocos": [1, 4], "titulo": "t", "capa": ["A capa"], "revisao": gate},
              {"blocos": [5, 8], "titulo": "t2", "revisao": {**gate, "gancho": False}},
              {"blocos": [2, 3]}, {"blocos": [5, 8], "ok": False}]
    return rot, tl, cortes


def parecer(item, nome, nota=4):
    return {"id": item["id"], "avaliador": nome, "rubrica": S.RUBRICA,
            "notas": {k: nota for k in S.PESOS},
            "evidencias": {k: {"trecho": item["narracao"], "justificativa": "exemplo sintético"} for k in S.PESOS}}


def test_pool_blindagem_e_deduplicacao():
    rot, tl, cortes = fixture()
    r = S.catalogar(rot, tl, cortes)
    assert len(r["candidatos"]) == len(r["excluidos"]) == 2
    a, b = r["candidatos"]
    assert a["origens"] == ["planejado:M1", "legado"] and a["variantes"][0]["gate"] == "aprovado"
    assert b["variantes"][0]["gate"] == "reprovado"
    p, chave = S.pacote_cego(r["candidatos"], "sal-privado-teste")
    assert all(set(i) == {"id", "narracao", "duracao_s"} for i in p["itens"])
    assert "EP-SINTETICO" not in json.dumps(p) and "planejado" not in json.dumps(p)
    assert len(chave) == 2
    assert p == S.pacote_cego(list(reversed(r["candidatos"])), "sal-privado-teste")[0]
    custodia = S.selar(p, chave, [], r['excluidos'])
    assert S.conferir_pacote(p, custodia) == chave
    trocado = copy.deepcopy(custodia)
    ids = list(trocado['chave'])
    trocado['chave'][ids[0]], trocado['chave'][ids[1]] = trocado['chave'][ids[1]], trocado['chave'][ids[0]]
    with pytest.raises(ValueError):
        S.conferir_pacote(p, trocado)
    alterado = copy.deepcopy(p)
    alterado['itens'][0]['narracao'] += ' alteração'
    with pytest.raises(ValueError):
        S.conferir_pacote(alterado, custodia)


def test_nota_dois_avaliadores_e_selecao_sem_burlar_gate():
    rot, tl, cortes = fixture()
    p, chave = S.pacote_cego(S.catalogar(rot, tl, cortes)["candidatos"], "sal-privado-teste")
    ps = [parecer(i, n, 5) for i in p["itens"] for n in ("A", "B")]
    r = S.pontuar(p, ps)
    assert all(v["score"] == 100 for v in r.values())
    s = S.recomendar(chave, r)
    assert s["autoriza_publicacao"] is False
    assert len(s["selecionados"]["EP-SINTETICO"]) == 1 and len(s["fila_de_revisao"]) == 1
    assert chave[s["selecionados"]["EP-SINTETICO"][0]]["blocos"] == [1, 4]
    assert all(v["estado"] == "pendente" for v in S.pontuar(p, []) .values())


def test_divergencia_e_parecer_invalido():
    rot, tl, cortes = fixture()
    p, _ = S.pacote_cego(S.catalogar(rot, tl, cortes)["candidatos"], "sal-privado-teste")
    i = p["itens"][0]
    a, b = parecer(i, "A", 5), parecer(i, "B", 2)
    assert S.pontuar(p, [a, b])[i["id"]]["estado"] == "divergente"
    with pytest.raises(ValueError):
        S.pontuar(p, [a, {**a, "avaliador": " a "}])
    for invalido in (True, 0, 6, 4.5, float("nan")):
        x = copy.deepcopy(a)
        x["notas"]["gancho"] = invalido
        with pytest.raises(ValueError):
            S.pontuar(p, [x])
    a["evidencias"]["gancho"]["trecho"] = "inventado"
    with pytest.raises(ValueError):
        S.pontuar(p, [a])


def test_calibracao_sem_inventar_vinculos_ou_aprender():
    rot, tl, cortes = fixture()
    p, chave = S.pacote_cego(S.catalogar(rot, tl, cortes)["candidatos"], "sal-privado-teste")
    r = S.pontuar(p, [parecer(i, n) for i in p["itens"] for n in ("A", "B")])
    l = {"schema": 1, "lote_id": "teste", "data_referencia": "2026-12-08",
         "tipo": "snapshot_descritivo", "fonte": "muse",
         "registros": [{"plataforma": "instagram", "registro_id": "local-1", "metricas": {"views": 100, "skip_3s_pct": 30,
                       "duracao_s": 70, "tempo_medio_s": 35}}]}
    out = S.calibrar(l, chave, r, [])
    assert out["n_vinculados"] == 0 and out["correlacoes"]["views"]["score"]["rho"] is None
    v = {"registro_id": "local-1", "id": p["itens"][0]["id"], "evidencia": "recibo sintético"}
    out = S.calibrar(l, chave, r, [v])
    assert out["n_comparaveis"] == 1 and not out["autoriza_promocao"]
    with pytest.raises(ValueError):
        S.calibrar(l, chave, r, [v, v])
    assert S.spearman([(1, 3), (2, 2), (3, 1)]) == -1
    assert S.spearman([(1, 2), (1, 3), (1, 4)]) is None


def test_selecao_sem_sobreposicao_e_sem_forcar_tres():
    chave = {str(i): {"episodio": "EP", "blocos": b, "variantes": [{"gate": "aprovado"}]}
             for i, b in enumerate(([1, 4], [3, 6], [7, 10], [11, 14]))}
    r = {k: {"estado": "comparavel", "score": v, "notas": {"gancho": 4, "autonomia": 4}}
         for k, v in zip(chave, (80, 90, 80, 60))}
    assert S.recomendar(chave, r)["selecionados"] == {"EP": ["1", "2"]}


def test_legacy_nota_fora_da_escala_rejeitada():
    gate = {k: k != "detalhe_inventado" for k in RC.PERGUNTAS}
    for n in (True, 6, 0, 4.5, float("nan"), float("inf")):
        assert not RC.valido({**gate, "nota": n})
    assert RC.valido({**gate, "nota": 4}) and RC.valido({**gate, "nota": 4.0})


def test_ativacao_explicita(monkeypatch):
    monkeypatch.delenv("TRONQUEIRA_SELECAO_CORTES", raising=False)
    assert not S.ativo()
    monkeypatch.setenv("TRONQUEIRA_SELECAO_CORTES", "shadow")
    assert S.ativo()
