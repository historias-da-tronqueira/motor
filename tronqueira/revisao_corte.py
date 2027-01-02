"""Revisão cega do corte vertical antes de montar (auditoria S08-01, S08-02, S08-03, S08-11, S08-22, S04-07, S18-22).

Quem escolhe o trecho conhece o episódio inteiro e acha que tudo se entende. O revisor vê só o que o espectador do
Short vê: a narração do trecho, o título e a capa. Ele não recebe o roteiro, nem o título do episódio, nem o
motivo da escolha. Responde a perguntas fechadas, e o código decide:
- entende sozinho (quem, onde, o que está em jogo);
- gancho na primeira frase;
- recompensa antes do fim, e não só promessa (S08-11);
- final em virada, revelação ou pergunta;
- título e capa fiéis ao trecho, sem detalhe inventado (S08-22);
- nota de 1 a 5 de quanto um espectador novo veria até o fim.
Corte reprovado não é montado: menos Shorts é melhor que Short fraco (decisão de 28/11/2026). Sem parecer válido
depois de duas tentativas, o corte também não passa: sem parecer não é aprovação.
"""
import json

from .roteiro import _chamar

REVISOR = 'gemini-3.5-flash-lite'
NOTA_MINIMA = 3
SISTEMA = ('Você é um espectador que nunca viu este canal e está rolando vídeos curtos verticais. Vai receber só o '
           'texto narrado de um vídeo de 1 minuto, o título e a capa (texto grande dos 2 primeiros segundos). Julgue '
           'com honestidade, sem imaginar o que veio antes ou depois. Responda só com JSON.')
FORMATO = {
    'entende_sozinho': 'true se dá para entender quem, onde e o que está em jogo só com este trecho',
    'gancho': 'true se a primeira frase prende (perigo, estranheza, conflito ou pergunta) logo de cara',
    'recompensa': 'true se o trecho entrega algo antes de acabar (revelação, virada ou fato novo), e não só promete',
    'final': 'true se termina numa virada, revelação ou pergunta que dá vontade de ver a história inteira',
    'titulo_fiel': 'true se o título promete só o que o trecho mostra',
    'capa_fiel': 'true se a capa não promete o que o trecho não mostra (true se não houver capa)',
    'detalhe_inventado': 'true se o título ou a capa trazem fato, nome ou número que não está no trecho',
    'nota': 'de 1 a 5: quanto um espectador novo assistiria até o fim',
    'motivo': 'uma frase com o principal problema, ou "ok"'}
PERGUNTAS = ('entende_sozinho', 'gancho', 'recompensa', 'final', 'titulo_fiel', 'capa_fiel', 'detalhe_inventado')
NOMES = {'entende_sozinho': 'não se entende sozinho', 'gancho': 'sem gancho na primeira frase',
         'recompensa': 'só promete, não entrega nada antes do fim', 'final': 'não termina em virada nem pergunta',
         'titulo_fiel': 'título promete o que o trecho não mostra', 'capa_fiel': 'capa promete o que o trecho não mostra',
         'detalhe_inventado': 'título ou capa inventam detalhe'}


def pedido(narracao: list, titulo: str, capa) -> str:
    return json.dumps({'tarefa': 'revisar vídeo curto', 'formato_da_resposta': FORMATO,
                       'narracao_do_video': ' '.join(t.strip() for t in narracao if t),
                       'titulo': titulo or '', 'capa': ' / '.join(capa) if isinstance(capa, list) else (capa or '')},
                      ensure_ascii=False)


def normalizar(p):
    """O revisor às vezes responde "true", "false" e "5" como texto (EP-0013, EP-0015 e EP-0016, 09 a 13/12). Antes,
    isso tornava o parecer inválido e o corte saía reprovado como "sem parecer válido", mesmo com nota 5 e tudo true:
    foi assim que o EP-0015 e o EP-0016 ficaram sem nenhum corte. Texto inequívoco vira o valor; o resto fica como veio
    (e continua inválido)."""
    if not isinstance(p, dict):
        return p
    q = dict(p)
    for k in PERGUNTAS:
        v = q.get(k)
        if isinstance(v, str) and v.strip().lower() in ('true', 'false'):
            q[k] = v.strip().lower() == 'true'
    n = q.get('nota')
    if isinstance(n, str):
        try:
            q['nota'] = float(n.strip().replace(',', '.'))
        except ValueError:
            pass
    if isinstance(q.get('nota'), float) and q['nota'].is_integer():
        q['nota'] = int(q['nota'])
    return q


def valido(p) -> bool:
    return (isinstance(p, dict) and all(isinstance(p.get(k), bool) for k in PERGUNTAS)
            and isinstance(p.get('nota'), (int, float)) and not isinstance(p.get('nota'), bool)
            and 1 <= p['nota'] <= 5)


def julgar(p: dict) -> list:
    erros = [NOMES[k] for k in PERGUNTAS[:-1] if p.get(k) is not True]
    if p.get('detalhe_inventado') is True:
        erros.append(NOMES['detalhe_inventado'])
    if p.get('nota', 0) < NOTA_MINIMA:
        erros.append(f"nota {p.get('nota')} (mínimo {NOTA_MINIMA})")
    return erros


def revisar(con, op_base: str, narracao: list, titulo: str, capa, chamar) -> dict:
    """op_base identifica o corte no livro-caixa (ex.: EP-0013:cortes:revisao:b07-b11)."""
    texto = pedido(narracao, titulo, capa)
    parecer = None
    for vez in (1, 2):
        r = normalizar(_chamar(con, op_base + (f':r{vez}' if vez > 1 else ''), REVISOR, SISTEMA, texto, 800, chamar))
        if valido(r):
            parecer = r
            break
    if parecer is None:
        return {'ok': False, 'erros': ['revisão cega sem parecer válido'], 'parecer': None}
    erros = julgar(parecer)
    return {'ok': not erros, 'erros': erros, 'parecer': parecer}


def filtrar(con, ep: str, rot: dict, propostos: list, chamar) -> tuple:
    """Separa os cortes propostos em (aprovados, reprovados com o motivo)."""
    ordens = [b['ordem'] for b in rot['blocos']]
    bons, ruins = [], []
    for c in propostos:
        i, j = ordens.index(int(c['bloco_inicial'])), ordens.index(int(c['bloco_final']))
        narracao = [b.get('narracao') or '' for b in rot['blocos'][i:j + 1]]
        r = revisar(con, f"{ep}:cortes:revisao:b{ordens[i]:02d}-b{ordens[j]:02d}", narracao, c.get('titulo'),
                    c.get('capa'), chamar)
        (bons if r['ok'] else ruins).append({**c, 'revisao': r})
    return bons, ruins
