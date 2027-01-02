"""Etapa 03 do pipeline: o gerador de roteiro audiovisual (v2, 13/11/2026).

Para um episódio em PESQUISA (dossiê pronto):
1. monta o dossiê da pauta a partir do acervo;
2. ESCALETA: uma chamada planeja o gancho frio, as perguntas abertas, as viradas, o clímax
   e divide a história em 3 atos com o tamanho de cada um;
3. ATOS: uma chamada por ato escreve os blocos (cada bloco = uma imagem na tela), recebendo
   a escaleta e o fim do ato anterior. Escrever por partes garante o tamanho;
4. confere a estrutura e passa no portão de fontes;
5. se reprovar, reescreve SÓ os atos com erro, levando os erros (até 2 rodadas);
6. aprovado → ROTEIRO, com o bloco de fontes da descrição pronto; senão → FALHA, com o motivo.

Toda chamada passa pelo livro-caixa (EP-xxxx:roteiro:vN:escaleta e :vN:atoK).
"""
import hashlib
import json
import re
from pathlib import Path

from . import continuidade, direcao_arte, experimentos, filmes, modelos
from .db import agora
from .estados import mudar_estado
from .livro_caixa import operacao
from . import series
from .execucao import avaliar_execucao, carregar_catalogo, pessoas_reais, protege_menor, MOVIMENTOS
from .portao_fontes import (AULA, _norm, atribuir, autores_da_pauta, avaliar, carregar_claims, descricao_fontes,
                            limpar_proposicao)

GUIA = Path(__file__).resolve().parents[1] / 'docs' / 'guia_de_estilo.md'
ABERTURA_FIXA = 'Acende a vela. Essa história vem de longe.'
FECHAMENTO_FIXO = 'A vela apagou. Mas a história continua andando por aí.'
PALAVRAS_POR_MINUTO = 140         # Algenib, ritmo natural, ato inteiro com pausas (Whisper, 14/11/2026: 141)
MAX_PALAVRAS_BLOCO = 42           # ~18 s de narração por imagem (pedido: 20 a 38)
MAX_PALAVRAS_GANCHO = 30          # gancho frio de até ~20 s
# 25/12/2026: o pedido continua o mesmo, mas o portão aceita uma sobra. De 22 a 24/12 dois roteiros pagos foram para o lixo
# por um gancho de 31 palavras e por um bloco de 43 a 50. Com a montagem viva, bloco mais longo ganha mais planos.
SOBRA_GANCHO, SOBRA_BLOCO = 6, 14
ATOS = 3
PESO_ATOS = (0.25, 0.50, 0.25)   # começo, meio e fim
# 02/01/2027: o filme (data/filmes.json) tem um ato por capítulo. Um ato de 50% de 30 min passaria do que o modelo escreve bem
# numa resposta só, e cada capítulo precisa de gancho e fim próprios.
MINUTOS_FILME, ATOS_FILME = 20, 7
MAX_RODADAS_REESCRITA = 3
# P4: uma imagem pode servir a dois blocos seguidos (o segundo mostra um detalhe dela). Fica desligado até o titular
# aprovar o visual no teste do piloto. Testado em 15/11/2026 e recusado: uma imagem por bloco é superior (titular).
REAPROVEITAR_IMAGEM = False
FICCAO = {'Ficção com entidade', 'Ficção original'}
AVISO_APOIO = ('Esta história fala de morte por suicídio. Se você está passando por um momento difícil, '
               'o CVV conversa com você de graça, 24 horas: ligue 188 ou acesse cvv.org.br.')

ESTRUTURAS = {
    'Pacto e preço': 'alguém deseja algo, faz um trato, ganha, e o preço aparece quando menos espera',
    'Jornada': 'o protagonista sai do lugar, enfrenta provas no caminho e volta transformado (ou não volta)',
    'Julgamento': 'uma falta é cometida, a cobrança chega e a sentença revela quem a pessoa é',
    'Mistério investigado': 'um fato estranho, alguém investiga, pistas falsas, a revelação muda o sentido do começo',
    'Conto moral': 'uma escolha pequena, consequências que crescem, a lição dita pela própria história',
    'Origem': 'como algo passou a existir ou como alguém se tornou quem é',
}
ABERTURAS = {
    'Cena no meio da ação': 'o gancho frio entra no meio de um momento de tensão',
    'Fato surpreendente': 'o gancho frio é um fato real e surpreendente da história',
    'Pergunta': 'o gancho frio planta uma pergunta que a história vai responder',
    'Voz de personagem': 'o gancho frio é uma fala curta de personagem, lida pelo narrador',
}
FORMATO_ESCALETA = {
    'titulo_de_trabalho': '...', 'gancho_frio': 'o momento mais forte, em uma frase',
    'desejo_e_obstaculo': 'o que o protagonista quer e quem duvida, proíbe ou cobra por isso, em uma frase; aparece até o bloco 3',
    'perguntas_abertas': ['pergunta que prende e só é respondida depois'], 'viradas': ['...', '...'],
    'climax': '...', 'desfecho': '...',
    'cenarios': [{'id': 'c1', 'nome': 'nome curto', 'descricao': 'aparência fixa do lugar: chão, paredes, objetos, luz própria, em uma frase',
                  'epoca': 'lugar e época, se diferente do resto'}],
    'personagens': [{'nome': 'nome usado na história',
                     'aparencia': 'idade, pele, rosto, cabelo, roupa e um traço marcante, em uma frase'}],
    'direcao_de_arte': {'genero': 'terror | misterio | drama | mito',
                        'sentimento': 'o sentimento geral que a história deixa em quem assiste, em uma frase'},
    'atos': [{'ato': 1, 'o_que_acontece': '...', 'termina_com': 'a pergunta ou virada que puxa o próximo ato',
              'trilha': 'misterio | suspense | melancolia (o clima da música de fundo do ato)',
              'luz': 'terror | misterio | melancolia | epico | sagrado | esperanca (a luz e a cor das imagens do ato)'}],
}
FORMATO_BLOCO = {'ordem': 1, 'funcao': 'gancho | ritual | apresentacao | conflito | virada | climax | desfecho | fechamento',
                 'tela': {'imagem': 'o que se vê, para o ilustrador', 'legenda': 'texto curto na tela ou null',
                          'movimento': 'zoom_in | zoom_out | pan_esquerda | pan_direita',
                          'epoca': 'lugar e época da cena, curto (ex.: "reino de Oyó, tempo mítico"; "Lapa, Rio de Janeiro, anos 1940")',
                          'personagens': ['nomes da lista de personagens da escaleta que aparecem nesta imagem'],
                          'cenario': 'id do cenário da escaleta', 'hora': 'madrugada | amanhecer | dia | entardecer | noite',
                          'continuidade': 'estado visível que precisa continuar (roupa molhada, vela na mão) ou null'},
                 'narracao': 'o que o narrador fala (20 a 38 palavras)',
                 'som': {'ambiente': 'id do catálogo', 'efeito': 'id do catálogo ou null'},
                 'fontes': ['CLM-... só quando o bloco afirma fato real ou ensinamento da religião']}


class SemDossie(RuntimeError):
    pass


# ---------------- dossiê ----------------

def tem_suicidio(con, pauta_id: str) -> bool:
    onde, ps = filmes.onde(pauta_id)
    return bool(con.execute(f"SELECT 1 FROM claims WHERE {onde} AND sensitivity = 'suicidio'", ps).fetchone())


def pesos(minutos: int) -> tuple:
    return PESO_ATOS if minutos < MINUTOS_FILME else (1 / ATOS_FILME,) * ATOS_FILME


def atos_de(minutos: int) -> int:
    return len(pesos(minutos))


def montar_dossie(con, pauta_id: str) -> dict:
    topico = con.execute('SELECT * FROM topics WHERE pauta_id = ?', (pauta_id,)).fetchone()
    if topico is None:
        raise SemDossie(f'pauta {pauta_id} não existe')
    veredito = con.execute('SELECT * FROM pauta_verdicts WHERE pauta_id = ?', (pauta_id,)).fetchone()
    categoria = topico['category']
    if veredito is None and categoria != 'Ficção original':
        raise SemDossie(f'pauta {pauta_id} sem pesquisa aceita: só ficção original dispensa dossiê')
    usaveis, proibidas, notas = [], [], []
    filme = filmes.da_pauta(pauta_id)
    autores = autores_da_pauta(con, pauta_id)
    onde, ps = filmes.onde(pauta_id)
    for c in con.execute(f'SELECT * FROM claims WHERE {onde} ORDER BY claim_id', ps):
        raw = json.loads(c['raw_json'])
        fato = limpar_proposicao(c['proposition'], autores)
        item = {'claim_id': c['claim_id'], 'proposicao': fato,
                # auditoria S03-02: narrative_use 'atribuir' também pede o jeito oral, mesmo com fonte forte
                'como_usar': ('dizer como versão, no próprio trecho' if c['status'] in ('attested', 'disputed')
                              else 'atribuir no próprio trecho, pela voz de quem estava na cena ou dos jornais da época'
                              if atribuir(c['narrative_use']) and c['sensitivity'] == 'pessoa_real'
                              else 'atribuir uma vez no ato (moldura) ou pela voz de quem estava na cena'
                              if atribuir(c['narrative_use'])
                              else 'pode ser dito como fato'),
                'cautelas': raw.get('limits_and_cautions'), 'sensibilidade': c['sensitivity'],
                'obra_autoral': bool(c['protected_narrative'])}
        if c['status'] == 'unsupported' or c['narrative_use'] == 'nao_usar':
            proibidas.append(item)
        elif AULA.search(_norm(fato)) or any(a in fato for a in autores):
            notas.append(fato)          # nota sobre a pesquisa (ex.: qual nome usar): serve para decidir, não para narrar
        else:
            usaveis.append(item)
    return {'pauta_id': pauta_id, 'titulo': topico['titulo'], 'protagonista': topico['protagonista'],
            'tradicao': topico['tradicao'], 'categoria': categoria,
            'premissa': (filme or {}).get('premissa') or _premissa_revista(pauta_id) or (veredito['premise'] if veredito else _premissa_do_banco(pauta_id)),
            'cautelas_da_pesquisa': veredito['cautions'] if veredito else None,
            'afirmacoes_usaveis': usaveis, 'nao_afirmar': [p['proposicao'] for p in proibidas],
            'notas_para_quem_escreve': notas,
            **({'filme': {'pergunta': filme['pergunta'], 'capitulos': [{'ato': i, **c} for i, c in enumerate(filme['capitulos'], 1)]}}
               if filme else {}),
            **({'serie': serie} if (serie := series.da_pauta(pauta_id)) else {})}


def _premissa_revista(pauta_id):
    """Premissa reescrita depois de um bloqueio por conteúdo (data/premissas_revistas.json); manda sobre a do veredito."""
    arq = Path(__file__).resolve().parents[1] / 'data' / 'premissas_revistas.json'
    if not arq.exists():
        return None
    return (json.loads(arq.read_text(encoding='utf-8')).get(pauta_id) or {}).get('premissa')


def _premissa_do_banco(pauta_id):
    arq = Path(__file__).resolve().parents[1] / 'data' / 'pautas.jsonl'
    for linha in arq.read_text(encoding='utf-8').splitlines():
        p = json.loads(linha)
        if p['pauta_id'] == pauta_id:
            return p.get('premissa')
    return None


# ---------------- pedidos ----------------

def _sistema(formato) -> str:
    return (GUIA.read_text(encoding='utf-8') + '\n\n## Formato da resposta\nResponda somente com JSON neste formato:\n'
            + json.dumps(formato, ensure_ascii=False, indent=1))


def pedido_escaleta(dossie, estrutura, abertura, minutos, licoes=None):
    alvo = minutos * PALAVRAS_POR_MINUTO
    usuario = {'tarefa': 'escaleta',
               'instrucao': 'Planeje a história antes de escrever. Fidelidade total à premissa do dossiê.',
               'dossie': dossie,
               'estrutura': {'nome': estrutura, 'como_funciona': ESTRUTURAS.get(estrutura, '')},
               'abertura': {'tipo': abertura, 'como_funciona': ABERTURAS.get(abertura, '')},
               'tamanho': {'minutos': minutos, 'palavras': alvo,
                           'atos': [{'ato': i + 1, 'palavras': int(alvo * p)} for i, p in enumerate(pesos(minutos))]}}
    if dossie.get('filme'):
        usuario['filme'] = ('É um filme de vários capítulos. Cada ato é o capítulo de mesmo número em dossie.filme.capitulos: siga o '
                            'que ele conta e como termina. Uma pergunta só, a de dossie.filme.pergunta, atravessa o filme e se '
                            'responde no último capítulo. Cada capítulo abre numa cena nova e fecha com um motivo para ouvir o próximo.')
    if licoes:
        usuario['licoes_dos_roteiros_anteriores'] = licoes
    return _sistema(FORMATO_ESCALETA), json.dumps(usuario, ensure_ascii=False)


def palavras_do_ato(minutos, ato):
    return int(minutos * PALAVRAS_POR_MINUTO * pesos(minutos)[ato - 1])


def saida_do_ato(minutos, ato):
    """Limite de tokens de saída de um ato. Cada bloco leva, além da narração, a descrição da imagem, o som e a
    trilha: em 15/11 o EP-0002 bateu 2.620 tokens no ato 1 com o limite antigo (palavras x 4 + 1.500) e o JSON
    veio cortado. Só se paga o que sai, então a folga é de graça."""
    return palavras_do_ato(minutos, ato) * 16 + 6000      # 11/12: o ato 2 de 7 min (8.900) bateu o teto em 3 tentativas


def pedido_ato(dossie, escaleta, ato, minutos, fim_anterior=None, erros=None, versao_anterior=None, ja_ditos=None,
               licoes=None):
    palavras = palavras_do_ato(minutos, ato)
    atos = atos_de(minutos)
    lembretes = [f'Escreva SÓ o ato {ato} de {atos}, com {palavras} palavras de narração no total '
                 f'(de {int(palavras * 0.85)} a {int(palavras * 1.2)}), em blocos de 20 a 38 palavras (cada bloco é uma imagem de 9 a 16 segundos).']
    if ato == 1:
        lembretes += [f'Bloco 1: gancho frio (até {MAX_PALAVRAS_GANCHO} palavras), o momento mais forte, antes de qualquer apresentação.',
                      f'Bloco 2: a narração começa exatamente com "{ABERTURA_FIXA}" e a frase seguinte já é a história: o '
                      'protagonista, pelo nome, fazendo ou querendo alguma coisa. Nada de apresentar a história ("Dizem que", '
                      '"Contam que", "Vem do tempo em que", "Passa-se em", "Começa numa"): é nesse ponto que o público vai embora.',
                      'Até o fim do bloco 3, quem assiste já sabe o que o protagonista quer e quem ou o que está no caminho. '
                      'Lugar, época e passado entram depois, no meio da ação. Se uma versão precisa de atribuição, ela entra '
                      'do bloco 3 em diante.']
    if ato == atos:
        lembretes.append(f'O último bloco termina exatamente com "{FECHAMENTO_FIXO}", e antes dessa frase '
                         f'tem no máximo 32 palavras.')
    lembretes += series.lembretes(dossie.get('serie'), ato, atos)
    if dossie.get('filme'):
        cap = dossie['filme']['capitulos'][ato - 1]
        lembretes.append(f'Este ato é o capítulo "{cap["nome"]}" do filme. {cap["conta"]} Quem chegou agora precisa entender a cena; '
                         'não resuma os capítulos anteriores e não diga a palavra "capítulo".')
    if REAPROVEITAR_IMAGEM:
        lembretes.append('Em cerca de metade dos blocos (nunca nos blocos 1 e 2, nunca dois seguidos), continue na mesma '
                         'imagem do bloco anterior: marque "tela": {"continua": true, "movimento": ...} e não descreva '
                         'imagem nova. A câmera se aproxima de um detalhe da cena; use quando a narração segue no mesmo '
                         'lugar e no mesmo momento.')
    if dossie['categoria'] in FICCAO:
        lembretes.append('É ficção: o enredo é do canal. Nunca diga que os terreiros ou os mais velhos contam esta história.')
    if ja_ditos:
        lembretes.append('Ensinamentos já explicados nos atos anteriores (afirmação e bloco): ' +
                         '; '.join(f"{d['afirmacao']} no bloco {d['bloco']}" for d in ja_ditos) +
                         '. Não explique de novo: avance a história. Se a cena voltar a mostrar algo deles, mostre sem explicar.')
    catalogo = carregar_catalogo()
    # o que não muda entre os atos e as reescritas vem primeiro e é reaproveitado do cache (PROD-OPT-01, 01.7a)
    fixo = {'dossie': dossie, 'escaleta': escaleta,
            'sons_disponiveis': {k: {i: v['descricao'] for i, v in catalogo[k].items()} for k in ('ambiente', 'efeito')},
            'movimentos_disponiveis': list(MOVIMENTOS)}
    if licoes:   # iguais em todos os atos do episódio: ficam no trecho fixo, reaproveitado do cache
        fixo['licoes_dos_roteiros_anteriores'] = licoes
    variavel = {'tarefa': f'ato {ato}', 'ato': ato, 'fim_do_ato_anterior': fim_anterior, 'lembretes': lembretes}
    if erros:
        variavel['instrucao'] = 'Reescreva este ato corrigindo TODOS os erros. Mantenha o que está certo.'
        variavel['versao_anterior_do_ato'] = versao_anterior
        variavel['erros_a_corrigir'] = erros
    return _sistema({'blocos': [FORMATO_BLOCO]}), modelos.json_com_trecho_fixo(fixo, variavel)


# ---------------- lições das reprovações ----------------

GUIA_FATOS = ('Fatos: o revisor achou bloco que diz mais do que a fonte (nome, data, lugar, número, quem fez o quê). '
              'Ponha na narração só o que a afirmação citada sustenta; o resto vira cena, clima ou fala, sem dado novo.')
GUIA_TRAMA = ('Trama: roteiros foram reprovados por repetir a trama de outro episódio. Escolha conflito, motivação e '
              'desfecho diferentes dos episódios anteriores, não só outro personagem.')


def licoes_recentes(con, episode_id: str, janela: int = 20, maximo: int = 6) -> list:
    """O que os revisores mais reprovaram nos últimos roteiros de outros episódios, em poucas linhas.

    21/12/2026 (titular: o aprendizado das reprovações tem de voltar para o roteiro seguinte): até aqui cada episódio
    começava do zero, e os mesmos erros se repetiam (ritmo, fato além da fonte, trama repetida). As lições saem das
    notas e das correções do revisor gravadas em script_versions, sem chamada paga. Vão no pedido da escaleta e de
    cada ato; a revisão continua igual, então a lição só orienta, não aprova nada."""
    from .revisao import CRITERIOS, NOTA_MINIMA   # import tardio: revisao importa este módulo
    linhas = con.execute('SELECT gate_result FROM script_versions WHERE episode_id != ? AND gate_result IS NOT NULL '
                         'ORDER BY created_at DESC LIMIT ?', (episode_id, janela)).fetchall()
    revistas, fracos, exemplos, fatos, trama, regras = 0, {}, {}, 0, 0, {}
    for (g,) in linhas:
        try:
            d = json.loads(g or '{}')
        except ValueError:
            continue
        for e in d.get('erros') or []:
            if isinstance(e, dict) and e.get('regra') and e.get('msg'):
                regras.setdefault(e['regra'], [0, str(e['msg'])[:160]])[0] += 1
        r = d.get('revisao') or {}
        if not r.get('notas'):
            continue
        revistas += 1
        for c, n in r['notas'].items():
            if c in CRITERIOS and isinstance(n, int) and n <= NOTA_MINIMA:
                fracos[c] = fracos.get(c, 0) + 1
        for pr in (r.get('parecer') or {}).get('problemas') or []:
            c, como = pr.get('criterio'), (pr.get('como_corrigir') or '').strip()
            if c in CRITERIOS and como and len(exemplos.setdefault(c, [])) < 2:
                exemplos[c].append(como[:160])
        fatos += any(f.get('tipo') in ('contradiz', 'sem_fonte') for f in (r.get('parecer') or {}).get('fatos') or []
                     if isinstance(f, dict))
        trama += any('repete a trama' in m for m in r.get('motivos') or [])
    licoes = []   # fato e trama reprovam sozinhos: vêm antes das notas baixas
    if fatos:
        licoes.append(GUIA_FATOS + f' Aconteceu em {fatos} das últimas {revistas} revisões.')
    if trama:
        licoes.append(GUIA_TRAMA + f' Aconteceu em {trama} das últimas {revistas} revisões.')
    for c, n in sorted(fracos.items(), key=lambda x: (-x[1], x[0])):
        if n < 2:
            continue
        txt = f'{c}: {CRITERIOS[c]}. Nota {NOTA_MINIMA} ou menos em {n} das últimas {revistas} revisões.'
        if exemplos.get(c):
            txt += ' O revisor pediu, por exemplo: ' + ' / '.join(exemplos[c]) + ' (exemplos de outras histórias).'
        licoes.append(txt)
    for regra, (n, msg) in sorted(regras.items(), key=lambda x: -x[1][0]):
        if n >= 2:
            licoes.append(f'Portão {regra} reprovou {n} roteiros recentes, por exemplo: {msg}')
    return licoes[:maximo]


# ---------------- conferências ----------------

def palavras(blocos) -> int:
    return sum(len((b.get('narracao') or '').split()) for b in blocos)


def limite_do_bloco(i: int, total: int) -> int:
    """As frases fixas de abertura (bloco 2) e de fechamento (último bloco) não contam no limite do bloco: são a
    marca do narrador, não texto do roteirista. Em 23/11 o EP-0007 travou só porque o último bloco tinha 38 palavras
    próprias + as 10 do fechamento (48 > 42), e três reescritas pagas não resolveram."""
    extra = len(FECHAMENTO_FIXO.split()) if i == total - 1 else len(ABERTURA_FIXA.split()) if i == 1 else 0
    return MAX_PALAVRAS_BLOCO + SOBRA_BLOCO + extra


def checar_estrutura(blocos: list, minutos: int) -> list:
    erros = []
    if len(blocos) < 4:
        return [{'bloco': None, 'regra': 'E0', 'msg': 'roteiro com menos de 4 blocos'}]
    if blocos[0].get('funcao') != 'gancho' or len((blocos[0].get('narracao') or '').split()) > MAX_PALAVRAS_GANCHO + SOBRA_GANCHO:
        erros.append({'bloco': 1, 'regra': 'E1', 'msg': f'o bloco 1 deve ser o gancho frio, com até {MAX_PALAVRAS_GANCHO} palavras'})
    if not (blocos[1].get('narracao') or '').startswith(ABERTURA_FIXA):
        erros.append({'bloco': 2, 'regra': 'E1', 'msg': f'o bloco 2 deve começar com "{ABERTURA_FIXA}"'})
    if not (blocos[-1].get('narracao') or '').rstrip().endswith(FECHAMENTO_FIXO):
        erros.append({'bloco': len(blocos), 'regra': 'E2', 'msg': f'o último bloco deve terminar com "{FECHAMENTO_FIXO}"'})
    alvo, n = minutos * PALAVRAS_POR_MINUTO, palavras(blocos)
    if not 0.8 * alvo <= n <= 1.25 * alvo:
        erros.append({'bloco': None, 'regra': 'E3', 'msg': f'{n} palavras; o alvo é {alvo} (aceito de {int(0.8 * alvo)} a {int(1.25 * alvo)})'})
    for i, b in enumerate(blocos):
        if len((b.get('narracao') or '').split()) > limite_do_bloco(i, len(blocos)):
            erros.append({'bloco': b.get('ordem'), 'regra': 'E4',
                          'msg': f'bloco com mais de {limite_do_bloco(i, len(blocos))} palavras: encurte ou divida em dois blocos'})
        if not b.get('funcao'):
            erros.append({'bloco': b.get('ordem'), 'regra': 'E5', 'msg': 'bloco sem função dramática'})
    return erros


VERSAO = 'Há quem conte assim: '


def contar_como_versao(blocos: list, erros: list) -> int:
    """Conserto sem modelo: o bloco com afirmação contestada (R3) ganha a moldura de versão que o portão pede. É o que o
    guia manda dizer; faltava só a frase (EP-0038, 24/12/2026). Devolve quantos blocos mudou; o portão confere de novo."""
    alvo = {e['bloco'] for e in erros if e['regra'] == 'R3' and 'contestada' in e['msg']}
    n = 0
    for b in blocos:
        t = b.get('narracao') or ''
        if b.get('ordem') not in alvo or VERSAO in t or b.get('funcao') == 'gancho':
            continue
        b['narracao'] = (f'{ABERTURA_FIXA} {VERSAO}{t[len(ABERTURA_FIXA):].strip()}' if t.startswith(ABERTURA_FIXA)
                         else VERSAO + t)
        n += 1
    return n


# 22/12/2026: nos 9 longos com curva de retenção, a mediana cai de 76% aos 15 s para 43% aos 60 s e depois quase não
# cai mais. É o trecho do ritual, e os 20 roteiros conferidos seguiam com uma apresentação da história.
RODEIO = re.compile(r'^(e um aviso|e começa|e fala|dizem|contam|falam|vem d|volta a|passa(-se)?\b|começa\b|dess[ae]s|daquel[ae]s|do tempo|'
                    r'de um tempo|é assim que|quem conta|é uma história|uma história)', re.I)


def abertura_enrola(blocos: list) -> list:
    """Erro E6 quando a frase depois do ritual apresenta a história em vez de contá-la. Só orienta a reescrita: nunca
    segura um roteiro na última rodada."""
    if len(blocos) < 2:
        return []
    depois = (blocos[1].get('narracao') or '').replace(ABERTURA_FIXA, '', 1).strip()
    if not RODEIO.match(depois):
        return []
    return [{'bloco': 2, 'regra': 'E6', 'msg': f'depois do ritual, "{depois[:50]}..." apresenta a história. Comece pelo '
             'protagonista, com nome, fazendo ou querendo algo; lugar e época entram depois'}]


# ---------------- geração ----------------

PREFIXO_LOTE = 'lote:'


def _chamar(con, op_id, modelo, sistema, usuario, max_saida, chamar):
    """Uma chamada paga pelo livro-caixa. Devolve o JSON ou None (resposta cortada/inválida, já custeada).

    Na produção (`chamar` é o `modelos.chamar` real), a chamada da Anthropic vai por lote, pela metade do preço, com
    o mesmo pedido e o mesmo resultado; só demora mais. O id do lote fica anotado na operação antes da espera: se a
    espera estourar, a próxima execução busca o mesmo lote em vez de pagar outro. TRONQUEIRA_LOTE=0 desliga."""
    em_lote = chamar is modelos.chamar and modelos.lote_ativo() and modelos.fornecedor(modelo) == 'anthropic'
    estimativa = modelos.estimativa_centavos(modelo, sistema, usuario, max_saida, lote=em_lote)
    with operacao(con, op_id, modelo, estimativa, retomavel=em_lote) as op:
        if op.resultado_existente:                     # já paga numa execução anterior: a resposta ficou gravada
            try:
                return json.loads(op.resultado_existente)
            except (TypeError, ValueError):
                return None
        try:
            if em_lote:
                retomada = op.retomada if (op.retomada or '').startswith(PREFIXO_LOTE) else None
                resposta, uso = modelos.chamar_lote_claude(
                    modelo, sistema, usuario, max_saida,
                    lote_existente=retomada[len(PREFIXO_LOTE):] if retomada else None,
                    ao_criar=lambda bid: op.anotar(PREFIXO_LOTE + bid))
            else:
                resposta, uso = chamar(modelo, sistema, usuario, max_saida)
        except modelos.RespostaInvalida as e:
            # diagnóstico no log da execução: o motivo e o começo e o fim do texto
            t = getattr(e, 'texto', None) or ''
            print(f'RESPOSTA INVÁLIDA {op_id}: {e} | saída={e.uso.get("output_tokens")} | início={t[:200]!r} | fim={t[-200:]!r}',
                  flush=True)
            if 'cortada' in str(e) and t:
                rep = _maior_repeticao(t)
                if rep:
                    print(f'  repetição no texto cortado: {rep!r}', flush=True)
            op.concluir(modelos.custo_centavos(modelo, e.uso, lote=em_lote), resultado='resposta_invalida',
                        unidades={**e.uso, 'lote': em_lote})
            return None
        op.concluir(modelos.custo_centavos(modelo, uso, lote=em_lote), resultado=json.dumps(resposta, ensure_ascii=False),
                    unidades={**uso, 'lote': em_lote})
        return resposta


def _maior_repeticao(texto: str, tamanho: int = 60, minimo: int = 4) -> str | None:
    """Trecho de `tamanho` caracteres que mais se repete num texto cortado (laço de geração), se aparecer `minimo`
    vezes ou mais. Só para o diagnóstico no log."""
    from collections import Counter
    passo = max(tamanho // 3, 1)
    cont = Counter(texto[i:i + tamanho] for i in range(0, max(len(texto) - tamanho, 0), passo))
    if not cont:
        return None
    trecho, n = cont.most_common(1)[0]
    return f'{trecho} (x{n})' if n >= minimo else None


def _ja_ditos(atos_anteriores, claims) -> list:
    """Ensinamentos (afirmações atribuídas a casas ou autores) já citados nos atos anteriores, com o bloco aproximado."""
    vistos, saida, n = set(), [], 0
    for bl in atos_anteriores:
        for b in bl or []:
            n += 1
            for cid in b.get('fontes') or []:
                c = claims.get(cid) or {}
                if cid not in vistos and (atribuir(str(c.get('narrative_use'))) or c.get('status') == 'attested'):
                    vistos.add(cid)
                    saida.append({'afirmacao': cid, 'bloco': n})
    return saida


def _renumerar(atos_blocos):
    blocos, n = [], 0
    for ato, bl in enumerate(atos_blocos, 1):
        for b in bl or []:
            n += 1
            b = dict(b)
            b['ordem'] = n
            b['ato'] = ato
            blocos.append(b)
    return blocos


def _erros_por_ato(erros, blocos, minutos):
    """Leva cada erro ao ato em que ele está; erro de tamanho vai aos atos fora do alvo."""
    por_ato = {a: [] for a in range(1, atos_de(minutos) + 1)}
    ato_de = {b['ordem']: b['ato'] for b in blocos}
    for e in erros:
        if e.get('bloco') in ato_de:
            por_ato[ato_de[e['bloco']]].append(e)
        elif e['regra'] in ('E3', 'E0'):
            for a in por_ato:
                d = palavras([b for b in blocos if b['ato'] == a]) / max(1, palavras_do_ato(minutos, a))
                if d < 0.85 or d > 1.2:
                    por_ato[a].append({**e, 'msg': e['msg'] + f' (este ato está com {d:.0%} do tamanho pedido)'})
        else:
            por_ato[1].append(e)
    return {a: es for a, es in por_ato.items() if es}


def gerar_roteiro(con, episode_id: str, modelo: str = 'claude-sonnet-5-5', minutos: int = 8,
                  chamar=modelos.chamar) -> dict:
    ep = con.execute('SELECT * FROM episodes WHERE episode_id = ?', (episode_id,)).fetchone()
    if ep['state'] != 'PESQUISA':
        raise RuntimeError(f'{episode_id} está em {ep["state"]}; o roteiro sai de PESQUISA')
    try:
        dossie = montar_dossie(con, ep['pauta_id'])
    except SemDossie as e:
        mudar_estado(con, episode_id, 'BLOQUEADO', str(e))
        return {'ok': False, 'estado': 'BLOQUEADO', 'motivo': str(e)}
    padrao = con.execute('SELECT estrutura, abertura FROM topics WHERE pauta_id = ?', (ep['pauta_id'],)).fetchone()
    estrutura = ep['estrutura'] or padrao['estrutura'] or 'Origem'
    abertura = ep['abertura']
    if not abertura:   # teste T3: tipo de gancho menos usado entre os prontos (docs/experimentos.json)
        abertura = experimentos.abertura_do_teste(con, padrao['abertura'] or 'Pergunta', list(ABERTURAS), episode_id)
        con.execute('UPDATE episodes SET abertura = ? WHERE episode_id = ?', (abertura, episode_id))
    claims = carregar_claims(con)
    autores = autores_da_pauta(con, ep['pauta_id'])
    pessoas = pessoas_reais(con, ep['pauta_id'])
    menor = protege_menor(con, ep['pauta_id'])
    versao = con.execute('SELECT COUNT(*) FROM script_versions WHERE episode_id = ?', (episode_id,)).fetchone()[0] + 1
    pre = f'{episode_id}:roteiro:v{versao}'

    licoes, n_atos = licoes_recentes(con, episode_id), atos_de(minutos)
    sistema, usuario = pedido_escaleta(dossie, estrutura, abertura, minutos, licoes)
    escaleta = _chamar(con, f'{pre}:escaleta', modelo, sistema, usuario, 4000 if n_atos == ATOS else 9000, chamar)
    if not escaleta:
        mudar_estado(con, episode_id, 'FALHA', 'escaleta inválida')
        return {'ok': False, 'estado': 'FALHA', 'motivo': 'escaleta inválida'}

    direcao = direcao_arte.decidir(escaleta, n_atos)   # continuísta: tom de luz por ato, sem chamar modelo

    atos, historico, erros_ato = [None] * n_atos, [], {}
    for rodada in range(MAX_RODADAS_REESCRITA + 1):
        alvo_atos = list(range(1, n_atos + 1)) if rodada == 0 else sorted(erros_ato)
        for a in alvo_atos:
            fim_anterior = (atos[a - 2] or [])[-2:] if a > 1 else None
            max_saida = saida_do_ato(minutos, a)
            sistema, usuario = pedido_ato(dossie, escaleta, a, minutos, fim_anterior,
                                          erros_ato.get(a), atos[a - 1] if rodada else None,
                                          ja_ditos=_ja_ditos(atos[:a - 1], claims), licoes=licoes)
            sufixo = f':ato{a}' + (f':r{rodada}' if rodada else '')
            resp = _chamar(con, pre + sufixo, modelo, sistema, usuario, max_saida, chamar)
            atos[a - 1] = (resp or {}).get('blocos') or atos[a - 1] or []
        blocos = continuidade.carimbar(direcao_arte.carimbar(_renumerar(atos), direcao), escaleta)
        avisos_hora = continuidade.corrigir_hora(escaleta, blocos)
        rot = {'episode_id': episode_id, 'pauta_id': dossie['pauta_id'], 'categoria': dossie['categoria'],
               'titulo_de_trabalho': escaleta.get('titulo_de_trabalho'), 'escaleta': escaleta, 'blocos': blocos,
               'direcao_de_arte': direcao,
               'minutos': minutos, 'estrutura': estrutura, 'abertura': abertura,
               **({'serie': dossie['serie']} if dossie.get('serie') else {})}
        def _portoes():
            p = avaliar(rot, claims, autores)
            return p, (checar_estrutura(blocos, minutos) + p['erros']
                       + avaliar_execucao(blocos, pessoas, protege_menor=menor) + continuidade.conferir(escaleta, blocos))
        portao, erros = _portoes()
        if rodada == MAX_RODADAS_REESCRITA and contar_como_versao(blocos, erros):
            portao, erros = _portoes()
        if rodada < MAX_RODADAS_REESCRITA - 1:
            erros = erros + abertura_enrola(blocos)
        historico.append({'rodada': rodada, 'atos_escritos': alvo_atos, 'erros': len(erros),
                          'regras': sorted({e['regra'] for e in erros}), 'palavras': palavras(blocos),
                          **({'hora_corrigida': avisos_hora} if avisos_hora else {})})
        if not erros:
            break
        erros_ato = _erros_por_ato(erros, blocos, minutos)
        if not erros_ato:
            break

    ok = not erros
    rot['descricao_fontes'] = descricao_fontes(con, portao['claims_usadas']) if ok else None
    if ok and tem_suicidio(con, ep['pauta_id']):
        rot['aviso_descricao'] = AVISO_APOIO
    resultado = {'ok': ok, 'erros': erros, 'avisos': portao['avisos'], 'claims_usadas': portao['claims_usadas'],
                 'palavras': palavras(blocos), 'blocos': len(blocos), 'historico': historico}
    script_id = f'{episode_id}-R{versao}'
    prompt_hash = hashlib.sha256(GUIA.read_bytes()).hexdigest()[:16]
    con.execute("""INSERT OR REPLACE INTO script_versions
                   (script_id, episode_id, version, model, prompt_hash, body_json, gate_result, created_at)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (script_id, episode_id, versao, modelo, prompt_hash, json.dumps(rot, ensure_ascii=False),
                 json.dumps(resultado, ensure_ascii=False), agora()))
    con.commit()
    if ok:
        mudar_estado(con, episode_id, 'ROTEIRO', f'{script_id} aprovado no portão de fontes')
        return {'ok': True, 'script_id': script_id, 'historico': historico, 'avisos': portao['avisos']}
    mudar_estado(con, episode_id, 'FALHA', f'roteiro reprovado após {len(historico)} rodadas')
    return {'ok': False, 'estado': 'FALHA', 'script_id': script_id, 'historico': historico, 'ultimos_erros': erros}


def reaproveitar_roteiro(con, episode_id: str, minutos: int, gravar: bool = True) -> dict:
    """Antes de pagar um roteiro novo, confere de novo a última versão reprovada com as regras de hoje. Se uma regra
    foi corrigida depois da reprovação (como o E4 das frases fixas em 23/11), o roteiro já pago é aproveitado.
    Não chama modelo nenhum. Com gravar=False só responde se dá para aproveitar."""
    r = con.execute('SELECT script_id, body_json, gate_result FROM script_versions WHERE episode_id = ? '
                    'ORDER BY version DESC LIMIT 1', (episode_id,)).fetchone()
    if r is None:
        return {'ok': False, 'motivo': 'sem versão anterior'}
    anterior = json.loads(r['gate_result'] or '{}')
    if anterior.get('ok'):
        return {'ok': False, 'motivo': 'a última versão já foi aprovada'}
    rot = json.loads(r['body_json'])
    blocos = rot.get('blocos') or []
    pauta = rot.get('pauta_id')
    min_rot = rot.get('minutos') or minutos
    portao = avaliar(rot, carregar_claims(con), autores_da_pauta(con, pauta))
    esc = rot.get('escaleta') or {}
    continuidade.corrigir_hora(esc, blocos)
    erros = (checar_estrutura(blocos, min_rot) + portao['erros']
             + avaliar_execucao(blocos, pessoas_reais(con, pauta), protege_menor=protege_menor(con, pauta))
             + continuidade.conferir(esc, blocos))
    if contar_como_versao(blocos, erros):
        portao = avaliar(rot, carregar_claims(con), autores_da_pauta(con, pauta))
        erros = (checar_estrutura(blocos, min_rot) + portao['erros']
                 + avaliar_execucao(blocos, pessoas_reais(con, pauta), protege_menor=protege_menor(con, pauta))
                 + continuidade.conferir(esc, blocos))
    if not erros and not gravar:
        return {'ok': True}
    if erros:
        return {'ok': False, 'motivo': 'continua reprovado', 'regras': sorted({e['regra'] for e in erros})}
    rot['descricao_fontes'] = descricao_fontes(con, portao['claims_usadas'])
    if tem_suicidio(con, pauta):
        rot['aviso_descricao'] = AVISO_APOIO
    resultado = dict(anterior, ok=True, erros=[], avisos=portao['avisos'], claims_usadas=portao['claims_usadas'],
                     reaproveitado={'em': agora(), 'regras_antes': sorted({e['regra'] for e in anterior.get('erros') or []})})
    con.execute('UPDATE script_versions SET body_json = ?, gate_result = ? WHERE script_id = ?',
                (json.dumps(rot, ensure_ascii=False), json.dumps(resultado, ensure_ascii=False), r['script_id']))
    con.commit()
    mudar_estado(con, episode_id, 'ROTEIRO', f'{r["script_id"]} reaproveitado: aprovado nas regras atuais')
    return {'ok': True, 'script_id': r['script_id'], 'historico': anterior.get('historico'), 'reaproveitado': True}
