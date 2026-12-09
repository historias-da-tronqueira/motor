"""GROWTH-01.2: contrato e observação de microarcos, sem chamadas a modelos.

Planejamento na escaleta; marcações nos blocos; remapeamento após reescritas.
Modo sombra: nunca aprova fontes, muda seleção de cortes, gera mídia ou bloqueia
o episódio. A revisão cega existente continua sendo a autoridade narrativa.
"""
import math
import os

CHAVE = "microarcos_v1"
MAX_CANDIDATOS = 3
TIPOS_GANCHO = ("conflito", "misterio", "surpresa", "pergunta", "exposicao", "outro")
CAMPOS_TEXTO = ("gancho", "contexto", "conflito", "consequencia", "virada", "desfecho")
PAPEIS = ("abertura", "progressao", "recompensa")
FORMATO = {"id": "M1", "ato": 1, "tipo_gancho": "conflito | misterio | surpresa | pergunta | exposicao | outro",
           **{k: "uma frase curta, fiel ao dossiê" for k in CAMPOS_TEXTO},
           "claim_ids": ["CLM-..."]}
FORMATO_MARCA = {"id": "M1", "papel": "abertura | progressao | recompensa"}
REGRAS = (
    "Planeje de zero a três microarcos candidatos, cada um em um único ato, sem sobreposição. "
    "O longo continua sendo a obra principal. Para cada candidato, planeje uma abertura que faça sentido "
    "para quem chegou agora, contexto suficiente, conflito ou pergunta concreta, consequência, "
    "progressão, virada e recompensa própria. Preserve a diversidade de ganchos e gêneros. "
    "Estime 61–90 segundos com a narração já prevista, sem criar mídia, repetir enredo, "
    "inventar fatos, diálogos históricos ou versões religiosas, ou copiar narrativa autoral protegida. "
    "Use apenas claim_ids utilizáveis do dossiê; mantenha atribuições e cautelas. "
    "Não force candidatos: devolva lista vazia se não houver bons trechos. "
    "Não altere a abertura e o fechamento fixos nem os portões existentes."
)


def ativo():
    """Opt-in explícito; padrão desativado. Não mudar modo durante uma retomada."""
    return os.environ.get("TRONQUEIRA_MICROARCOS", "").strip().lower() == "shadow"


def validar_plano(bruto, dossie, atos=3):
    """Verifica o contrato, não a verdade semântica. Rejeição integral de plano inválido."""
    def resposta(estado, erros=(), candidatos=()):
        return {"estado": estado, "erros": list(erros), "candidatos": list(candidatos)}

    if bruto is None:
        return resposta("ausente")
    if not isinstance(bruto, list) or len(bruto) > MAX_CANDIDATOS:
        return resposta("invalido", ["quantidade_ou_formato"])
    if not bruto:
        return resposta("sem_candidatos")
    usaveis = {c["claim_id"] for c in dossie.get("afirmacoes_usaveis", [])
               if isinstance(c, dict) and isinstance(c.get("claim_id"), str)}
    permitidos = ("M1", "M2", "M3")
    candidatos, erros, vistos = [], [], set()
    for i, c in enumerate(bruto, 1):
        prefixo = f"candidato_{i}:"
        if not isinstance(c, dict):
            erros.append(prefixo + "formato")
            continue
        cid = c.get("id")
        if not isinstance(cid, str) or cid not in permitidos or cid in vistos:
            erros.append(prefixo + "id")
        else:
            vistos.add(cid)
        if type(c.get("ato")) is not int or not 1 <= c["ato"] <= atos:
            erros.append(prefixo + "ato")
        if c.get("tipo_gancho") not in TIPOS_GANCHO:
            erros.append(prefixo + "tipo_gancho")
        for k in CAMPOS_TEXTO:
            if not isinstance(c.get(k), str) or not c[k].strip() or len(c[k].strip()) > 300:
                erros.append(prefixo + k)
        ids = c.get("claim_ids")
        if (not isinstance(ids, list)
                or any(not isinstance(x, str) or x not in usaveis for x in ids)
                or len(set(ids)) != len(ids)):
            erros.append(prefixo + "claim_ids")
        if not any(e.startswith(prefixo) for e in erros):
            candidatos.append({"id": cid, "ato": c["ato"], "tipo_gancho": c["tipo_gancho"],
                               **{k: c[k].strip() for k in CAMPOS_TEXTO}, "claim_ids": list(ids)})
    if erros:
        return resposta("invalido", erros)
    return resposta("valido", candidatos=candidatos)


def preparar_escaleta(escaleta, dossie, solicitado):
    """Mantém só plano validado no contexto dos atos; nunca encaminha proposta inválida."""
    if not solicitado:
        # Uma chave inesperada do modelo não pode ativar o recurso.
        return {k: v for k, v in escaleta.items() if k != CHAVE}, None
    plano = validar_plano(escaleta.get(CHAVE), dossie)
    return {**escaleta, CHAVE: plano["candidatos"]}, plano


def candidatos_ato(escaleta, ato):
    candidatos = escaleta.get(CHAVE)
    if not isinstance(candidatos, list):
        return []
    return [c for c in candidatos if isinstance(c, dict) and c.get("ato") == ato]


def lembrete_ato():
    return ("Execute os microarcos planejados neste ato sem prejudicar a narrativa longa. "
            "Marque apenas blocos contíguos do mesmo candidato em microarco: {id, papel}; use null nos demais. "
            "A sequência começa com abertura autônoma, progride e termina com recompensa narrativa. "
            "Nenhum bloco de ritual pertence ao microarco. Não invente fatos ou falas para cumprir o plano. "
            "Se um candidato não funcionar, deixe-o sem marcação; não repita cenas nem comprometa a história.")


def mapear(plano, blocos, ppm):
    """Mapeia IDs após renumeração. Não confunde papel declarado com qualidade comprovada."""
    avisos, mapeamentos = [], []
    ids = {c["id"] for c in plano["candidatos"]}
    marcas = {}
    for i, b in enumerate(blocos):
        m = b.get("microarco")
        if m is None:
            continue
        if (not isinstance(m, dict) or not isinstance(m.get("id"), str)
                or m["id"] not in ids or m.get("papel") not in PAPEIS):
            avisos.append({"bloco": b.get("ordem"), "codigo": "marca_invalida"})
            continue
        marcas.setdefault(m["id"], []).append((i, m["papel"]))
    for c in plano["candidatos"]:
        selecao = marcas.get(c["id"], [])
        r = {"id": c["id"], "estado": "nao_realizado", "motivos": [], "blocos": None,
             "duracao_estimada_s": None, "avisos": []}
        if selecao:
            idx = [i for i, _ in selecao]
            papeis = [p for _, p in selecao]
            trecho = [blocos[i] for i in idx]
            if idx != list(range(idx[0], idx[-1] + 1)):
                r["motivos"].append("nao_contiguo")
            if any(b.get("ato") != c["ato"] for b in trecho):
                r["motivos"].append("ato_incorreto")
            if any(b.get("funcao") == "ritual" for b in trecho):
                r["motivos"].append("ritual")
            if any(not isinstance(b.get("narracao"), str) or not b["narracao"].strip() for b in trecho):
                r["motivos"].append("narracao_ausente")
            if (len(papeis) < 3 or papeis[0] != "abertura" or papeis[-1] != "recompensa"
                    or "progressao" not in papeis[1:-1]
                    or any(p != "progressao" for p in papeis[1:-1])):
                r["motivos"].append("sequencia_de_papeis")
            ordens = [b.get("ordem") for b in trecho]
            if (any(type(x) is not int or x < 1 for x in ordens)
                    or ordens != list(range(ordens[0], ordens[0] + len(ordens)))):
                r["motivos"].append("ordem_invalida")
            if not r["motivos"]:
                r["estado"] = "mapeado"
                r["blocos"] = [ordens[0], ordens[-1]]
                palavras = sum(len(b["narracao"].split()) for b in trecho)
                duracao = round(60 * palavras / ppm, 1)
                r["duracao_estimada_s"] = duracao
                if not 61 <= duracao <= 90:
                    r["avisos"].append("estimativa_fora_de_61_90s")
            else:
                r["estado"] = "inconsistente"
        mapeamentos.append(r)
    return {"schema": 1, "modo": "sombra", "ppm": ppm, "plano": plano,
            "mapeamentos": mapeamentos, "avisos": avisos}


def atualizar(rot, plano=None, ppm=140):
    """Recalcula na versão corrente; legado permanece intacto, sem inferência retrospectiva."""
    if plano is None:
        anterior = rot.get(CHAVE)
        if anterior is None:
            return rot
        plano, ppm = anterior["plano"], anterior["ppm"]
    rot[CHAVE] = mapear(plano, rot["blocos"], ppm)
    return rot


def observar_timeline(rot, tl, dur_min, dur_max):
    """Duração real só quando timeline e blocos são conciliáveis; nunca substitui checar()."""
    anterior = rot.get(CHAVE)
    if anterior is None:
        return None
    atual = mapear(anterior["plano"], rot["blocos"], anterior["ppm"])
    cenas = tl.get("cenas") or []
    blocos = rot["blocos"]
    if len(cenas) != len(blocos):
        return {"estado": "timeline_incompativel", "candidatos": []}
    ordens = [b.get("ordem") for b in blocos]
    if any(type(x) is not int for x in ordens) or len(set(ordens)) != len(ordens):
        return {"estado": "timeline_incompativel", "candidatos": []}
    tempos = []
    for c in cenas:
        if not isinstance(c, dict):
            return {"estado": "timeline_incompativel", "candidatos": []}
        a, d = c.get("inicio"), c.get("duracao_s")
        if any(type(v) not in (int, float) or not math.isfinite(v) for v in (a, d)) or a < 0 or d <= 0:
            return {"estado": "timeline_incompativel", "candidatos": []}
        if tempos and a < tempos[-1][0]:
            return {"estado": "timeline_incompativel", "candidatos": []}
        tempos.append((a, d))
    candidatos = []
    for m in atual["mapeamentos"]:
        if m["estado"] != "mapeado":
            continue
        i, j = [ordens.index(b) for b in m["blocos"]]
        total = tempos[j][0] + tempos[j][1] - tempos[i][0]
        soma = sum(t[1] for t in tempos[i:j + 1])
        # Usa tanto a regra do seletor (soma) como a do renderizador (extremos).
        candidatos.append({"id": m["id"], "blocos": m["blocos"], "duracao_real_s": round(total, 3),
                           "na_janela": dur_min <= total <= dur_max and dur_min <= soma <= dur_max})
    return {"estado": "observado", "candidatos": candidatos}


def identificar(observacao, corte):
    """Vínculo exato de faixa: sem aproximação ou reatribuição de ID do corte."""
    if not observacao:
        return None
    try:
        faixa = [int(corte["bloco_inicial"]), int(corte["bloco_final"])]
    except (KeyError, ValueError, TypeError):
        return None
    matches = [c["id"] for c in observacao["candidatos"] if c["na_janela"] and c["blocos"] == faixa]
    return matches[0] if len(matches) == 1 else None
