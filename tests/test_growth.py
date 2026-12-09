import copy
import sqlite3

import pytest

from tronqueira import aprendizado as A
from tronqueira import growth as G


def lote(tipo="snapshot_descritivo"):
    datado = tipo == "snapshot_datado"
    return {"schema": 1, "lote_id": "sintetico-v1", "fonte": "muse",
            "data_referencia": "2026-12-08", "tipo": tipo,
            "coletado_em": "2026-12-09T00:30:00Z" if datado else None,
            "registros": [{"plataforma": "instagram", "registro_id": "linha-1",
                           "shortcode": "teste_1" if datado else None,
                           "permalink": "https://www.instagram.com/reel/teste_1/" if datado else None,
                           "publicado_em": "2026-12-07T22:00:00-03:00" if datado else None,
                           "metricas": {"views": 100, "comentarios": 0, "viewers": 80,
                                        "alcance": None, "duracao_s": 60, "tempo_medio_s": 30,
                                        "skip_3s_pct": 40.0, "seguidores_atribuidos": 2}}]}


def test_quarentena_e_nulos():
    l = lote()
    assert G.janela(l, 1) == G.janela(l, 7) == []
    r = G.resumo(l)
    assert r["n_identificados"] == 0
    assert r["metricas"]["alcance"] == {"n": 0, "mediana": None, "soma_observada": None}
    assert r["metricas"]["comentarios"]["soma_observada"] == 0
    assert r["proporcao_assistida_pct"] == {"n": 1, "mediana": 50.0}
    assert r["metricas"]["viewers"]["soma_observada"] == 80


def test_janela_exata_por_dia_civil_com_fuso():
    l = lote("snapshot_datado")
    assert len(G.janela(l, 1)) == 1
    assert G.janela(l, 2) == G.janela(l, 7) == []
    l["registros"][0]["publicado_em"] = "2026-12-09T00:45:00Z"
    with pytest.raises(ValueError):
        G.janela(l, 1)


def test_importacao_isolada_idempotente_e_imutavel():
    con = sqlite3.connect(":memory:")
    l = lote()
    assert G.importar(con, l) == 1
    assert G.importar(con, copy.deepcopy(l)) == 0
    l["registros"][0]["metricas"]["views"] = 101
    with pytest.raises(ValueError):
        G.importar(con, l)
    assert con.execute("SELECT count(*) FROM growth_evidencias").fetchone()[0] == 1
    assert not con.execute("SELECT name FROM sqlite_master WHERE name='metricas_redes'").fetchall()


@pytest.mark.parametrize("campo,valor", [("views", -1), ("viewers", True), ("skip_3s_pct", 101),
                                         ("duracao_s", 0), ("tempo_medio_s", float("nan")),
                                         ("seguidores_atribuidos", 1.5)])
def test_rejeita_metricas_invalidas(campo, valor):
    l = lote()
    l["registros"][0]["metricas"][campo] = valor
    with pytest.raises(ValueError):
        G.validar(l)


def test_rejeita_duplicata_link_e_dados_sem_fuso():
    l = lote()
    l["registros"].append(copy.deepcopy(l["registros"][0]))
    with pytest.raises(ValueError):
        G.validar(l)
    l = lote("snapshot_datado")
    l["registros"][0]["permalink"] += "outro/"
    with pytest.raises(ValueError):
        G.validar(l)
    l = lote("snapshot_datado")
    l["coletado_em"] = "2026-12-09T00:30:00"
    with pytest.raises(ValueError):
        G.validar(l)


def test_importador_existente_preserva_campos_e_janela_estrita():
    con = sqlite3.connect(":memory:")
    r = {"plataforma": "instagram", "post_id": "x", "publicado_em": "2026-12-01T20:00:00-03:00",
         "views": 100, "viewers": 80, "skip_3s_pct": 41.0, "seguidores_atribuidos": 0, "alcance": None}
    A.importar(con, [r], "2026-12-02")
    A.importar(con, [{**r, "views": 200}], "2026-12-20")
    assert A.dataset_redes(con, 7, tolerancia_dias=0) == []
    d = A.dataset_redes(con, 1, tolerancia_dias=0)[0]
    assert d["skip_3s_pct"] == 41.0
    assert d["seguidores_atribuidos"] == 0 and d["viewers"] == 80 and "alcance" not in d
    assert A.dataset_redes(con, 7)[0]["idade"] == 1
