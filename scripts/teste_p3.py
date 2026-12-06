"""Teste real (pago, centavos) do revisor narrativo e da conferência por visão, com o roteiro e as imagens do piloto.

- Revisor: dá o parecer sobre docs/piloto/roteiro_I05.json (sem reescrever).
- Visão: confere 6 imagens do piloto e 2 imagens de controle feitas aqui (uma com letreiro escrito, outra que não
  tem nada a ver com a cena), que precisam ser reprovadas.
"""
import json
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import modelos, revisao, visao     # noqa: E402
from tronqueira.db import conectar                 # noqa: E402


def main(pasta_imagens):
    con = conectar(str(Path(tempfile.mkdtemp()) / 't.db'))
    rot = json.loads((RAIZ / 'docs/piloto/roteiro_I05.json').read_text(encoding='utf-8'))
    resp, uso = modelos.chamar(revisao.REVISOR, revisao.SISTEMA, revisao.pedido(rot, []), 3000, temperatura=0.2)
    j = revisao.julgar(resp, 0.0)
    print('REVISOR', json.dumps({'julgamento': j, 'parecer': resp, 'custo_centavos': modelos.custo_centavos(revisao.REVISOR, uso)},
                                ensure_ascii=False, indent=1))
    saida = {}
    blocos = {b['ordem']: b for b in rot['blocos']}
    for ordem in (1, 2, 5, 9, 15, 22):
        r = visao.conferir(con, f'T:visao:b{ordem:02d}', Path(pasta_imagens) / f'b{ordem:02d}.png', blocos[ordem])
        saida[f'b{ordem:02d}'] = r
    tmp = Path(tempfile.mkdtemp())
    base = Image.open(Path(pasta_imagens) / 'b02.png').convert('RGB')
    d = ImageDraw.Draw(base)
    d.text((700, 420), 'HOTEL XANGO 24H', fill=(255, 255, 255), font=ImageFont.load_default(size=90))
    base.save(tmp / 'letreiro.png')
    saida['controle_letreiro'] = visao.conferir(con, 'T:visao:c1', tmp / 'letreiro.png', blocos[2])
    saida['controle_cena_errada'] = visao.conferir(con, 'T:visao:c2', Path(pasta_imagens) / 'b22.png', blocos[1])
    print('VISAO', json.dumps(saida, ensure_ascii=False, indent=1))
    print('CUSTO_VISAO_CENTAVOS', con.execute("SELECT SUM(cost_cents) FROM operations").fetchone()[0])


if __name__ == '__main__':
    main(sys.argv[1])
