"""GROWTH-01.4: experimentos de CTA, atribuição e economia em modo offline.

Nenhuma API, pagamento, publicação, coleta de dados pessoais ou alteração de agenda.
Aprovações/recibos são atestações do custodiante, não autenticação do fornecedor.
"""
import hashlib
import json
import math
import re
from datetime import datetime
from statistics import median
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

FUSO = ZoneInfo("America/Sao_Paulo")
CTAS = {
    "canal": ("A HISTÓRIA COMPLETA", "ESTÁ NO CANAL", "Conheça a história completa no canal."),
    "seguir": ("SIGA PARA MAIS", "HISTÓRIAS", "Siga para conhecer outras histórias."),
    "comentar": ("VOCÊ JÁ CONHECIA", "ESTA HISTÓRIA?", "Você já conhecia esta história? Conte nos comentários."),
    "livro": ("CONHEÇA O LIVRO", "LINK NO PERFIL", "Conheça o Livro vol. 1 pelo link no perfil."),
    "parceiro": ("OFERTA DE PARCEIRO", "LINK NO PERFIL", "Publicidade: conheça a oferta do parceiro pelo link no perfil. Podemos receber comissão."),
}
COMERCIAIS = ("livro", "parceiro")
PLATAFORMAS = ("instagram", "facebook", "youtube", "tiktok")
METRICAS = ("views", "seguidores_por_mil_views", "comentarios_por_mil_views",
            "skip_3s_pct", "proporcao_assistida_pct")
CUSTOS = ("aquisicao", "operacao", "tributos_nao_descontados", "trabalho")


def _id(x):
    if not isinstance(x, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,120}", x):
        raise ValueError("identidade inválida")
    return x


def _texto(x):
    if not isinstance(x, str) or not x.strip():
        raise ValueError("evidência textual obrigatória")
    return x


def _hash(x):
    return hashlib.sha256(json.dumps(x, ensure_ascii=False, sort_keys=True,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _sha(x):
    if not isinstance(x, str) or not re.fullmatch(r"[0-9a-f]{64}", x):
        raise ValueError("SHA-256 inválido")
    return x


def _dt(x):
    if not isinstance(x, str):
        raise ValueError("instante obrigatório")
    d = datetime.fromisoformat(x.replace("Z", "+00:00"))
    if d.utcoffset() is None:
        raise ValueError("instante sem fuso")
    return d


def _num(x, signed=False):
    if x is None:
        return None
    if type(x) not in (int, float) or not math.isfinite(x) or (not signed and x < 0):
        raise ValueError("número inválido")
    return x


def _int(x, signed=False):
    if x is not None and (type(x) is not int or (not signed and x < 0)):
        raise ValueError("contagem/centavos devem ser inteiros")
    return x


def texto_video(codigo="canal"):
    if codigo not in CTAS:
        raise ValueError("CTA desconhecido")
    return CTAS[codigo][:2]


def texto_legenda(codigo, plataforma):
    if codigo not in CTAS or plataforma not in PLATAFORMAS:
        raise ValueError("CTA/plataforma desconhecido")
    if codigo in COMERCIAIS and plataforma != "instagram":
        raise ValueError("piloto comercial só no Instagram, rota de perfil homologada")
    return CTAS[codigo][2]


def _url(url):
    if not isinstance(url, str) or any(c.isspace() or ord(c) < 32 for c in url):
        raise ValueError("URL inválida")
    u = urlsplit(url)
    if u.scheme != "https" or not u.hostname or u.username or u.password or u.port not in (None, 443):
        raise ValueError("destino HTTPS sem credenciais obrigatório")
    return u


def validar_destino(d, codigo, plataforma, quando):
    """Bio compartilhada mede destino, não identifica Reel. Sem reescrever link de afiliado."""
    if not isinstance(d, dict) or codigo not in COMERCIAIS or plataforma != "instagram":
        raise ValueError("destino fora do piloto")
    _id(d.get("id"))
    if d.get("tipo") != codigo or d.get("placement") != "bio_shared" or d.get("escopo") != "destino":
        raise ValueError("rota/escopo incompatível")
    if d.get("aprovado") is not True or d.get("rota_verificada") is not True:
        raise ValueError("oferta/rota não homologada")
    _texto(d.get("evidencia"))
    _texto(d.get("regra_atribuicao"))
    if _dt(d.get("verificado_em")) > quando or _dt(d.get("valido_ate")) <= quando:
        raise ValueError("homologação fora da validade")
    u = _url(d.get("url"))
    modo = d.get("tracking")
    if modo not in ("native", "owned_utm"):
        raise ValueError("piloto comercial requer rastreamento autorizado")
    if codigo == "parceiro" and modo != "native":
        raise ValueError("parceiro usa exclusivamente link nativo autorizado")
    if modo == "owned_utm":
        if d.get("utm_autorizado") is not True or d.get("host_proprio") != u.hostname:
            raise ValueError("UTM requer destino próprio e autorização explícita")
        if any(k.lower().startswith("utm_") for k, _ in parse_qsl(u.query, keep_blank_values=True)):
            raise ValueError("não sobrescrever UTM existente")
    return d


def link_destino(d, plataforma, experimento):
    """Gera proposta de URL, nunca acessa ou muda o link da bio."""
    u = _url(d["url"])
    if d["tracking"] != "owned_utm":
        return d["url"]
    params = parse_qsl(u.query, keep_blank_values=True)
    params += [("utm_source", plataforma), ("utm_medium", "organic_social"),
               ("utm_campaign", experimento), ("utm_content", d["id"])]
    return urlunsplit(u._replace(query=urlencode(params)))


def planejar(p):
    """Pares bloqueados por plataforma; braço determinístico, semente pré-registrada.
    Não randomiza espectadores. Cada corte tem uma identidade lógica, não bytes renderizados.
    """
    if type(p.get("schema")) is not int or p["schema"] != 1 or p.get("kind") not in ("fixture", "observed"):
        raise ValueError("schema/kind inválido")
    exp, selo = _id(p.get("experiment_id")), _dt(p.get("sealed_at"))
    seed = _texto(p.get("seed"))
    primary = p.get("primary_metric")
    if primary not in METRICAS:
        raise ValueError("métrica primária inválida")
    _texto(p.get("hypothesis"))
    arms = p.get("arms")
    if not isinstance(arms, dict) or set(arms) != {"A", "B"}:
        raise ValueError("dois braços A/B obrigatórios")
    if any(not isinstance(a, dict) or a.get("cta") not in CTAS for a in arms.values()):
        raise ValueError("CTA inválido")
    if arms["A"]["cta"] == arms["B"]["cta"]:
        raise ValueError("teste CTA requer braços distintos")
    pares, ids, criativos = {}, set(), set()
    if not isinstance(p.get("units"), list) or any(not isinstance(u, dict) for u in p["units"]):
        raise ValueError("lista de unidades obrigatória")
    for u in p["units"]:
        pid, par, criativo = map(_id, (u.get("publication_id"), u.get("pair_id"), u.get("creative_id")))
        plat, quando = u.get("platform"), _dt(u.get("scheduled_at"))
        if plat not in PLATAFORMAS or quando <= selo or pid in ids or (plat, criativo) in criativos:
            raise ValueError("unidade duplicada, inválida ou anterior ao selo")
        ids.add(pid)
        criativos.add((plat, criativo))
        pares.setdefault(par, []).append(u)
    if not pares:
        raise ValueError("nenhum par")
    saida, destinos = [], {}
    for par, us in sorted(pares.items()):
        if len(us) != 2 or len({u["platform"] for u in us}) != 1:
            raise ValueError("cada par exige duas unidades da mesma plataforma")
        us = sorted(us, key=lambda u: u["publication_id"])
        ordem = ("A", "B") if int(_hash([seed, par]), 16) % 2 == 0 else ("B", "A")
        for u, arm in zip(us, ordem):
            a, plat = arms[arm], u["platform"]
            codigo, d = a["cta"], a.get("destination")
            legenda = texto_legenda(codigo, plat)
            url = None
            if codigo in COMERCIAIS:
                validar_destino(d, codigo, plat, _dt(u["scheduled_at"]))
                if _dt(d["verificado_em"]) > selo:
                    raise ValueError("rota não verificada antes do selo")
                url = link_destino(d, plat, exp)
                if d["id"] in destinos and destinos[d["id"]] != d:
                    raise ValueError("destino divergente")
                destinos[d["id"]] = d
            elif d is not None:
                raise ValueError("braço não comercial não recebe oferta")
            saida.append({**{k: u[k] for k in ("publication_id", "pair_id", "creative_id", "platform", "scheduled_at")},
                          "arm": arm, "cta_code": codigo, "objetivo": codigo,
                          "asset_variant": _hash([u["creative_id"], codigo]),
                          "overlay": list(texto_video(codigo)), "caption_cta": legenda,
                          "destination_id": d["id"] if d is not None else None,
                          "proposed_url": url})
    out = {"schema": 1, "kind": p["kind"], "experiment_id": exp, "sealed_at": p["sealed_at"],
           "primary_metric": primary, "hypothesis": p["hypothesis"], "input": p,
           "publications": sorted(saida, key=lambda x: x["publication_id"]), "destinations": destinos,
           "autoriza_publicacao": False}
    return {**out, "plan_sha256": _hash(out)}


def conferir_plano(p):
    if p != planejar(p["input"]):
        raise ValueError("plano divergente do contrato selado")
    return {u["publication_id"]: u for u in p["publications"]}


def preparar_publicacao(p, publication_id, titulo_corte, titulo_longo, video_pai=None):
    """Prévia coordenada para render e legenda; não envia, agenda ou autentica o destino."""
    units = conferir_plano(p)
    u = units.get(publication_id)
    if u is None:
        raise ValueError("publicação fora do plano")
    _texto(titulo_corte)
    _texto(titulo_longo)
    codigo, plat = u["cta_code"], u["platform"]
    # Importação tardia evita dependência circular com os adaptadores de render.
    if plat == "youtube":
        from .shorts import descricao_short
        legenda = descricao_short(titulo_longo, video_pai, cta_code=codigo)
    else:
        from .meta import legenda_corte
        legenda = legenda_corte(titulo_corte, titulo_longo, cta_code=codigo, plataforma=plat)
    return {"publication_id": publication_id, "plan_sha256": p["plan_sha256"],
            "platform": plat, "asset_variant": u["asset_variant"],
            "render_kwargs": {"cta_code": codigo}, "overlay": u["overlay"],
            "caption": legenda, "proposed_url": u["proposed_url"],
            "destination_id": u["destination_id"], "autoriza_publicacao": False}


def _taxa(m, nome):
    if nome == "views":
        return m.get("views")
    if nome == "skip_3s_pct":
        return m.get("skip_3s_pct")
    if nome == "proporcao_assistida_pct":
        t, d = m.get("tempo_medio_s"), m.get("duracao_s")
        return 100 * t / d if t is not None and d not in (None, 0) else None
    k = "seguidores_atribuidos" if nome == "seguidores_por_mil_views" else "comentarios"
    v, n = m.get("views"), m.get(k)
    return 1000 * n / v if n is not None and v not in (None, 0) else None


def avaliar_social(p, recibos, snapshots):
    """Vincula recibo nativo e mídia exata ao plano; D+n civil BRT, nunca aproxima."""
    units = conferir_plano(p)
    por_id, externos, bytes_cta = {}, set(), {}
    for r in recibos:
        pid = r.get("publication_id")
        if pid not in units or pid in por_id or r.get("plan_sha256") != p["plan_sha256"]:
            raise ValueError("recibo fora do plano/duplicado")
        u = units[pid]
        ex = (u["platform"], _id(r.get("native_id")))
        d = _dt(r.get("published_at"))
        sha = _sha(r.get("asset_sha256"))
        _texto(r.get("source_ref"))
        if (ex in externos or d <= _dt(p["sealed_at"]) or r.get("cta_code") != u["cta_code"]
                or r.get("platform") != u["platform"] or r.get("asset_variant") != u["asset_variant"]
                or (sha in bytes_cta and bytes_cta[sha] != u["cta_code"])):
            raise ValueError("recibo/CTA/mídia incompatível")
        if u["destination_id"] is not None:
            validar_destino(p["destinations"][u["destination_id"]], u["cta_code"], u["platform"], d)
        externos.add(ex)
        bytes_cta[sha] = u["cta_code"]
        por_id[pid] = r
    resultados = {}
    for s in snapshots:
        pid = s.get("publication_id")
        if pid not in por_id or s.get("native_id") != por_id[pid]["native_id"] or s.get("platform") != units[pid]["platform"]:
            raise ValueError("snapshot sem recibo correspondente")
        fonte = _texto(s.get("source"))
        _texto(s.get("source_ref"))
        t, pub = _dt(s.get("collected_at")), _dt(por_id[pid]["published_at"])
        dia = (t.astimezone(FUSO).date() - pub.astimezone(FUSO).date()).days
        if t < pub or dia not in (1, 7):
            raise ValueError("snapshot fora de D+1/D+7")
        if s.get("scope") != "publicacao" or type(s.get("coverage_complete")) is not bool:
            raise ValueError("métrica agregada não é métrica da publicação")
        k = (pid, dia, fonte)
        if k in resultados:
            raise ValueError("snapshot duplicado; conciliar revisões antes")
        m = s.get("metrics")
        if not isinstance(m, dict) or set(m) - {"views", "seguidores_atribuidos", "comentarios", "skip_3s_pct", "tempo_medio_s", "duracao_s"}:
            raise ValueError("métricas sociais fora do contrato")
        for n, v in m.items():
            (_int if n in ("views", "seguidores_atribuidos", "comentarios") else _num)(v)
        if (m.get("skip_3s_pct") is not None and m["skip_3s_pct"] > 100) or m.get("duracao_s") == 0:
            raise ValueError("unidade inválida")
        resultados[k] = _taxa(m, p["primary_metric"]) if s["coverage_complete"] else None
    pares = {}
    for u in units.values():
        pares.setdefault(u["pair_id"], {})[u["arm"]] = u
    grupos = {}
    fontes_plat = {}
    for pid, dia, fonte in resultados:
        fontes_plat.setdefault((units[pid]["platform"], dia), set()).add(fonte)
    for par, ab in pares.items():
        a, b = ab["A"], ab["B"]
        for dia in (1, 7):
            fontes = fontes_plat.get((a["platform"], dia), set())
            for fonte in fontes:
                x = resultados.get((a["publication_id"], dia, fonte))
                y = resultados.get((b["publication_id"], dia, fonte))
                g = grupos.setdefault((a["platform"], dia, fonte), {"pares": [], "incompletos": 0})
                if x is None or y is None:
                    g["incompletos"] += 1
                else:
                    g["pares"].append({"pair_id": par, "A": x, "B": y, "B_menos_A": y-x})
    comparacoes = [{"platform": plat, "dia_civil": dia, "source": fonte, **g,
                    "n_pares": len(g["pares"]), "mediana_B_menos_A": median(r["B_menos_A"] for r in g["pares"]) if g["pares"] else None}
                   for (plat, dia, fonte), g in sorted(grupos.items())]
    return {"primary_metric": p["primary_metric"], "n_planejadas": len(units),
            "n_publicadas_com_recibo": len(por_id), "n_snapshots": len(resultados),
            "cobertura_dias": {str(d): {"unidades_com_valor": len({pid for pid, dia, f in resultados if dia == d and resultados[(pid, dia, f)] is not None}),
                                       "unidades_planejadas": len(units)} for d in (1, 7)},
            "n_pares_planejados": len(pares), "comparacoes": comparacoes, "autoriza_promocao": False}


def avaliar_economia(p, coortes):
    """Adapta agregados MONET-01/BASE03; não concilia transações nem substitui o parceiro."""
    conferir_plano(p)
    vistos, intervalos, out = set(), {}, []
    for c in coortes:
        cid, did = _id(c.get("cohort_id")), c.get("destination_id")
        if cid in vistos or did not in p["destinations"] or c.get("scope") != "destino":
            raise ValueError("coorte/escopo inválido ou duplicado")
        if c.get("plan_sha256") != p["plan_sha256"] or c.get("currency") != "BRL":
            raise ValueError("plano/moeda incompatível")
        _texto(c.get("source_ref"))
        _texto(c.get("regra_atribuicao"))
        if c["regra_atribuicao"] != p["destinations"][did]["regra_atribuicao"]:
            raise ValueError("regra de atribuição divergente")
        ini, fim, asof = map(_dt, (c.get("start"), c.get("end"), c.get("as_of")))
        if not _dt(p["sealed_at"]) <= ini < fim <= asof:
            raise ValueError("janela econômica inválida")
        if any(ini < z and a < fim for a, z in intervalos.get(did, [])):
            raise ValueError("coortes sobrepostas para o destino")
        intervalos.setdefault(did, []).append((ini, fim))
        vistos.add(cid)
        for k in ("verified", "mature", "coverage_complete"):
            if type(c.get(k)) is not bool:
                raise ValueError("atestações econômicas obrigatórias")
        clicks = _int(c.get("eligible_clicks"))
        clientes = _int(c.get("validated_first_customers"))
        pedidos = _int(c.get("validated_orders"))
        if clicks is not None and clientes is not None and clientes > clicks:
            raise ValueError("clientes iniciais acima dos cliques elegíveis da coorte")
        receita = _int(c.get("net_earnings_cents"), signed=True)
        caixa = _int(c.get("net_cash_received_cents"), signed=True)
        pagos = _int(c.get("cash_expenses_cents"))
        custos = c.get("costs", {})
        if not isinstance(custos, dict) or set(custos) - set(CUSTOS):
            raise ValueError("categorias de custo inválidas")
        cs = [_int(custos.get(k)) for k in CUSTOS]
        valido = c["verified"] and c["mature"] and c["coverage_complete"]
        contribuicao = receita - sum(cs) if valido and receita is not None and all(v is not None for v in cs) else None
        out.append({"cohort_id": cid, "destination_id": did, "scope": "destino",
                    "start": c["start"], "end": c["end"], "as_of": c["as_of"],
                    "status": "conciliado_declarado" if valido else "inconclusivo",
                    "eligible_clicks": clicks, "validated_first_customers": clientes,
                    "validated_orders": pedidos,
                    "first_customer_rate": clientes / clicks if valido and clientes is not None and clicks not in (None, 0) else None,
                    "net_earnings_cents": receita,
                    "net_cash_received_cents": caixa,
                    "epc_cents": receita / clicks if valido and receita is not None and clicks not in (None, 0) else None,
                    "contribution_cents": contribuicao,
                    "cash_roi": (caixa-pagos)/pagos if valido and caixa is not None and pagos not in (None, 0) else None,
                    "atribuicao_por_publicacao": False, "atribuicao_causal_ao_experimento": False})
    return {"coortes": out, "autoriza_promocao": False, "soma_global": None}
