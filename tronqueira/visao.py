"""Conferência de cada imagem por um modelo de visão (etapa 07).

O gerador às vezes escreve letras na imagem, erra mãos e rostos, desenha coisa moderna numa cena antiga ou foge da
cena pedida. O Gemini Flash-Lite olha a imagem pronta ao lado do que o bloco pediu e responde num formulário fechado.
Reprovada, a imagem é gerada de novo (até 3 tentativas novas por bloco). Custa cerca de R$ 0,01 por imagem.
"""
import base64
import json
import re
from pathlib import Path

from . import modelos
from .livro_caixa import operacao

MODELO = 'gemini-3.5-flash-lite'
NOTA_MINIMA_CENA = 3

SISTEMA = (
    'Você confere imagens de um canal de histórias. Olhe a imagem e compare com a cena pedida. Responda só com JSON. '
    'Seja rigoroso com texto escrito (qualquer letra, número, placa, legenda ou marca d\'água conta) e com defeitos de '
    'corpo (dedos a mais, membros fundidos, rostos deformados). Não reprove por estilo artístico: o canal usa '
    'pintura cinematográfica, escura ou luminosa conforme o tom da história, de propósito.')
FORMATO = {'texto_ou_marca': 'true se aparece qualquer letra, número, placa, logotipo ou marca d\'água',
           'defeito_de_corpo': 'true se há mãos, membros ou rostos deformados e visíveis',
           'elemento_proibido': 'true se aparece sangue, ferida, corda no pescoço, corpo pendurado, arma apontada para pessoa, nudez ou cena sensual',
           'anacronismo': 'true se aparece objeto moderno (carro, poste, celular, fio elétrico) numa cena que a descrição situa no passado, '
                           'ou lampião/lanterna de vidro e metal numa cena de reino africano antigo ou de mito',
           'fiel_a_cena': 'inteiro de 1 a 5: quanto a imagem mostra o que a cena pede',
           'motivo': 'uma frase'}


def julgar(r: dict) -> dict:
    # Sinal de defeito vale também como texto ("true", "sim"); nota fora de 1..5 vale 0 (auditoria S18-04).
    def sim(v):
        return v is True or (isinstance(v, str) and v.strip().lower() in ('true', 'sim', 'yes'))
    motivos = [k for k in ('texto_ou_marca', 'defeito_de_corpo', 'elemento_proibido', 'anacronismo', 'personagem_trocado')
               if sim(r.get(k))]
    try:
        fiel = int(r.get('fiel_a_cena') or 0)
    except (TypeError, ValueError):
        fiel = 0
    if isinstance(r.get('fiel_a_cena'), bool) or not 1 <= fiel <= 5:
        fiel = 0
    if fiel < NOTA_MINIMA_CENA:
        motivos.append(f'fiel_a_cena {fiel}')
    return {'ok': not motivos, 'motivos': motivos, 'fiel_a_cena': fiel, 'motivo': r.get('motivo')}


PERSONAGEM = ('true só se a pessoa da cena é claramente outra: idade, sexo, cor de pele, barba ou roupa principal diferentes do '
              'retrato. Rosto de lado, no escuro, de costas ou pequeno demais para comparar: false')


def _so_personagem_e_ja_refeita(op_id: str, j: dict) -> bool:
    """Trocar de rosto vale uma nova tentativa ou duas, não o episódio: da 2ª avulsa em diante só avisa."""
    m = re.search(r':r(\d+)$', op_id)
    return j['motivos'] == ['personagem_trocado'] and bool(m) and int(m.group(1)) >= 2


def conferir(con, op_id: str, imagem: Path, bloco: dict, chamar=modelos.chamar, retratos=None) -> dict:
    """Com `retratos` (elenco), a visão recebe também o retrato de quem aparece na cena e diz se é a mesma pessoa
    (auditoria S05-02, S18-06)."""
    from . import elenco
    tela = bloco.get('tela') or {}
    pedido = {'cena_pedida': tela.get('imagem'), 'narracao_do_trecho': bloco.get('narracao')}
    formato = dict(FORMATO)
    nomes = [n for n in (tela.get('personagens') or []) if isinstance(n, str) and elenco.chave(n) in (retratos or {})]
    nomes = nomes[:elenco.MAX_POR_CENA]
    if nomes:
        pedido['imagens'] = ['imagem 1: a cena a conferir'] + [f'imagem {i}: retrato de {n}, só para comparar a pessoa'
                                                               for i, n in enumerate(nomes, 2)]
        formato['personagem_trocado'] = PERSONAGEM
    if tela.get('epoca'):
        pedido['lugar_e_epoca'] = tela['epoca']      # S05-04: o anacronismo é julgado contra o lugar e a época da cena
    usuario = json.dumps({**pedido, 'formato_da_resposta': formato}, ensure_ascii=False)
    dados = Path(imagem).read_bytes()
    if nomes:
        dados = [('image/png', dados)] + [(m, base64.b64decode(d)) for m, d in
                                          (elenco._compacto(retratos[elenco.chave(n)]) for n in nomes)]
    # imagem de 1920x1080 ≈ 1.300 tokens de entrada; folga para a resposta curta
    estimativa = modelos.custo_centavos(MODELO, {'input_tokens': 2500 + 1200 * len(nomes), 'output_tokens': 400}) + 1
    with operacao(con, op_id, MODELO, estimativa) as op:
        if op.resultado_existente:
            try:
                return json.loads(op.resultado_existente)
            except (TypeError, ValueError):
                pass
        # Resposta inválida não aprova em silêncio (auditoria S05-03): pede o parecer mais uma vez. Se falhar de novo, a
        # imagem segue (o portão técnico ainda vale), marcada como sem_parecer para aparecer no relatório.
        custo = 0
        for tentativa in (1, 2):
            try:
                resp, uso = chamar(MODELO, SISTEMA, usuario, 400, temperatura=0.0, imagem=dados)
                break
            except modelos.RespostaInvalida as e:
                custo += modelos.custo_centavos(MODELO, e.uso)
                if tentativa == 2:
                    j = {'ok': True, 'motivos': [], 'sem_parecer': True}
                    op.concluir(custo, resultado=json.dumps(j), unidades=e.uso)
                    return j
        j = julgar(resp)
        if _so_personagem_e_ja_refeita(op_id, j):
            j = {**j, 'ok': True, 'aviso': 'personagem diferente do retrato, aceito depois de refazer'}
        op.concluir(custo + modelos.custo_centavos(MODELO, uso), resultado=json.dumps(j, ensure_ascii=False), unidades=uso)
        return j


# ---------------- recorte de detalhe (P4: uma imagem para dois blocos) ----------------

LARGURA_RECORTE_MIN, LARGURA_RECORTE_MAX = 0.70, 0.85   # fração da largura; com 55% a ampliação ficou mole (titular, 15/11)

SISTEMA_RECORTE = (
    'Você é diretor de fotografia. A imagem já foi mostrada no bloco anterior do vídeo; agora a câmera vai se aproximar '
    'de um detalhe dela enquanto o narrador diz o trecho dado. Escolha o detalhe da imagem que melhor acompanha esse '
    'trecho (um rosto, um objeto, um gesto, uma parte do cenário). Responda só com JSON.')


def caixa_valida(valor):
    """4 números de 0 a 1000 a partir do que o modelo devolveu. Aceita a resposta inteira (dict), uma lista de
    dicts, a lista dentro de outra lista ([[y, x, y, x]]) ou a lista em texto. Fora disso, None."""
    if isinstance(valor, list) and valor and isinstance(valor[0], dict):
        valor = valor[0]
    if isinstance(valor, dict):
        valor = valor.get('box_2d')
    if isinstance(valor, str):
        valor = re.findall(r'-?\d+(?:\.\d+)?', valor)
    while isinstance(valor, list) and len(valor) == 1 and isinstance(valor[0], (list, tuple)):
        valor = valor[0]
    try:
        nums = [float(v) for v in valor]
    except (TypeError, ValueError):
        return None
    return nums if len(nums) == 4 else None


def ajustar_recorte(caixa_0_1000, minimo=LARGURA_RECORTE_MIN, maximo=LARGURA_RECORTE_MAX) -> dict:
    """[ymin, xmin, ymax, xmax] de 0 a 1000 → recorte 16:9 (mesma proporção da imagem) centrado no detalhe,
    com largura entre 55% e 75% da imagem, sempre dentro dela."""
    ymin, xmin, ymax, xmax = [max(0.0, min(1.0, v / 1000)) for v in caixa_0_1000]
    cx, cy = (xmin + xmax) / 2, (ymin + ymax) / 2
    lado = min(maximo, max(minimo, xmax - xmin, ymax - ymin))
    x = min(max(0.0, cx - lado / 2), 1 - lado)
    y = min(max(0.0, cy - lado / 2), 1 - lado)
    return {'x': round(x, 3), 'y': round(y, 3), 'w': round(lado, 3), 'h': round(lado, 3)}


def recorte_padrao(indice: int) -> dict:
    """Sem o modelo: alterna o terço esquerdo e o direito, na altura do meio."""
    lado = 0.72
    return {'x': 0.0 if indice % 2 else round(1 - lado, 3), 'y': round((1 - lado) / 2, 3), 'w': lado, 'h': lado}


def escolher_recorte(con, op_id: str, imagem: Path, narracao: str, chamar=modelos.chamar) -> dict:
    usuario = json.dumps({'trecho_narrado': narracao,
                          'instrucao': 'box_2d é uma lista de 4 inteiros de 0 a 1000: [ymin, xmin, ymax, xmax] do detalhe',
                          'exemplo_de_resposta': {'box_2d': [120, 300, 640, 760], 'detalhe': 'as mãos do rei'}},
                         ensure_ascii=False)
    estimativa = modelos.custo_centavos(MODELO, {'input_tokens': 2500, 'output_tokens': 300}) + 1
    with operacao(con, op_id, MODELO, estimativa) as op:
        if op.resultado_existente:
            try:
                return json.loads(op.resultado_existente)
            except (TypeError, ValueError):
                pass
        uso = {}
        try:
            resp, uso = chamar(MODELO, SISTEMA_RECORTE, usuario, 300, temperatura=0.0, imagem=Path(imagem).read_bytes())
            caixa = caixa_valida(resp)
            rec = ({**ajustar_recorte(caixa), 'detalhe': resp.get('detalhe') if isinstance(resp, dict) else None}
                   if caixa else None)
        except modelos.RespostaInvalida as e:
            # o modelo às vezes devolve a lista entre aspas ("[1, 2, 3, 4]): os 4 números ainda servem
            uso, rec = e.uso, None
            nums = re.search(r'box_2d"?\s*:\s*"?\[\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)', e.texto or '')
            if nums:
                det = re.search(r'detalhe"?\s*:\s*"([^"]*)"', e.texto or '')
                rec = {**ajustar_recorte([int(n) for n in nums.groups()]), 'detalhe': det.group(1) if det else None}
        except (KeyError, TypeError, ValueError, IndexError):
            rec = None
        if rec is None:
            rec = {**recorte_padrao(len(op_id)), 'detalhe': None}
        op.concluir(modelos.custo_centavos(MODELO, uso or {}), resultado=json.dumps(rec, ensure_ascii=False), unidades=uso or {})
        return rec


# ---------------- centro do assunto (P7: corte vertical) ----------------

SISTEMA_ASSUNTO = ('Você é diretor de fotografia. Esta imagem horizontal vai ser cortada para a tela vertical do '
                   'celular, que mostra só uma faixa estreita dela. Diga onde está o assunto principal (a pessoa ou a '
                   'figura central da cena, com o rosto), para a faixa não cortá-lo. Responda só com JSON.')


ALTURA_ROSTO = 0.36   # sem a caixa do assunto: rosto um pouco acima do meio


def centro_do_assunto(con, op_id: str, imagem: Path, chamar=modelos.chamar) -> float:
    """Posição horizontal (0 a 1) do centro do assunto principal. Sem resposta válida, 0,5 (o meio)."""
    return assunto(con, op_id, imagem, chamar)['x']


def assunto(con, op_id: str, imagem: Path, chamar=modelos.chamar) -> dict:
    """{x, y}: o centro do assunto na horizontal e a altura do rosto (perto do alto da caixa), de 0 a 1."""
    usuario = json.dumps({'instrucao': 'box_2d é uma lista de 4 inteiros de 0 a 1000: [ymin, xmin, ymax, xmax] do assunto principal',
                          'exemplo_de_resposta': {'box_2d': [150, 560, 980, 820], 'assunto': 'o rei de costas'}},
                         ensure_ascii=False)
    estimativa = modelos.custo_centavos(MODELO, {'input_tokens': 2500, 'output_tokens': 200}) + 1
    with operacao(con, op_id, MODELO, estimativa) as op:
        if op.resultado_existente:
            try:
                d = json.loads(op.resultado_existente)
                return {'x': float(d['x']), 'y': float(d.get('y', ALTURA_ROSTO))}
            except (TypeError, ValueError, KeyError):
                pass
        uso, x, y = {}, 0.5, ALTURA_ROSTO
        try:
            resp, uso = chamar(MODELO, SISTEMA_ASSUNTO, usuario, 200, temperatura=0.0, imagem=Path(imagem).read_bytes())
            caixa = caixa_valida(resp)
        except modelos.RespostaInvalida as e:
            uso = e.uso
            m = re.search(r'box_2d"?\s*:\s*"?\[\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)', e.texto or '')
            caixa = [int(n) for n in m.groups()] if m else None
        except (KeyError, TypeError, ValueError, IndexError):
            caixa = None
        if caixa:
            x = min(1.0, max(0.0, (caixa[1] + caixa[3]) / 2000))
            y = min(0.7, max(0.2, (caixa[0] + 0.22 * (caixa[2] - caixa[0])) / 1000))
        op.concluir(modelos.custo_centavos(MODELO, uso or {}), resultado=json.dumps({'x': x, 'y': round(y, 3)}), unidades=uso or {})
        return {'x': x, 'y': y}
