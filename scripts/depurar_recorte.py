"""Mostra a resposta crua do modelo de visão ao pedido de recorte (depuração do P4)."""
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import modelos, visao   # noqa: E402

usuario = json.dumps({'trecho_narrado': 'O rei olhou para o céu e ergueu as mãos.',
                      'formato_da_resposta': {'box_2d': '[ymin, xmin, ymax, xmax] do detalhe, de 0 a 1000',
                                              'detalhe': 'o que é, em poucas palavras'}}, ensure_ascii=False)
try:
    resp, uso = modelos.chamar(visao.MODELO, visao.SISTEMA_RECORTE, usuario, 300, temperatura=0.0,
                               imagem=Path(sys.argv[1]).read_bytes())
    print('RESP', repr(resp), uso)
except modelos.RespostaInvalida as e:
    print('INVALIDA', e, repr(e.texto))
