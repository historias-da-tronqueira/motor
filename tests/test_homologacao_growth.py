"""Integra os quatro incrementos sem chamadas de IA, rede, publicação ou banco real."""
import copy
import sqlite3
import subprocess
from datetime import datetime, timedelta

import pytest
from PIL import Image, ImageChops

from tronqueira import cortes, growth, growth_conversao as G, homologacao_growth as H
from tronqueira import microarcos as M, selecao_cortes as S, revisao_corte as RC


def historico():
    return {"schema": 1, "lote_id": "fixture-integrada", "fonte": "muse",
            "data_referencia": "2026-12-08", "tipo": "snapshot_descritivo",
            "registros": [{"plataforma": "instagram", "registro_id": "l1", "metricas":
                           {"views": 100, "duracao_s": 72, "tempo_medio_s": 30, "skip_3s_pct": 40}},
                          {"plataforma": "instagram", "registro_id": "l2", "metricas":
                           {"views": 150, "duracao_s": 72, "tempo_medio_s": 36, "skip_3s_pct": None}}]}


def test_integracao_growth_de_ponta_a_ponta():
    l = historico()
    with sqlite3.connect(":memory:") as con:
        r = H.conferir_historico(l, con)
        assert r["inseridos_primeira_execucao"] == 2 and r["inseridos_reexecucao"] == 0
        assert r["D1"] == r["D7"] == 0
        assert r["resumo"]["metricas"]["skip_3s_pct"]["n"] == 1
    candidato = {"id": "M1", "ato": 1, "tipo_gancho": "conflito",
                 **{k: "texto sintético" for k in M.CAMPOS_TEXTO}, "claim_ids": ["CLM-FIXTURE"]}
    _, plano = M.preparar_escaleta({M.CHAVE: [candidato]}, {"afirmacoes_usaveis": [{"claim_id": "CLM-FIXTURE"}]}, True)
    assert plano["estado"] == "valido"
    bs = [{"ordem": i, "ato": 1, "funcao": "conflito", "narracao": f"Trecho sintético {i}.",
           "microarco": {"id": "M1", "papel": p}}
          for i, p in enumerate(("abertura", "progressao", "progressao", "recompensa"), 1)]
    bs += [{"ordem": i, "ato": 2, "funcao": "conflito", "narracao": f"Outra cena {i}."} for i in range(5, 9)]
    rot = {"episode_id": "EP-FIXTURE", "blocos": bs}
    M.atualizar(rot, plano)
    tl = {"cenas": [{"inicio": i*18, "duracao_s": 18} for i in range(8)]}
    gate = {k: k != "detalhe_inventado" for k in RC.PERGUNTAS}
    gate["nota"] = 4
    cat = S.catalogar(rot, tl, [{"blocos": [1, 4], "titulo": "A", "capa": ["A"], "revisao": gate},
                               {"blocos": [5, 8], "titulo": "B", "capa": ["B"], "revisao": gate}])
    assert len(cat["candidatos"]) == 2
    pacote, chave = S.pacote_cego(cat["candidatos"], "sal-teste-integracao")
    custodia = S.selar(pacote, chave, [], cat["excluidos"])
    assert S.conferir_pacote(pacote, custodia) == chave
    pareceres = [{"id": i["id"], "avaliador": nome, "rubrica": S.RUBRICA,
                  "notas": {k: 4 for k in S.PESOS},
                  "evidencias": {k: {"trecho": i["narracao"], "justificativa": "fixture"} for k in S.PESOS}}
                 for i in pacote["itens"] for nome in ("A", "B")]
    scores = S.pontuar(pacote, pareceres)
    sel = S.recomendar(chave, scores)
    ids = sel["selecionados"]["EP-FIXTURE"]
    assert len(ids) == 2 and not sel["autoriza_publicacao"]
    assert S.calibrar(l, chave, scores, [])["n_vinculados"] == 0
    p = G.planejar({"schema": 1, "kind": "fixture", "experiment_id": "TESTE-INTEGRADO",
                    "sealed_at": "2026-12-09T00:00:00-03:00", "seed": "fixa",
                    "hypothesis": "CTA", "primary_metric": "seguidores_por_mil_views",
                    "arms": {"A": {"cta": "canal"}, "B": {"cta": "seguir"}},
                    "units": [{"publication_id": f"pub{i}", "creative_id": chave[x]["id"],
                               "pair_id": "par1", "platform": "instagram",
                               "scheduled_at": f"2026-12-{11+i}T15:00:00-03:00"} for i, x in enumerate(ids)]})
    recibos, ss = [], []
    for i, u in enumerate(p["publications"]):
        prev = G.preparar_publicacao(p, u["publication_id"], "corte", "longo")
        assert prev["render_kwargs"]["cta_code"] == u["cta_code"] and not prev["autoriza_publicacao"]
        assert G.texto_video(u["cta_code"])[0] in cortes.legenda_ass([], [], 72, **prev["render_kwargs"])
        r = {"publication_id": u["publication_id"], "plan_sha256": p["plan_sha256"],
             "platform": "instagram", "native_id": f"native-{i}", "published_at": u["scheduled_at"],
             "cta_code": u["cta_code"], "asset_variant": u["asset_variant"], "asset_sha256": str(i+1)*64,
             "source_ref": "fixture"}
        recibos.append(r)
        for d in (1, 7):
            ss.append({"publication_id": r["publication_id"], "native_id": r["native_id"],
                       "platform": "instagram", "collected_at": (datetime.fromisoformat(r["published_at"])+timedelta(days=d)).isoformat(),
                       "scope": "publicacao", "source": "fixture", "source_ref": "fixture",
                       "coverage_complete": True, "metrics": {"views": 100,
                        "seguidores_atribuidos": 2 if u["arm"] == "B" else 1}})
    a = G.avaliar_social(p, recibos, ss)
    assert [x["dia_civil"] for x in a["comparacoes"]] == [1, 7]
    assert all(x["mediana_B_menos_A"] == 10 for x in a["comparacoes"])
    assert not a["autoriza_promocao"] and not G.avaliar_economia(p, [])["autoriza_promocao"]


def test_portoes_nao_promovem_fixture_nem_sha_antigo():
    sha = "a"*40
    e = {k: {"kind": "observed", "status": "pass", "candidate_sha": sha, "source_ref": "ref"}
         for ks in H.PORTOES.values() for k in ks}
    e["ci_candidato"]["kind"] = "fixture"
    e["revisao_independente"]["candidate_sha"] = "b"*40
    r = H.conferir(sha, e)
    assert r["fases"]["tecnico"]["estado"] == "bloqueado"
    assert all(not r[k] for k in ("autoriza_producao", "autoriza_publicacao", "autoriza_gasto", "autoriza_promocao"))
    for v in e.values():
        v.update(kind="observed", candidate_sha=sha)
    r = H.conferir(sha, e)
    assert all(x["estado"] == "atestado" for x in r["fases"].values())
    assert not r["autoriza_producao"]


@pytest.mark.parametrize("codigo", list(G.CTAS))
def test_cta_ass_renderizacao_real_sintetica(tmp_path, codigo):
    ass = cortes.legenda_ass([], [], 3.0, cta_code=codigo)
    line = next(l for l in ass.splitlines() if l.startswith("Dialogue:") and ",Convite," in l)
    assert r"{\fad(300,0)}" + r"\N".join(G.texto_video(codigo)) in line
    assert r"\\N" not in line and r"\\fad" not in line
    path = tmp_path / "cta.ass"
    path.write_text(ass, encoding="utf-8")
    png = tmp_path / "cta.png"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
                    "color=c=0x232923:s=1080x1920:r=25:d=2",
                    "-vf", f"subtitles={path}:fontsdir={cortes.FONTES}", "-ss", "1.5",
                    "-frames:v", "1", "-threads", "1", str(png)], check=True)
    with Image.open(png) as img:
        im = img.convert("RGB")
    assert im.size == (1080, 1920)
    box = ImageChops.difference(im, Image.new("RGB", im.size, im.getpixel((0, 0)))).getbbox()
    assert box is not None
    x0, y0, x1, y1 = box
    assert 40 <= x0 < x1 <= 1040 and 420 <= y0 < y1 <= 1500
    if codigo == "parceiro":
        assert "PUBLICIDADE" in line
