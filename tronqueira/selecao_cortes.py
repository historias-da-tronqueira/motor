"""GROWTH-01.3: comparação offline e seleção simulada de cortes.

Não chama modelos, não publica, não muda agenda/identidade de cortes.
A rubrica mede narrativa textual, não qualidade audiovisual nem veracidade.
"""
import hashlib
import itertools
import json
import math
import os
from statistics import mean

from . import growth, microarcos, revisao_corte

RUBRICA = "growth-narrativa-v1"
PESOS = {"gancho": 25, "autonomia": 20, "conflito": 20,
         "progressao": 15, "impacto": 10, "desfecho": 10}
LIMIAR_EXPERIMENTAL = 75
DUR_MIN, DUR_MAX = 61, 90


def ativo():
    return os.environ.get("TRONQUEIRA_SELECAO_CORTES", "").strip().lower() == "shadow"


def _digest(obj):
    return hashlib.sha256(json.dumps(obj, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def _num(x):
    return type(x) in (int, float) and math.isfinite(x)


def _inteiro(x):
    if type(x) is int:
        return x
    if isinstance(x, str) and x.isascii() and x.isdigit():
        return int(x)
    raise ValueError("bloco inválido")


def catalogar(rot, tl, cortes=(), *, incluir_planejados=True):
    """Reúne faixas exatas, deduplica origens e preserva exclusões. Nenhum parecer inferido."""
    ep = rot.get("episode_id")
    if not isinstance(ep, str) or not ep:
        raise ValueError("episódio ausente")
    bs, cs = rot.get("blocos"), tl.get("cenas")
    if not isinstance(bs, list) or not isinstance(cs, list) or not bs or len(bs) != len(cs):
        raise ValueError("timeline incompatível")
    if any(not isinstance(b, dict) for b in bs) or any(not isinstance(c, dict) for c in cs):
        raise ValueError("bloco/cena inválido")
    ordens = [b.get("ordem") for b in bs]
    if any(type(n) is not int or n < 1 for n in ordens) or ordens != sorted(set(ordens)):
        raise ValueError("ordens inválidas")
    tempos = [(c.get("inicio"), c.get("duracao_s")) for c in cs]
    if any(not _num(a) or not _num(d) or a < 0 or d <= 0 for a, d in tempos):
        raise ValueError("tempo inválido")
    if any(a[0] > b[0] for a, b in zip(tempos, tempos[1:])):
        raise ValueError("timeline fora de ordem")
    pool, excluidos = {}, []

    def incluir(faixa, origem, c=None):
        try:
            if not isinstance(faixa, (list, tuple)) or len(faixa) != 2:
                raise ValueError("faixa")
            a, z = map(_inteiro, faixa)
            i, j = ordens.index(a), ordens.index(z)
            if j < i:
                raise ValueError("faixa invertida")
        except (TypeError, ValueError):
            excluidos.append({"origem": origem, "motivo": "faixa_invalida"})
            return
        trecho = bs[i:j + 1]
        total = tempos[j][0] + tempos[j][1] - tempos[i][0]
        soma = sum(d for _, d in tempos[i:j + 1])
        if not (DUR_MIN <= total <= DUR_MAX and DUR_MIN <= soma <= DUR_MAX):
            excluidos.append({"origem": origem, "blocos": [a, z], "motivo": "duracao"})
            return
        if (trecho[0].get("funcao") == "ritual"
                or any(not isinstance(b.get("narracao"), str) or not b["narracao"].strip() for b in trecho)):
            excluidos.append({"origem": origem, "blocos": [a, z], "motivo": "ritual_ou_texto"})
            return
        texto = " ".join(b["narracao"].strip() for b in trecho)
        ident = _digest([ep, a, z, texto])
        r = pool.setdefault((a, z), {"id": ident, "episodio": ep, "blocos": [a, z],
                                    "narracao": texto, "duracao_s": round(total, 3),
                                    "origens": [], "variantes": []})
        if origem not in r["origens"]:
            r["origens"].append(origem)
        if c is not None:
            # Parecer pertence à embalagem exata, não à faixa em abstrato.
            parecer = c.get("revisao")
            if isinstance(parecer, dict) and "parecer" in parecer:
                parecer = parecer.get("parecer")
            gate = ("pendente" if not revisao_corte.valido(parecer) else
                    "reprovado" if revisao_corte.julgar(parecer) else "aprovado")
            titulo, capa = c.get("titulo"), c.get("capa")
            if not isinstance(titulo, str) or not titulo.strip():
                gate = "pendente"
            r["variantes"].append({"arquivo": c.get("arquivo"), "titulo": titulo, "capa": capa,
                                    "gate": gate, "nota_legada": parecer.get("nota") if revisao_corte.valido(parecer) else None,
                                    "hash_embalagem": _digest([ident, titulo, capa])})

    if incluir_planejados:
        obs = microarcos.observar_timeline(rot, tl, DUR_MIN, DUR_MAX)
        for m in (obs or {}).get("candidatos", []):
            incluir(m["blocos"], "planejado:" + m["id"])
    for c in cortes:
        if not isinstance(c, dict):
            excluidos.append({"origem": "legado", "motivo": "registro_invalido"})
            continue
        if c.get("ok") is False:
            excluidos.append({"origem": "legado", "motivo": "midia_reprovada"})
            continue
        incluir(c.get("blocos", [c.get("bloco_inicial"), c.get("bloco_final")]), "legado", c)
    return {"candidatos": sorted(pool.values(), key=lambda r: r["blocos"]), "excluidos": excluidos}


def pacote_cego(candidatos, sal):
    """Separa texto de origem, episódio, parecer, analytics e embalagem.
    O avaliador recebe exclusivamente pacote; a chave fica com o custodiante.
    """
    if not isinstance(sal, str) or len(sal) < 16:
        raise ValueError("sal privado deve ter ao menos 16 caracteres")
    itens, chave = [], {}
    for c in candidatos:
        bid = _digest([sal, c["id"]])
        if bid in chave:
            raise ValueError("candidato duplicado")
        itens.append({"id": bid, "narracao": c["narracao"], "duracao_s": c["duracao_s"]})
        chave[bid] = {k: v for k, v in c.items() if k != "narracao"}
    return {"rubrica": RUBRICA, "itens": sorted(itens, key=lambda x: x["id"])}, chave


def conferir_pacote(pacote, custodia):
    """Confere integridade local; hash não substitui custódia independente nem assinatura."""
    if custodia.get('digest_pacote') != _digest(pacote):
        raise ValueError('pacote diverge do selado')
    chave = custodia.get('chave')
    if not isinstance(chave, dict) or set(chave) != {i['id'] for i in pacote['itens']}:
        raise ValueError('chave e pacote não correspondem')
    for item in pacote['itens']:
        c = chave[item['id']]
        if (c.get('id') != _digest([c['episodio'], *c['blocos'], item['narracao']])
                or c.get('duracao_s') != item['duracao_s']):
            raise ValueError('chave diverge da faixa/narração selada')
    return chave


def selar(pacote, chave, fontes, excluidos):
    return {'digest_pacote': _digest(pacote), 'chave': chave, 'fontes': fontes, 'excluidos': excluidos}


def pontuar(pacote, pareceres):
    """Dois avaliadores declaradamente distintos; desacordo exige arbitragem externa.
    Toda nota traz evidência textual literal e justificativa. Sem imputação.
    """
    if pacote.get("rubrica") != RUBRICA:
        raise ValueError("rubrica incompatível")
    itens = {r["id"]: r for r in pacote["itens"]}
    if len(itens) != len(pacote["itens"]):
        raise ValueError("item duplicado")
    por_id, vistos = {}, set()
    for p in pareceres:
        bid, avaliador = p.get("id"), p.get("avaliador")
        if bid not in itens or p.get("rubrica") != RUBRICA or not isinstance(avaliador, str) or not avaliador.strip():
            raise ValueError("parecer sem identidade/rubrica")
        avaliador = avaliador.strip().casefold()
        if (bid, avaliador) in vistos:
            raise ValueError("parecer duplicado")
        vistos.add((bid, avaliador))
        notas, evidencias = p.get("notas"), p.get("evidencias")
        if not isinstance(notas, dict) or not isinstance(evidencias, dict) or set(notas) != set(PESOS) or set(evidencias) != set(PESOS):
            raise ValueError("critérios incompletos")
        for k in PESOS:
            e = evidencias[k]
            if (type(notas[k]) is not int or not 1 <= notas[k] <= 5 or not isinstance(e, dict)
                    or not isinstance(e.get("trecho"), str) or not e["trecho"].strip()
                    or e["trecho"] not in itens[bid]["narracao"]
                    or not isinstance(e.get("justificativa"), str) or not e["justificativa"].strip()):
                raise ValueError("nota/evidência inválida: " + k)
        por_id.setdefault(bid, []).append(notas)
    resultados = {}
    for bid in itens:
        ns = por_id.get(bid, [])
        estado = "pendente"
        notas = None
        if len(ns) == 2:
            if any(abs(ns[0][k] - ns[1][k]) > 1 for k in PESOS):
                estado = "divergente"
            else:
                estado = "comparavel"
                notas = {k: mean([n[k] for n in ns]) for k in PESOS}
        elif len(ns) > 2:
            raise ValueError("dois pareceres por candidato nesta rubrica")
        resultados[bid] = {"estado": estado, "n_avaliadores": len(ns), "notas": notas,
                           "score": round(sum(PESOS[k] * (notas[k] - 1) / 4 for k in PESOS), 2)
                           if notas is not None else None}
    return resultados


def recomendar(chave, resultados):
    """Simula por episódio até 3 faixas sem sobreposição. Gate existente é obrigatório.
    Candidatos pendentes só entram na fila de avaliação, jamais na seleção simulada.
    """
    if set(chave) != set(resultados):
        raise ValueError("chave e pareceres não correspondem")
    por_ep, fila = {}, []
    for bid, c in chave.items():
        r = resultados[bid]
        if r["estado"] != "comparavel":
            continue
        gates = [v['gate'] for v in c['variantes']]
        if 'aprovado' not in gates:
            fila.append({"id": bid, "score": r["score"],
                         "estado_gate": 'reprovado' if 'reprovado' in gates else 'pendente'})
            continue
        if r["score"] >= LIMIAR_EXPERIMENTAL and r["notas"]["gancho"] >= 3 and r["notas"]["autonomia"] >= 3:
            por_ep.setdefault(c["episodio"], []).append((bid, c["blocos"], r["score"]))
    selecionados = {}
    for ep, cs in por_ep.items():
        opcoes = [()]
        for n in range(1, min(3, len(cs)) + 1):
            for grupo in itertools.combinations(cs, n):
                ordenado = sorted(grupo, key=lambda x: x[1])
                if all(a[1][1] < b[1][0] for a, b in zip(ordenado, ordenado[1:])):
                    opcoes.append(tuple(ordenado))
        melhor = min(opcoes, key=lambda g: (-sum(x[2] for x in g), tuple(x[0] for x in g)))
        selecionados[ep] = [x[0] for x in melhor]
    return {"modo": "simulacao", "limiar_provisorio": LIMIAR_EXPERIMENTAL,
            "selecionados": selecionados,
            "embalagens_com_parecer_aprovado": {bid: [v.get('hash_embalagem') for v in chave[bid]['variantes']
                                                    if v['gate'] == 'aprovado']
                                                for ids in selecionados.values() for bid in ids},
            "fila_de_revisao": sorted(fila, key=lambda x: (-x["score"], x["id"])),
            "autoriza_publicacao": False}


def _ranks(vs):
    indices = sorted(range(len(vs)), key=lambda i: vs[i])
    ranks = [0.0] * len(vs)
    i = 0
    while i < len(indices):
        j = i + 1
        while j < len(indices) and vs[indices[j]] == vs[indices[i]]:
            j += 1
        for k in indices[i:j]:
            ranks[k] = (i + 1 + j) / 2
        i = j
    return ranks


def spearman(pares):
    if len(pares) < 3:
        return None
    x, y = [_ranks(list(v)) for v in zip(*pares)]
    a, b = mean(x), mean(y)
    den = math.sqrt(sum((v-a)**2 for v in x) * sum((v-b)**2 for v in y))
    return round(sum((u-a)*(v-b) for u, v in zip(x, y)) / den, 4) if den else None


def calibrar(lote, chave, resultados, vinculos):
    """Retrospectiva descritiva: união explícita e auditável; nunca ajusta pesos.
    Vínculos são atestados pelo custodiante (não verificados pela função).
    """
    growth.validar(lote)
    if lote.get("tipo") != "snapshot_descritivo" or lote.get("fonte") != "muse":
        raise ValueError("este benchmark só aceita lote descritivo Muse")
    if set(chave) != set(resultados):
        raise ValueError("chave e resultados incompatíveis")
    dados = {r["registro_id"]: r["metricas"] for r in lote["registros"]}
    if len(dados) != len(lote["registros"]):
        raise ValueError("registros duplicados")
    vistos, bids, linhas = set(), set(), []
    for v in vinculos:
        rid, bid = v.get("registro_id"), v.get("id")
        if (rid not in dados or bid not in chave or rid in vistos or bid in bids
                or not isinstance(v.get("evidencia"), str) or not v["evidencia"].strip()):
            raise ValueError("vínculo ausente, ambíguo ou duplicado")
        vistos.add(rid)
        bids.add(bid)
        r = resultados[bid]
        if r["estado"] != "comparavel":
            continue
        m = dados[rid]
        dur, tempo, skip, views = (m.get(k) for k in ("duracao_s", "tempo_medio_s", "skip_3s_pct", "views"))
        linhas.append({"episodio": chave[bid]["episodio"], "score": r["score"], **r["notas"],
                       "skip": skip if _num(skip) and 0 <= skip <= 100 else None,
                       "proporcao_assistida": tempo / dur if _num(tempo) and tempo >= 0 and _num(dur) and dur > 0 else None,
                       "views": views if _num(views) and views >= 0 else None})
    resultados_metricas = {}
    for metrica in ("skip", "proporcao_assistida", "views"):
        validas = [r for r in linhas if r[metrica] is not None]
        resultados_metricas[metrica] = {}
        for k in ("score", *PESOS):
            pares = [(r[k], r[metrica]) for r in validas]
            sens = [spearman([(r[k], r[metrica]) for r in validas if r["episodio"] != ep])
                    for ep in sorted({r["episodio"] for r in validas})]
            sens = [s for s in sens if s is not None]
            resultados_metricas[metrica][k] = {"n": len(pares), "rho": spearman(pares),
                                                 "sem_um_episodio": [min(sens), max(sens)] if sens else None}
    return {"modo": "exploratorio_sem_janela_equivalente", "n_lote": len(dados),
            "n_vinculados": len(vistos), "n_comparaveis": len(linhas),
            "n_episodios": len({r["episodio"] for r in linhas}), "correlacoes": resultados_metricas,
            "pesos_alterados": False, "autoriza_promocao": False}
