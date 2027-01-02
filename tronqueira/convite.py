"""O narrador pede duas coisas, e só duas: a inscrição, no começo do ato 2, e um comentário, depois da frase final.

02/01/2027: os longos tinham 4.490 views, 22 inscritos e 3 comentários, e nenhum pedia nada. O canal vizinho da mesma idade
que pergunta "na sua casa, como esta história é contada?" tem de 2 a 4 comentários por mil views. O pedido de inscrição fica
no começo do ato 2 porque ali ainda há cerca de 40% do público; no fim, menos de 30%.

As frases são fixas, escolhidas pelo número do episódio, e entram depois de todos os portões: não custam chamada de modelo,
não mudam o que o roteirista escreveu e não passam pela regra R12 (o narrador não conversa com o ouvinte DENTRO da história).
Cada uma é um bloco próprio, que usa a imagem do bloco anterior. Assim os cortes, o site e o livro conseguem deixá-la de fora."""
import copy
import json
import re

from .portao_fontes import FICCAO

FUNCOES = ('convite', 'pergunta')
CONVITES = (
    'Antes de seguir, um pedido de quem conta. Se essas histórias te fazem companhia, se inscreve no canal. '
    'É assim que a próxima chega até você. Agora, de volta.',
    'Chega mais perto. Se você gosta de ouvir história assim, se inscreve no canal, que ainda tem muita gente esperando '
    'para ser contada. E escuta o que veio depois.',
    'Uma pausa curta. Quem se inscreve no canal ajuda a manter essa vela acesa, e não custa nada. Agora escuta, '
    'porque a história ainda não acabou.',
)
PERGUNTAS = (
    'E na sua casa, como contam essa história? Escreve nos comentários. Tem outra vela acesa aqui no canal, esperando você.',
    'Você já tinha ouvido essa história de outro jeito? Conta nos comentários. E fica, que aqui no canal tem outra esperando.',
)
PERGUNTAS_FICCAO = (
    'E você, no lugar de quem viveu isso, teria feito o quê? Conta nos comentários. Tem outra vela acesa aqui no canal, '
    'esperando você.',
    'Você teria aceitado, ou teria ido embora? Conta nos comentários. E fica, que aqui no canal tem outra história esperando.',
)


def da_casa(bloco: dict) -> bool:
    """O bloco é pedido do canal, e não história?"""
    return bloco.get('funcao') in FUNCOES


def so_historia(blocos: list) -> list:
    return [b for b in blocos if not da_casa(b)]


def _bloco(funcao: str, texto: str, vizinho: dict, ato: int) -> dict:
    tela = copy.deepcopy(vizinho.get('tela') or {})
    for k in ('legenda', 'recorte', 'cartao'):
        tela.pop(k, None)
    tela.update(continua=True, movimento='zoom_out')
    ambiente = (vizinho.get('som') or {}).get('ambiente') or 'silencio'
    return {'funcao': funcao, 'narracao': texto, 'tela': tela, 'som': {'ambiente': ambiente, 'efeito': None},
            'fontes': [], 'ato': ato}


def inserir(rot: dict) -> dict:
    """Devolve o roteiro com os dois blocos e a ordem refeita. Roteiro que já os tem, ou de um ato só, volta igual."""
    blocos = rot.get('blocos') or []
    atos = sorted({b.get('ato') or 1 for b in blocos})
    if len(atos) < 2 or any(da_casa(b) for b in blocos):
        return rot
    n = int((re.findall(r'\d+', rot.get('episode_id') or '') or ['0'])[-1])
    perguntas = PERGUNTAS_FICCAO if rot.get('categoria') in FICCAO else PERGUNTAS
    i = next(k for k, b in enumerate(blocos) if (b.get('ato') or 1) == atos[1])
    novos = (blocos[:i] + [_bloco('convite', CONVITES[n % len(CONVITES)], blocos[i - 1], atos[1])] + blocos[i:]
             + [_bloco('pergunta', perguntas[n % len(perguntas)], blocos[-1], atos[-1])])
    return {**rot, 'blocos': [{**b, 'ordem': k} for k, b in enumerate(novos, 1)]}


def aplicar(con, ep: str) -> bool:
    """Grava os pedidos na versão aprovada do roteiro, antes de pagar voz e imagem. Devolve se mudou algo."""
    for r in con.execute('SELECT script_id, body_json, gate_result FROM script_versions WHERE episode_id = ? '
                         'ORDER BY version DESC', (ep,)):
        if not json.loads(r['gate_result'] or '{}').get('ok'):
            continue
        rot = json.loads(r['body_json'])
        novo = inserir(rot)
        if novo is rot:
            return False
        con.execute('UPDATE script_versions SET body_json = ? WHERE script_id = ?',
                    (json.dumps(novo, ensure_ascii=False), r['script_id']))
        con.commit()
        return True
    return False
