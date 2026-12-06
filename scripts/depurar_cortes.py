"""Mostra a resposta crua do Sonnet ao pedido de cortes (depuração do P7)."""
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import cortes, modelos   # noqa: E402

rot = json.loads((RAIZ / 'docs/piloto/roteiro_I05.json').read_text(encoding='utf-8'))
tl = json.loads((RAIZ / 'docs/piloto/timeline_I05.json').read_text(encoding='utf-8'))
pedido = {'tarefa': 'cortes verticais', 'formato_da_resposta': cortes.FORMATO, 'blocos': cortes.blocos_com_tempo(rot, tl)}
try:
    r, uso = modelos.chamar(cortes.MODELO, cortes.SISTEMA, json.dumps(pedido, ensure_ascii=False), 2000)
    print('RESP', json.dumps(r, ensure_ascii=False)[:3000], uso)
    print('ERROS', cortes.checar(r.get('cortes') or [], rot, tl))
except modelos.RespostaInvalida as e:
    print('INVALIDA', e, e.uso, repr(e.texto)[:3000])
