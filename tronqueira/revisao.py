"""Etapa 04: revisão narrativa por um modelo de outra família.

O roteiro é escrito pelo Claude Sonnet; quem revisa é o Gemini Flash-Lite, para o revisor não ter o mesmo gosto
e os mesmos pontos cegos do roteirista. O revisor dá nota de 1 a 5 em seis critérios, aponta problemas bloco a
bloco e diz se a história repete a trama de um episódio anterior. Além disso, o código mede a semelhança de
texto com os roteiros já aprovados (sem custo).

Aprovado: nenhuma nota abaixo de 3, média de pelo menos 3,6, sem repetição de trama e semelhança de texto abaixo
de 25%. Reprovado: os atos com problema voltam ao roteirista com a lista do revisor, passam de novo pelos portões
(estrutura, fontes, execução) e voltam ao revisor. Depois de 2 reescritas reprovadas, a pauta é bloqueada e o
titular recebe o aviso.

O mesmo revisor confere os fatos (auditoria S03-01): o portão de fontes só vê se o ID existe e se a forma oral
está certa, não se o bloco diz o que a afirmação diz. O revisor recebe, em cada bloco, o texto das afirmações
citadas e marca "contradiz" (o bloco diz mais ou diferente do que a afirmação sustenta) ou "sem_fonte" (fato real
ou ensinamento da religião sem afirmação citada; não vale para ficção). Qualquer marca reprova e volta ao
roteirista como erro do bloco. Sem chamada extra: cabe na mesma revisão.

As notas ficam gravadas com o roteiro: no relatório semanal elas são comparadas com a retenção real, e a rubrica
é ajustada se não prever o público.
"""
import hashlib
import json
import re

from . import filmes, modelos
from .estados import mudar_estado
from .execucao import avaliar_execucao, pessoas_reais, protege_menor
from .portao_fontes import FICCAO, autores_da_pauta, avaliar, carregar_claims, descricao_fontes
from .roteiro import (ABERTURA_FIXA, AVISO_APOIO, FECHAMENTO_FIXO, _chamar, _erros_por_ato, _renumerar,
                      checar_estrutura, contar_como_versao, montar_dossie, palavras, palavras_do_ato, saida_do_ato, pedido_ato,
                      atos_de, tem_suicidio)
from .db import agora

REVISOR = 'gemini-3.5-flash-lite'
ROTEIRISTA = 'claude-sonnet-5-5'
CRITERIOS = {
    'gancho': 'o primeiro minuto prende: começa no momento mais forte, deixa uma pergunta no ar e, até o bloco 3, mostra o '
              'que o protagonista quer e quem ou o que está no caminho, sem apresentar a história nem descrever época',
    'clareza': 'quem assiste entende quem é quem, onde e quando, sem se perder; nada de nome solto sem apresentação',
    'conflito': 'há desejo, obstáculo e pelo menos uma virada que muda o rumo; a tensão cresce até o clímax',
    'ritmo': 'cada bloco faz a história andar; sem explicação enciclopédica, repetição ou lista de atributos',
    'desfecho': 'o fim responde à pergunta do gancho e deixa uma imagem ou ideia que fica',
    'voz': 'narrador oral, de contador de causo: frases faladas, concretas, com imagem; nada de tom de aula ou de relatório',
}
NOTA_MINIMA, MEDIA_MINIMA, SEMELHANCA_MAXIMA = 3, 3.6, 0.25
MAX_REESCRITAS = 2
CORRECOES_DE_PORTAO = 2

SISTEMA = (
    'Você é o editor-chefe de um canal de histórias de mistério e de religiões afro-brasileiras no YouTube. '
    'Revise o roteiro com rigor de quem precisa que as pessoas assistam até o fim. Dê nota inteira de 1 a 5 a cada '
    'critério (1 = ruim, 3 = aceitável, 5 = excelente) e aponte só problemas concretos, cada um com o número do bloco, '
    'o que está errado e como corrigir. Não reescreva o roteiro. Fora do campo "fatos", não comente fontes nem '
    'religião. No campo "fatos", confira cada bloco contra as afirmações citadas nele ("afirmacoes"): marque '
    '"contradiz" quando a narração diz algo diferente ou mais específico (data, lugar, nome, número, quem fez o quê) '
    'do que as afirmações sustentam; marque "sem_fonte" quando a narração apresenta como fato real (pessoa, evento, '
    'data) ou como ensinamento da religião algo que nenhuma afirmação citada sustenta. Cena, clima, diálogo, '
    'sentimento e ambientação são livres e não entram. Em ficção, nunca marque "sem_fonte". Se nada estiver errado, '
    'devolva "fatos": []. Compare a trama com os episódios anteriores e diga se ela repete a mesma trama (mesmo conflito, '
    'mesma motivação e mesmo desfecho), não só o mesmo tema. Bloco com "contar_como_versao": true cita um mito que tem '
    'versões diferentes: uma frase curta como "há quem conte assim" ou "nas casas se diz" é obrigatória ali. Não tire '
    'nota nem peça para cortar essa frase; se ela esfriar a cena, peça que fique mais curta e que a ação venha logo '
    'depois. Responda somente com JSON no formato pedido.')
FORMATO = {'notas': {c: 'inteiro de 1 a 5' for c in CRITERIOS},
           'problemas': [{'bloco': 'número do bloco', 'criterio': 'um dos critérios', 'o_que': 'o problema',
                          'como_corrigir': 'a correção, em uma frase'}],
           'fatos': [{'bloco': 'número do bloco', 'tipo': 'contradiz ou sem_fonte', 'o_que': 'o que o bloco afirma de errado',
                      'como_corrigir': 'a correção, em uma frase'}],
           'repete_trama_de': 'episode_id de um episódio anterior com a mesma trama, ou null',
           'trama_coincide': {'conflito': 'true/false', 'motivacao': 'true/false', 'desfecho': 'true/false'},
           'resumo': 'duas frases: o ponto mais forte e o mais fraco'}


def _texto(blocos):
    t = ' '.join(b.get('narracao') or '' for b in blocos)
    t = t.replace(ABERTURA_FIXA, ' ').replace(FECHAMENTO_FIXO, ' ')
    return re.findall(r'\w+', t.lower())


def _telhas(palavras_, n=5):
    return {tuple(palavras_[i:i + n]) for i in range(max(0, len(palavras_) - n + 1))}


def semelhanca(blocos_a, blocos_b) -> float:
    """Jaccard de sequências de 5 palavras (sem as frases fixas de abertura e fechamento)."""
    a, b = _telhas(_texto(blocos_a)), _telhas(_texto(blocos_b))
    return len(a & b) / len(a | b) if a and b else 0.0


POS_REVISAO = {'REVISADO', 'MIDIA', 'RENDER', 'VALIDADO', 'AGENDADO', 'PUBLICADO', 'MONITORADO'}


def anteriores(con, ep, limite=60) -> list:
    """O roteiro aprovado pelo revisor de cada um dos OUTROS episódios do canal (os mais recentes primeiro).

    Ficam de fora as tentativas da mesma pauta e os roteiros que nunca passaram na revisão: em 23/11/2026 o EP-0007
    (Oxum) foi comparado com o EP-0006, a 1ª tentativa reprovada da MESMA história, e o revisor reprovou três versões
    por "cópia de um episódio anterior" que nunca foi publicado."""
    pauta = con.execute('SELECT pauta_id FROM episodes WHERE episode_id = ?', (ep,)).fetchone()['pauta_id']
    out, do_filme = [], filmes.pautas(pauta)
    for r in con.execute("""SELECT s.episode_id, s.body_json, s.gate_result, e.state, e.pauta_id FROM script_versions s
                            JOIN episodes e ON e.episode_id = s.episode_id
                            WHERE s.episode_id != ? AND e.pauta_id != ? ORDER BY s.created_at DESC""", (ep, pauta)):
        if r['pauta_id'] in do_filme:      # o filme reconta de propósito as histórias das pautas que ele junta
            continue
        if r['episode_id'] in {o['episode_id'] for o in out}:
            continue
        gate = json.loads(r['gate_result'] or '{}')
        revisado = (gate.get('revisao') or {}).get('aprovado') if 'revisao' in gate else r['state'] in POS_REVISAO
        if gate.get('ok') and revisado:
            out.append({'episode_id': r['episode_id'], 'rot': json.loads(r['body_json'])})
        if len(out) >= limite:
            break
    return out


def _contestada(bloco, claims) -> bool:
    """O bloco cita afirmação contestada, que o portão de fontes (R3) obriga a contar como versão. Sem este aviso o
    revisor descontava ritmo da frase obrigatória e mandava cortar: a reescrita caía no portão e a pauta travava
    (EP-0038, 26/12/2026)."""
    return any((claims or {}).get(c, {}).get('status') == 'disputed' for c in bloco.get('fontes') or [])


def pedido(rot, prev, claims=None) -> str:
    resumo_prev = [{'episode_id': p['episode_id'], 'titulo': p['rot'].get('titulo_de_trabalho'),
                    'gancho': (p['rot'].get('escaleta') or {}).get('gancho_frio'),
                    'climax': (p['rot'].get('escaleta') or {}).get('climax'),
                    'desfecho': (p['rot'].get('escaleta') or {}).get('desfecho')} for p in prev]
    serie = rot.get('serie')
    nota_serie = ({'serie': f"História {serie['parte']} de {serie['total']} da série \"{serie['nome']}\". O personagem "
                            f"{serie['personagem_fixo']['nome']} volta de propósito e isso não é repetir trama."
                            + (' A trama do episódio tem de se resolver; só o fio da série, em uma frase no último bloco, fica '
                               'aberto, e isso não desconta do desfecho.' if serie.get('deixa_aberto') else '')} if serie else {})
    return json.dumps({'tarefa': 'revisao', **nota_serie, 'criterios': CRITERIOS, 'formato_da_resposta': FORMATO,
                       'roteiro': {'titulo': rot.get('titulo_de_trabalho'), 'categoria': rot.get('categoria'),
                                   'blocos': [{'bloco': b['ordem'], 'ato': b.get('ato'), 'funcao': b.get('funcao'),
                                               'narracao': b.get('narracao'), 'imagem': (b.get('tela') or {}).get('imagem'),
                                               'legenda': (b.get('tela') or {}).get('legenda'),
                                               'afirmacoes': [claims[c]['proposition'] for c in b.get('fontes') or []
                                                              if claims and c in claims],
                                               **({'contar_como_versao': True} if _contestada(b, claims) else {})}
                                              for b in rot['blocos']]},
                       'episodios_anteriores': resumo_prev}, ensure_ascii=False)


TIPOS_FATO = ('contradiz', 'sem_fonte')


def julgar(parecer: dict, sem_max: float, ficcao: bool = False) -> dict:
    # Nota fora de 1..5, booleana ou ilegível vale 0 e reprova (auditoria de 04/12, S04-03): antes, 7 contava como 7
    # e um texto derrubava a produção com ValueError.
    def nota(v):
        if isinstance(v, bool):
            return 0
        try:
            n = float(v)
        except (TypeError, ValueError):
            return 0
        return int(n) if n == int(n) and 1 <= n <= 5 else 0
    notas = {c: nota((parecer.get('notas') or {}).get(c)) for c in CRITERIOS}
    media = sum(notas.values()) / len(notas)
    motivos = [f'{c} com nota {n}' if n else f'{c} sem nota válida' for c, n in notas.items() if n < NOTA_MINIMA]
    if media < MEDIA_MINIMA:
        motivos.append(f'média {media:.1f} abaixo de {MEDIA_MINIMA}')
    # repetir a trama = mesmo conflito, mesma motivação e mesmo desfecho, como diz o SISTEMA (23/11/2026: o revisor
    # marcava "repete o EP-0001" para Oxum e Ogum só por terem orixás e mata em comum). Sem o detalhe, vale o veredito.
    coincide = parecer.get('trama_coincide')
    if parecer.get('repete_trama_de') and (not isinstance(coincide, dict) or
                                           all(str(coincide.get(k)).lower() == 'true' for k in ('conflito', 'motivacao', 'desfecho'))):
        motivos.append(f"repete a trama de {parecer['repete_trama_de']}")
    if sem_max >= SEMELHANCA_MAXIMA:
        motivos.append(f'texto {sem_max:.0%} igual a um roteiro anterior')
    fatos = parecer.get('fatos')
    if not isinstance(fatos, list):        # sem a conferência de fatos não há aprovação (auditoria S03-01)
        motivos.append('conferência de fatos sem resposta válida')
    else:
        for f in fatos_validos(fatos, ficcao):
            motivos.append(f"bloco {f.get('bloco')}: {'contradiz a fonte' if f['tipo'] == 'contradiz' else 'fato sem fonte'}")
    return {'aprovado': not motivos, 'notas': notas, 'media': round(media, 2), 'motivos': motivos}


def fatos_validos(fatos, ficcao: bool) -> list:
    out = []
    for f in fatos or []:
        tipo = str((f or {}).get('tipo') or '').strip().lower() if isinstance(f, dict) else ''
        if tipo not in TIPOS_FATO or (ficcao and tipo == 'sem_fonte'):
            continue
        out.append({**f, 'tipo': tipo})
    return out


def _erros_do_parecer(parecer, julgamento, rot) -> list:
    """Problemas do revisor no formato de erro que o roteirista já entende."""
    ordens = {b['ordem'] for b in rot['blocos']}
    erros = []
    for f in fatos_validos(parecer.get('fatos'), rot.get('categoria') in FICCAO):
        try:
            bloco = int(f.get('bloco'))
        except (TypeError, ValueError):
            bloco = None
        dica = ('diga só o que a afirmação citada sustenta, ou conte como versão' if f['tipo'] == 'contradiz'
                else 'cite a afirmação que sustenta isso, conte como versão ("contam") ou tire o fato')
        erros.append({'bloco': bloco if bloco in ordens else None, 'regra': f"F-{f['tipo']}",
                      'msg': f"{f.get('o_que', '')} Correção: {f.get('como_corrigir') or dica}".strip()})
    for p in parecer.get('problemas') or []:
        try:
            bloco = int(p.get('bloco'))
        except (TypeError, ValueError):
            bloco = None
        erros.append({'bloco': bloco if bloco in ordens else None, 'regra': f"N-{p.get('criterio', 'narrativa')}",
                      'msg': f"{p.get('o_que', '')} Correção: {p.get('como_corrigir', '')}".strip()})
    if not erros:                                  # reprovado sem problema apontado (ex.: trama repetida)
        erros.append({'bloco': None, 'regra': 'N-trama', 'msg': '; '.join(julgamento['motivos']) +
                      '. Mude o conflito, a motivação ou o desfecho para a história não repetir a anterior.'})
    return erros


def revisar(con, ep: str, minutos: int = 8, chamar=modelos.chamar, chamar_revisor=None) -> dict:
    """Revisa o último roteiro aprovado nos portões; reescreve os atos apontados até MAX_REESCRITAS vezes."""
    chamar_revisor = chamar_revisor or (lambda m, s, u, x: chamar(m, s, u, x, temperatura=0.2))
    epi = con.execute('SELECT * FROM episodes WHERE episode_id = ?', (ep,)).fetchone()
    pauta = epi['pauta_id']
    linha = next(r for r in con.execute('SELECT * FROM script_versions WHERE episode_id = ? ORDER BY version DESC', (ep,))
                 if json.loads(r['gate_result'] or '{}').get('ok'))
    rot, versao = json.loads(linha['body_json']), linha['version']
    prev = anteriores(con, ep)
    claims = carregar_claims(con)
    historico = []
    for rodada in range(MAX_REESCRITAS + 1):
        # o pedido entra no id da operação: o mesmo pedido reaproveita o parecer já pago (retomada após queda), mas um
        # pedido diferente (regra corrigida, episódios de comparação diferentes) é uma revisão nova
        texto = pedido(rot, prev, claims)
        marca = hashlib.sha256((REVISOR + SISTEMA + texto).encode()).hexdigest()[:8]   # S04-10: mudou o modelo ou a regra, parecer novo
        parecer = _chamar(con, f'{ep}:revisao:v{versao}:{marca}', REVISOR, SISTEMA, texto, 3000, chamar_revisor) or {}
        sem = max([semelhanca(rot['blocos'], p['rot']['blocos']) for p in prev] or [0.0])
        j = julgar(parecer, sem, rot.get('categoria') in FICCAO)
        j['semelhanca_max'] = round(sem, 3)
        historico.append({'versao': versao, **j})
        _gravar_revisao(con, ep, versao, rot, parecer, j)
        if j['aprovado']:
            mudar_estado(con, ep, 'REVISADO', f"v{versao}: média {j['media']}")
            return {'ok': True, 'versao': versao, 'historico': historico}
        if rodada == MAX_REESCRITAS:
            break
        rot, versao, ok_portoes = _reescrever(con, ep, pauta, rot, versao, minutos, _erros_do_parecer(parecer, j, rot), chamar)
        if not ok_portoes:
            historico.append({'versao': versao, 'aprovado': False, 'motivos': ['a reescrita não passou nos portões']})
            break
    mudar_estado(con, ep, 'BLOQUEADO', f"revisão reprovou {len(historico)} vezes: {historico[-1].get('motivos')}")
    return {'ok': False, 'historico': historico}


def _gravar_revisao(con, ep, versao, rot, parecer, julgamento):
    linha = con.execute('SELECT gate_result FROM script_versions WHERE episode_id = ? AND version = ?', (ep, versao)).fetchone()
    gate = json.loads(linha['gate_result'] or '{}')
    gate['revisao'] = {'parecer': parecer, **julgamento}
    con.execute('UPDATE script_versions SET gate_result = ? WHERE episode_id = ? AND version = ?',
                (json.dumps(gate, ensure_ascii=False), ep, versao))
    con.commit()


def _reescrever(con, ep, pauta, rot, versao, minutos, erros, chamar):
    """Reescreve só os atos com problema e passa de novo pelos três portões. Grava como versão nova."""
    dossie = montar_dossie(con, pauta)
    escaleta = rot.get('escaleta') or {}
    blocos = rot['blocos']
    atos = [[b for b in blocos if b.get('ato') == a] for a in range(1, atos_de(minutos) + 1)]
    por_ato = _erros_por_ato(erros, blocos, minutos)
    nova = versao + 1
    for a, errs in sorted(por_ato.items()):
        fim_anterior = atos[a - 2][-2:] if a > 1 else None
        sistema, usuario = pedido_ato(dossie, escaleta, a, minutos, fim_anterior, errs, atos[a - 1])
        resp = _chamar(con, f'{ep}:roteiro:v{nova}:ato{a}:revisao', ROTEIRISTA, sistema, usuario,
                       saida_do_ato(minutos, a), chamar)
        atos[a - 1] = (resp or {}).get('blocos') or atos[a - 1]
    claims = carregar_claims(con)
    # a reescrita pedida pelo revisor pode quebrar um portão (EP-0004, 15/11/2026: datas sem fonte); antes de
    # desistir, o roteirista corrige só os atos com erro de portão, até CORRECOES_DE_PORTAO vezes
    for correcao in range(CORRECOES_DE_PORTAO + 1):
        novos = _renumerar(atos)
        novo_rot = {**rot, 'blocos': novos}

        def _portoes():
            p = avaliar(novo_rot, claims, autores_da_pauta(con, pauta))
            return p, (checar_estrutura(novos, minutos) + p['erros'] +
                       avaliar_execucao(novos, pessoas_reais(con, pauta), protege_menor=protege_menor(con, pauta)))
        portao, erros_portoes = _portoes()
        if contar_como_versao(novos, erros_portoes):      # conserto sem modelo, antes de pagar outra reescrita
            portao, erros_portoes = _portoes()
        if not erros_portoes or correcao == CORRECOES_DE_PORTAO:
            break
        for a, errs in sorted(_erros_por_ato(erros_portoes, novos, minutos).items()):
            fim_anterior = atos[a - 2][-2:] if a > 1 else None
            sistema, usuario = pedido_ato(dossie, escaleta, a, minutos, fim_anterior, errs,
                                          [b for b in novos if b.get('ato') == a])
            resp = _chamar(con, f'{ep}:roteiro:v{nova}:ato{a}:revisao:c{correcao + 1}', ROTEIRISTA, sistema, usuario,
                           saida_do_ato(minutos, a), chamar)
            atos[a - 1] = (resp or {}).get('blocos') or atos[a - 1]
    ok = not erros_portoes
    if ok:
        novo_rot['descricao_fontes'] = descricao_fontes(con, portao['claims_usadas'])
        if tem_suicidio(con, pauta):
            novo_rot['aviso_descricao'] = AVISO_APOIO
    con.execute("""INSERT OR REPLACE INTO script_versions (script_id, episode_id, version, model, prompt_hash, body_json,
                   gate_result, created_at) VALUES (?,?,?,?,?,?,?,?)""",
                (f'{ep}-R{nova}', ep, nova, ROTEIRISTA, 'revisao', json.dumps(novo_rot, ensure_ascii=False),
                 json.dumps({'ok': ok, 'erros': erros_portoes, 'palavras': palavras(novos), 'origem': 'revisao'},
                            ensure_ascii=False), agora()))
    con.commit()
    return novo_rot, nova, ok
