"""GROWTH-01.1: evidencias sociais offline, sem chamadas a modelos.

Dados descritivos ficam em quarentena; nao alimentam selecao nem janelas D+n.
"""
import json
import math
import re
from datetime import date, datetime
from statistics import median
from zoneinfo import ZoneInfo

FUSO = ZoneInfo("America/Sao_Paulo")
CONTAGENS = ("views", "viewers", "alcance", "curtidas", "comentarios",
             "salvamentos", "compartilhamentos", "seguidores_atribuidos")
PERCENTUAIS = ("skip_3s_pct", "nao_seguidores_pct", "origem_reels_pct")
TEMPOS = ("duracao_s", "tempo_medio_s")
CAMPOS = CONTAGENS + PERCENTUAIS + TEMPOS


def _data(s):
    if not isinstance(s, str) or date.fromisoformat(s).isoformat() != s:
        raise ValueError("data deve ser AAAA-MM-DD")
    return date.fromisoformat(s)


def _instante(s):
    if not isinstance(s, str):
        raise ValueError("instante ausente")
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if dt.utcoffset() is None:
        raise ValueError("instante sem fuso")
    return dt


def validar(lote):
    """Valida sem inferir zeros, alcance, identificadores ou instante da fotografia."""
    if not isinstance(lote, dict) or type(lote.get("schema")) is not int or lote["schema"] != 1:
        raise ValueError("schema desconhecido")
    if lote.get("fonte") not in ("muse", "metricool", "meta"):
        raise ValueError("fonte desconhecida")
    if not isinstance(lote.get("lote_id"), str) or not lote["lote_id"].strip():
        raise ValueError("lote sem identidade")
    _data(lote.get("data_referencia"))
    tipo = lote.get("tipo")
    if tipo not in ("snapshot_descritivo", "snapshot_datado"):
        raise ValueError("tipo de fotografia invalido")
    coleta = _instante(lote["coletado_em"]) if lote.get("coletado_em") is not None else None
    if tipo == "snapshot_datado" and coleta is None:
        raise ValueError("fotografia datada requer coleta com fuso")
    registros = lote.get("registros")
    if not isinstance(registros, list) or not registros:
        raise ValueError("lote sem registros")
    vistos, posts = set(), set()
    for r in registros:
        if not isinstance(r, dict) or r.get("plataforma") != "instagram":
            raise ValueError("plataforma nao suportada neste incremento")
        rid = r.get("registro_id")
        if not isinstance(rid, str) or not rid.strip() or rid in vistos:
            raise ValueError("identidade local ausente ou duplicada")
        vistos.add(rid)
        pid = r.get("shortcode")
        link = r.get("permalink")
        if pid is not None:
            if not isinstance(pid, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", pid):
                raise ValueError("shortcode invalido")
            if link != "https://www.instagram.com/reel/" + pid + "/" or pid in posts:
                raise ValueError("permalink inconsistente ou post duplicado")
            posts.add(pid)
        elif link is not None:
            raise ValueError("permalink sem shortcode")
        pub = _instante(r["publicado_em"]) if r.get("publicado_em") is not None else None
        if tipo == "snapshot_datado" and (pid is None or pub is None or pub > coleta):
            raise ValueError("snapshot datado requer identidade e publicacao confirmadas")
        dados = r.get("metricas")
        if not isinstance(dados, dict) or set(dados) - set(CAMPOS):
            raise ValueError("metrica desconhecida")
        for k, v in dados.items():
            if v is None:
                continue
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
                raise ValueError("metrica invalida: " + k)
            if k in CONTAGENS and v != int(v):
                raise ValueError("contagem fracionaria: " + k)
            if k in PERCENTUAIS and v > 100:
                raise ValueError("percentual invalido: " + k)
            if k == "duracao_s" and v == 0:
                raise ValueError("duracao zero")
    return lote


def importar(con, lote):
    """Grava evidencia original em tabela isolada. Reexecucao exata e idempotente."""
    validar(lote)
    dados = json.dumps(lote, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    with con:
        con.execute("CREATE TABLE IF NOT EXISTS growth_evidencias (lote_id TEXT PRIMARY KEY, dados TEXT NOT NULL)")
        con.execute("INSERT OR IGNORE INTO growth_evidencias VALUES (?,?)", (lote["lote_id"], dados))
        mudou = con.execute("SELECT changes()").fetchone()[0]
        anterior = con.execute("SELECT dados FROM growth_evidencias WHERE lote_id=?", (lote["lote_id"],)).fetchone()
        if anterior[0] != dados:
            raise ValueError("lote existente com conteudo diferente; use nova versao")
    return len(lote["registros"]) if mudou else 0


def resumo(lote):
    """Estatistica descritiva com cobertura; ausente permanece ausente."""
    validar(lote)
    registros = lote["registros"]
    out = {"lote_id": lote["lote_id"], "n": len(registros), "tipo": lote["tipo"],
           "n_identificados": sum(r.get("shortcode") is not None for r in registros), "metricas": {}}
    for k in CAMPOS:
        vals = [r["metricas"][k] for r in registros if r["metricas"].get(k) is not None]
        out["metricas"][k] = {"n": len(vals), "mediana": median(vals) if vals else None,
                             **({"soma_observada": sum(vals) if vals else None} if k in CONTAGENS else {})}
    proporcoes = [100 * r["metricas"]["tempo_medio_s"] / r["metricas"]["duracao_s"]
                  for r in registros if r["metricas"].get("tempo_medio_s") is not None
                  and r["metricas"].get("duracao_s") is not None]
    out["proporcao_assistida_pct"] = {"n": len(proporcoes), "mediana": median(proporcoes) if proporcoes else None}
    return out


def janela(lote, dias):
    """D+n por dia civil de Brasilia, nao horas decorridas; sem aproximacao."""
    validar(lote)
    if isinstance(dias, bool) or not isinstance(dias, int) or dias < 0:
        raise ValueError("janela invalida")
    if lote["tipo"] != "snapshot_datado":
        return []
    dia = _instante(lote["coletado_em"]).astimezone(FUSO).date()
    return [{**r, "idade_dias": dias, "fonte": lote["fonte"], "lote_id": lote["lote_id"]}
            for r in lote["registros"]
            if (dia - _instante(r["publicado_em"]).astimezone(FUSO).date()).days == dias]
