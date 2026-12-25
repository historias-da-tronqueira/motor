"""Folha de contato do vídeo pronto (auditoria S05-16, S07-18): um quadro por cena, tirado do MP4 final, e uma olhada da
visão na sequência inteira. Cada imagem já foi conferida sozinha; aqui aparece o que só se vê em sequência: personagem
que muda de rosto, quadro vazio, cena repetida. Só avisa: não segura o episódio. Custa cerca de 1 centavo."""
import io
import json
import subprocess
from pathlib import Path

from . import modelos, visao
from .livro_caixa import operacao

COLUNAS, LARGURA, ALTURA = 5, 320, 180
SISTEMA = (
    'Você é o continuísta de um canal de histórias ilustradas. A imagem é uma folha de contato: um quadro por cena, na '
    'ordem do vídeo, com o número no canto. Aponte só problema claro entre quadros: o mesmo personagem com outra idade, cor '
    'de pele ou roupa sem motivo na história; quadro vazio, preto ou corrompido; duas cenas praticamente iguais. '
    'Mudança de luz, de ângulo e de lugar é normal. Responda só com JSON: '
    '{"nota": inteiro de 1 a 5 para a continuidade, "problemas": [{"quadros": [números], "o_que": "uma frase"}]}.')


def montar(video, cenas: list, destino) -> Path:
    """cenas: [{'inicio': s, 'fim': s}] da linha do tempo."""
    from PIL import Image, ImageDraw
    linhas = -(-len(cenas) // COLUNAS)
    folha = Image.new('RGB', (COLUNAS * LARGURA, max(1, linhas) * ALTURA))
    for i, c in enumerate(cenas):
        meio = (float(c['inicio']) + float(c['fim'])) / 2
        r = subprocess.run(['ffmpeg', '-v', 'error', '-ss', f'{meio:.2f}', '-i', str(video), '-frames:v', '1', '-vf',
                            f'scale={LARGURA}:{ALTURA}', '-f', 'image2pipe', '-c:v', 'png', '-'], capture_output=True)
        if not r.stdout:
            continue
        q = Image.open(io.BytesIO(r.stdout)).convert('RGB')
        d = ImageDraw.Draw(q)
        d.rectangle((0, 0, 26, 14), fill='black')
        d.text((4, 2), str(i + 1), fill='yellow')
        folha.paste(q, (i % COLUNAS * LARGURA, i // COLUNAS * ALTURA))
    folha.save(destino, quality=88)
    return Path(destino)


def revisar(con, ep: str, video, linha_do_tempo: dict, rot: dict, destino, chamar=modelos.chamar) -> dict:
    folha = montar(video, linha_do_tempo['cenas'], destino)
    pedido = json.dumps({'titulo': rot.get('titulo_de_trabalho'),
                         'personagens': (rot.get('escaleta') or {}).get('personagens'),
                         'cenas': [{'quadro': i, 'o_que_acontece': (b.get('narracao') or '')[:160]}
                                   for i, b in enumerate(rot.get('blocos') or [], 1)]}, ensure_ascii=False)
    estimativa = modelos.custo_centavos(visao.MODELO, {'input_tokens': 7000, 'output_tokens': 700}) + 1
    with operacao(con, f'{ep}:folha:v1', visao.MODELO, estimativa) as op:
        if op.resultado_existente:
            try:
                return json.loads(op.resultado_existente)
            except (TypeError, ValueError):
                return {'nota': None, 'problemas': []}
        try:
            r, uso = chamar(visao.MODELO, SISTEMA, pedido, 700, temperatura=0.0,
                            imagem=[('image/jpeg', folha.read_bytes())])
        except modelos.RespostaInvalida as e:
            r, uso = {}, e.uso
        r = r if isinstance(r, dict) else {}
        problemas = [{'quadros': p.get('quadros'), 'o_que': str(p.get('o_que'))[:200]}
                     for p in (r.get('problemas') or []) if isinstance(p, dict)][:10]
        saida = {'nota': r.get('nota') if isinstance(r.get('nota'), int) else None, 'problemas': problemas}
        op.concluir(modelos.custo_centavos(visao.MODELO, uso or {}), resultado=json.dumps(saida, ensure_ascii=False),
                    unidades=uso or {})
        return saida
