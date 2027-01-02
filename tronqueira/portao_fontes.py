"""Portão de fontes do roteiro audiovisual (v2, 13/11/2026).

O roteiro vem em blocos; cada bloco é uma imagem na tela:
{"ordem": 3, "funcao": "apresentacao",
 "tela": {"imagem": "...", "legenda": "Rio de Janeiro · 29/8/1971", "movimento": "zoom_in"},
 "narracao": "Por volta das sete da noite...", "som": "tambor grave", "fontes": ["CLM-E43-003"]}

Princípios (decisão de 13/11/2026):
- canal de histórias: cena, diálogo e clima são livres;
- fonte obrigatória para fato sobre pessoa ou evento real e para o que se apresenta como
  ensinamento da religião; a fonte NUNCA é dita (vai para a descrição do vídeo);
- versões e crenças entram do jeito oral ("contam", "dizem", "nas casas se diz").

O portão é determinístico. O que ele não decide sozinho (detalhe inventado sobre pessoa
real, tom de aula sutil, fidelidade à premissa) vira aviso para o revisor narrativo.
"""
import re
import unicodedata

from . import filmes

FICCAO = {'Ficção com entidade', 'Ficção original'}
LIMITE_PALAVRAS_OBRA_AUTORAL = 35


def _norm(s: str) -> str:
    return unicodedata.normalize('NFKD', (s or '').lower()).encode('ascii', 'ignore').decode('ascii')


def _rx(*alternativas):
    return re.compile(r'\b(' + '|'.join(alternativas) + r')\b')


# Marca oral de versão ou crença: exigida para afirmação atestada (fonte fraca) ou de uso "atribuir".
ORAL = _rx(r'contam', r'conta-se', r'contava', r'contavam', r'dizem', r'diz-se', r'dizia', r'diziam', r'se diz',
           r'ha quem', r'nas casas', r'em muitas casas', r'em algumas casas', r'em certas casas', r'nos terreiros',
           r'na umbanda se', r'no candomble se', r'os mais velhos', r'juram', r'jurava', r'garantem', r'garantia',
           r'acreditam', r'acreditava', r'acreditavam', r'segundo (ele|ela|eles|elas)', r'conforme (ele|ela)',
           r'reza a lenda', r'quem viu', r'quem estava', r'ficou conhecid[ao]', r'ha versoes', r'outra versao',
           r'numa versao', r'em outra versao', r'uma das versoes',
           # atribuição de dentro da cena (titular, 07/12/2026: o "dizem" do narrador em todo trecho tira a imersão)
           r'juravam', r'garantiam', r'os jornais', r'a imprensa', r'falava-se', r'falavam', r'comentava-se',
           r'comentavam', r'murmuravam', r'sussurravam', r'espalhou-se', r'corria (a noticia|o boato|a historia)')
# Ressalva de quem comenta a prova (titular, 07/12/2026): a incerteza vai na moldura do ato ou na boca de quem estava
# na cena; o narrador não fecha a história dizendo que nada se prova.
RESSALVA = _rx(r'ninguem prova', r'ninguem provou', r'nao ha como (saber|provar|confirmar)', r'nao se pode (provar|confirmar)',
               r'nao foi possivel (provar|confirmar)', r'nunca se (provou|confirmou)', r'ninguem (confirma|confirmou)',
               r'nao ha provas?', r'impossivel (provar|confirmar)')
# Marca de divergência: exigida para afirmação contestada.
DIVERGENCIA = _rx(r'ha versoes', r'outras versoes', r'outra versao', r'em outra versao', r'ha quem (diga|conte|jure)',
                  r'nem todos', r'cada um conta', r'de outro jeito', r'outros dizem', r'outros contam', r'duas versoes')
# Ficção não pode atribuir a história à tradição (regra de entrada de 11/11/2026).
ATRIBUI_TRADICAO = _rx(r'os terreiros contam', r'a tradicao (diz|conta)', r'contam os mais velhos',
                       r'os mais velhos contam', r'conta a lenda', r'diz a lenda', r'segundo a tradicao',
                       r'nos terreiros se conta', r'reza a lenda')
# Vocabulário de aula: proibido na narração (a fonte não é dita).
AULA = _rx(r'estudos?', r'academic[oa]s?', r'artigos?', r'pesquisador(a|es|as)?', r'pesquisas?', r'fontes?',
           r'documentos?', r'bibliografia', r'segundo o livro', r'segundo a obra', r'historiadores?',
           r'registrou', r'registrada', r'registrado', r'registros?', r'nas palavras de', r'recolhid[ao] por')
# O narrador não conversa com o ouvinte nem pede inscrição.
NARRADOR_INVASIVO = _rx(r'fica comigo', r'fique comigo', r'eu vou te contar', r'vou te contar', r'repare',
                        r'presta atencao', r'preste atencao', r'inscreva', r'deixe seu like', r'deixa o like')
ANO = re.compile(r'\b(1[0-9]{3}|20[0-2][0-9])\b')
GRAFICO_SUICIDIO = _rx(r'corda', r'pescoco', r'enforcou-se', r'se enforcou', r'pendurad[oa]', r'se matou')
# Método de suicídio não é dito em nenhum bloco, cite ele fonte ou não (decisão de 13/11/2026: boas práticas
# de comunicação sobre suicídio e diretrizes do YouTube para conteúdo dramatizado sem detalhe gráfico).
METODO_SUICIDIO = _rx(r'enforc\w*', r'corda no pescoco', r'laco no pescoco', r'pendurou-se', r'se pendurou',
                      r'envenenou-se', r'se envenenou', r'cortou os pulsos', r'se jogou d\w+', r'atirou-se d\w+')
# "forca" (o instrumento) só com o texto acentuado: sem acento ela vira "força" (13/11/2026: falso positivo).
FORCA = re.compile(r'\bforcas?\b')
GRAFICO_VIOLENCIA = _rx(r'sangue jorr\w*', r'carne', r'decep\w+', r'arrancou a orelha', r'faca entrando')


def resolver_fonte(ref: str, claims: dict, pauta: str):
    """ID exato da afirmação (ou um ID CLM-... escrito dentro do texto). Texto aproximado NÃO resolve mais
    (auditoria S03-03): antes, 60% de semelhança bastava e o bloco passava citando a afirmação errada."""
    if ref in claims:
        return ref
    m = re.search(r'CLM-[A-Z0-9]+-\d{3}', ref or '')
    if m and m.group(0) in claims:
        return m.group(0)
    return None


def sugerir_fonte(ref: str, claims: dict, pauta: str):
    """Para a mensagem de erro: o ID da pauta cujo texto mais se parece com o que o roteirista escreveu em "fontes"
    (EP-0004, 15/11/2026: "Meyer: Antônia Maria de Beja em Recife por volta de 1718"). Só sugere, nunca aprova."""
    import difflib
    alvo = _norm(re.sub(r'^[^:]{1,40}:\s*', '', ref or ''))
    melhor, nota = None, 0.0
    for cid, c in claims.items():
        if c.get('pauta_id') not in filmes.pautas(pauta) or not c.get('proposition'):
            continue
        prop = _norm(c['proposition'])
        palavras = {w for w in re.findall(r'[a-z0-9]{4,}', alvo)}
        cobertura = len(palavras & set(re.findall(r'[a-z0-9]{4,}', prop))) / len(palavras) if palavras else 0
        r = 1.0 if alvo and (alvo in prop or prop in alvo) else max(
            difflib.SequenceMatcher(None, alvo, prop).ratio(), cobertura * 0.9)
        if r > nota:
            melhor, nota = cid, r
    return melhor if nota >= 0.6 else None


def atribuir(uso) -> bool:
    """narrative_use 'atribuir' (às vezes com exemplos: "atribuir ('segundo X', 'contam que')")."""
    return str(uso or '').strip().lower().startswith('atribuir')


def avaliar(roteiro: dict, claims: dict, autores=()) -> dict:
    """claims: {claim_id: {"pauta_id", "status", "narrative_use", "sensitivity", "protected_narrative", "narrative_origin"}}
    autores: sobrenomes de quem escreveu as fontes da pauta; dizer um deles na narração é citar a fonte (R13)."""
    erros, avisos, usadas = [], [], []
    ensinado = {}      # R15: ensinamento (afirmação atribuída a casas ou autores) -> bloco em que foi dito
    moldura = set()    # atos em que a versão já foi dita do jeito oral (titular, 07/12/2026: uma vez por ato basta)
    rx_autor = _rx(*[re.escape(_norm(a)) for a in autores]) if autores else None
    categoria = roteiro.get('categoria', '')
    pauta = roteiro.get('pauta_id')
    permitidas = filmes.pautas(pauta)
    ficcao = categoria in FICCAO

    def falha(lista, bloco, regra, msg):
        lista.append({'bloco': bloco, 'regra': regra, 'msg': msg})

    for b in roteiro.get('blocos', []):
        n = b.get('ordem')
        narr = b.get('narracao', '') or ''
        tela = b.get('tela') or {}
        legenda = tela.get('legenda') or ''
        nn, todo = _norm(narr), _norm(narr + ' ' + legenda)
        if not narr.strip() or not (tela.get('imagem') or '').strip():
            falha(erros, n, 'R0', 'bloco sem narração ou sem descrição da imagem')
            continue
        if ORAL.search(nn):
            moldura.add(b.get('ato'))
        if RESSALVA.search(nn):
            falha(erros, n, 'R16', f'ressalva de quem comenta a prova ("{RESSALVA.search(nn).group(0)}"): a dúvida vai na '
                  'moldura do ato ou na boca de quem estava na cena; o narrador guarda o mistério')
        if AULA.search(nn):
            falha(erros, n, 'R11', f'vocabulário de aula na narração ("{AULA.search(nn).group(0)}"): a fonte não é dita')
        if rx_autor and rx_autor.search(nn):
            falha(erros, n, 'R13', f'a narração diz o nome de quem escreveu a fonte ("{rx_autor.search(nn).group(0)}"): ele vai só na descrição')
        m_metodo = METODO_SUICIDIO.search(nn) or FORCA.search(narr.lower())
        if m_metodo:
            falha(erros, n, 'R14', f'método de suicídio na narração ("{m_metodo.group(0)}"): diga só que pôs fim à própria vida')
        if NARRADOR_INVASIVO.search(nn):
            falha(erros, n, 'R12', f'o narrador conversa com o ouvinte ("{NARRADOR_INVASIVO.search(nn).group(0)}")')
        if ficcao and ATRIBUI_TRADICAO.search(nn):
            falha(erros, n, 'R8', 'ficção não pode dizer que a história é contada pela tradição')
        brutos = b.get('fontes') or []
        ids = []
        for ref in brutos:
            cid = resolver_fonte(ref, claims, pauta)
            if cid is None:
                sug = sugerir_fonte(ref, claims, pauta)
                falha(erros, n, 'R1', f'"{ref}" não é o ID de uma afirmação do acervo: em "fontes" vai só o ID'
                      + (f' (talvez {sug})' if sug else ''))
                continue
            ids.append(cid)
        if brutos:
            b['fontes'] = ids
        if not ids:
            if not brutos and not ficcao and ANO.search(todo):
                falha(erros, n, 'R1', 'data de evento real sem fonte no bloco')
            continue
        for cid in ids:
            c = claims[cid]
            usadas.append(cid)
            if c['pauta_id'] not in permitidas:   # erro, não aviso (auditoria S03-03): a afirmação de outra história não sustenta esta
                falha(erros, n, 'R2', f'{cid} é da pauta {c["pauta_id"]}, não de {pauta}: use uma afirmação desta pauta')
                continue
            status, uso = c['status'], str(c['narrative_use'])
            if atribuir(uso) or status == 'attested':
                # Ensinamento se diz uma vez (titular, 05/12/2026: no EP-0008 as cores, a roupa, a oferenda e o "guarda
                # entradas" voltavam 2 e 3 vezes). Se a cena precisar de novo, mostra sem explicar.
                if cid in ensinado and ensinado[cid] != n:
                    falha(erros, n, 'R15', f'{cid} já foi explicada no bloco {ensinado[cid]}: não repita o ensinamento; '
                          'avance a história, ou mostre a cena sem explicar de novo e tire o ID de "fontes"')
                ensinado.setdefault(cid, n)
            if status == 'unsupported' or uso == 'nao_usar':
                falha(erros, n, 'R3', f'{cid} está marcada como sem apoio ou "não usar"')
                continue
            if status == 'disputed' and not (DIVERGENCIA.search(nn) or ORAL.search(nn)):
                falha(erros, n, 'R3', f'{cid} é contestada: conte como versão ("há quem conte de outro jeito…")')
            if status == 'attested' and not ORAL.search(nn):
                falha(erros, n, 'R5', f'{cid} é uma versão de uma casa ou de fonte fraca: diga do jeito oral ("contam", "nas casas se diz")')
            elif status == 'supported' and atribuir(uso) and not ORAL.search(nn):
                # auditoria S03-02: apoiada, mas a pesquisa pediu que fosse atribuída (é o que alguém conta ou afirma).
                # Titular, 07/12/2026: a moldura dita uma vez no ato vale para os trechos seguintes do mesmo ato, salvo
                # fato sobre pessoa real, que se atribui no próprio trecho (de preferência pela voz de quem estava lá).
                if c.get('sensitivity') == 'pessoa_real' or b.get('ato') not in moldura:
                    falha(erros, n, 'R5', f'{cid} deve ser atribuída, não dita como fato: pela boca de quem estava na cena '
                          '("a plateia jurava", "os jornais falavam") ou pela moldura do ato ("é assim que contam")'
                          + (' — pessoa real: no próprio trecho' if c.get('sensitivity') == 'pessoa_real' else ''))
            if c.get('protected_narrative') and (len(narr.split()) > LIMITE_PALAVRAS_OBRA_AUTORAL or not ORAL.search(nn)):
                falha(erros, n, 'R6', f'{cid} vem de obra autoral protegida: só uma menção curta, sem recontar a trama')
            sens = c.get('sensitivity')
            if sens == 'suicidio' and GRAFICO_SUICIDIO.search(nn):
                falha(erros, n, 'R7', f'{cid}: suicídio narrado com detalhe físico')
            if sens == 'violencia' and GRAFICO_VIOLENCIA.search(nn):
                falha(erros, n, 'R7', f'{cid}: violência narrada com detalhe físico')
            if sens == 'pessoa_real' and status != 'supported':
                falha(erros, n, 'R7', f'{cid}: fato sobre pessoa real exige afirmação apoiada por fonte forte ou média')
    return {'ok': not erros, 'erros': erros, 'avisos': avisos, 'claims_usadas': sorted(set(usadas))}


def carregar_claims(con, pauta_id: str = None) -> dict:
    sql = ('SELECT claim_id, pauta_id, status, narrative_use, sensitivity, protected_narrative, narrative_origin, '
           'proposition FROM claims')
    rows = con.execute(sql + (' WHERE pauta_id = ?' if pauta_id else ''), (pauta_id,) if pauta_id else ()).fetchall()
    return {r['claim_id']: dict(r) for r in rows}


# Palavras que aparecem em nomes de autor mas não identificam ninguém.
_NAO_SOBRENOME = {'de', 'da', 'do', 'das', 'dos', 'e', 'filho', 'junior', 'neto', 'org', 'orgs', 'et', 'al',
                  'sem', 'autor', 'indicado', 'desconhecido'}
_PALAVRA = r"[A-Za-zÀ-ÿ'-]+"


def autores_da_pauta(con, pauta_id: str) -> list:
    """Sobrenomes dos autores das fontes da pauta, para a regra R13 e para limpar o dossiê.

    Fica de fora o sobrenome que, nas proposições, aparece como nome de outra pessoa (ex.: autor
    "Dionisio Alves de Castro" e personagem real "José de Almeida Castro")."""
    import json
    spans, props = set(), []
    onde, ps = filmes.onde(pauta_id)
    for r in con.execute(f'SELECT span_ids, proposition FROM claims WHERE {onde}', ps):
        spans.update(json.loads(r['span_ids'] or '[]'))
        props.append(r['proposition'] or '')
    if not spans:
        return []
    marks = ','.join('?' * len(spans))
    pessoas = {}
    for r in con.execute(f"""SELECT DISTINCT s.author FROM sources s JOIN evidence_spans e ON e.source_id = s.source_id
                             WHERE e.span_id IN ({marks}) AND s.author IS NOT NULL""", list(spans)):
        for pessoa in re.split(r'[;,]| e ', r['author']):
            partes = [w for w in re.findall(_PALAVRA, pessoa) if _norm(w) not in _NAO_SOBRENOME and len(w) >= 4]
            if len(partes) >= 2:                      # nome e sobrenome: guarda o sobrenome
                pessoas.setdefault(partes[-1], set()).update(_norm(w) for w in re.findall(_PALAVRA, pessoa))
    nomes = []
    for sobrenome, do_autor in pessoas.items():
        outro = any(m.group(1)[0].isupper() and _norm(m.group(1)) not in do_autor
                    for t in props for m in re.finditer(rf"({_PALAVRA})\s+{re.escape(sobrenome)}\b", t))
        if not outro:
            nomes.append(sobrenome)
    return sorted(nomes)


_VERBOS = (r'(descrevem?|identificam?|relatam?|registram?|mencionam?|mostram?|apontam?|citam?|comprovam?|associam?|'
           r'indicam?|trazem|traz|afirmam?|narram?|contam?|apresentam?)')
_MOLDURA_OBRA = re.compile(r'^\s*(o |a |os |as |um |uma )?(estudos?|artigos?|pesquisas?|trabalhos?|disserta[cç][aã]o|tese|'
                           r'livros?|obras?|fontes?)( acad[eê]mic[oa]s?)?( de [^ ]+( e [^ ]+)?| [A-ZÀ-Ý][^ ]*/[^ ]+)?\s+'
                           + _VERBOS + r'\s+(que\s+)?', re.I)
_MOLDURA_VERSAO = re.compile(r'^\s*(na|numa) vers[aã]o (registrada|recolhida|descrita|publicada) (por|em) [^,]+,\s*', re.I)


def limpar_proposicao(texto: str, autores) -> str:
    """Tira da proposição a moldura da pesquisa ("O estudo descreve…", "Johnson registra…"), deixando o fato."""
    t = _MOLDURA_VERSAO.sub('', texto or '')
    t = _MOLDURA_OBRA.sub('', t)
    if autores:
        sob = '(' + '|'.join(re.escape(a) for a in autores) + ')'
        quem = rf"(?:{_PALAVRA}\s+)?{sob}(?:\s*(?:e|/)\s*(?:{_PALAVRA}\s+)?{sob})?"
        t = re.sub(rf'^\s*(segundo|conforme|para)\s+{quem}\s*,\s*', '', t, flags=re.I)
        t = re.sub(rf'^\s*{quem}\s+{_VERBOS}\s*,?\s*(que\s+)?', '', t)
        t = re.sub(rf'\s+(em|por|de|segundo)\s+{quem}\b', '', t)
    t = re.sub(r'^[\s,;:]+', '', t).strip()
    return t[:1].upper() + t[1:] if t else t


# Sites que hospedam cópias de livros protegidos: a obra entra na descrição, o link não.
SEM_LINK = ('scribd.com', 'studocu.com', 'docero.com', 'pdfcoffee.com', 'dokumen.pub', 'idoc.pub', 'doceru.com',
            'yausha.com.br')


def _sem_link(url) -> bool:
    return not url or any(d in url for d in SEM_LINK)


def descricao_fontes(con, claim_ids) -> str:
    """Bloco "Fontes" da descrição do vídeo, a partir das afirmações usadas no roteiro."""
    import json
    if not claim_ids:
        return ''
    marks = ','.join('?' * len(claim_ids))
    spans = set()
    for r in con.execute(f'SELECT span_ids FROM claims WHERE claim_id IN ({marks})', list(claim_ids)):
        spans.update(json.loads(r['span_ids']))
    if not spans:
        return ''
    marks = ','.join('?' * len(spans))
    fontes = con.execute(f"""SELECT DISTINCT s.title, s.author, s.url FROM sources s
                             JOIN evidence_spans e ON e.source_id = s.source_id
                             WHERE e.span_id IN ({marks}) ORDER BY s.author""", list(spans)).fetchall()
    linhas = [f"- {f['author'] or 'sem autor indicado'}. {f['title']}." + ('' if _sem_link(f['url']) else f" {f['url']}")
              for f in fontes]
    return 'Fontes desta história:\n' + '\n'.join(linhas)


def fonte_curta(con, claim_ids, maximo: int = 70) -> str | None:
    """Rótulo curto de fonte para o cartão na tela ("Fonte: autor, título"). Só fonte com autor indicado:
    "sem autor indicado" na tela enfraquece em vez de dar crédito (decisão de 28/11/2026)."""
    import json
    if not claim_ids:
        return None
    marks = ','.join('?' * len(claim_ids))
    spans = set()
    for r in con.execute(f'SELECT span_ids FROM claims WHERE claim_id IN ({marks})', list(claim_ids)):
        spans.update(json.loads(r['span_ids']))
    if not spans:
        return None
    marks = ','.join('?' * len(spans))
    for f in con.execute(f"""SELECT DISTINCT s.title, s.author FROM sources s
                             JOIN evidence_spans e ON e.source_id = s.source_id
                             WHERE e.span_id IN ({marks}) AND COALESCE(TRIM(s.author), '') != ''
                             ORDER BY s.author""", list(spans)):
        autor = ' '.join(f['author'].split())
        if autor.lower().startswith(('sem autor', 'desconhecido', 'anônimo', 'anonimo')):
            continue
        rotulo = f'Fonte: {autor}'
        titulo = ' '.join((f['title'] or '').split())
        if titulo and len(rotulo) + 2 + len(titulo) <= maximo:
            rotulo += f', {titulo}'
        elif titulo and len(rotulo) + 6 < maximo:
            rotulo += ', ' + titulo[:maximo - len(rotulo) - 3].rstrip() + '…'
        return rotulo[:maximo]
    return None
