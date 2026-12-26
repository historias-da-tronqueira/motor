"""Guarda o plano dos Shorts nos dados, para a fila do TikTok e do Threads (fila_redes.py) usar o mesmo plano do YouTube.

    guardar_plano.py agenda_shorts.json data/plano_shorts.json

Plano vazio, ilegível ou bem menor que o guardado não substitui o anterior. Sem mudança, só regrava uma vez por dia (a data
mostra que o motor segue vivo), para não criar um commit por hora."""
import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

CAMPOS = ('episodio', 'n', 'arquivo', 'titulo', 'dia', 'hora', 'enviado', 'quarentena')


def main(origem: str, destino: str) -> int:
    try:
        itens = json.loads(Path(origem).read_text(encoding='utf-8'))
    except (OSError, ValueError) as e:
        print(f'plano ilegível: {e}')
        return 1
    cortes = [{k: i[k] for k in CAMPOS if i.get(k) is not None} for i in itens if isinstance(i, dict) and i.get('episodio')]
    alvo = Path(destino)
    try:
        velho = json.loads(alvo.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        velho = {}                 # ainda não existe ou está quebrado: o plano novo entra no lugar
    antes = velho.get('cortes', [])
    if not cortes or len(cortes) < 0.8 * len(antes):
        print(f'plano com {len(cortes)} cortes, o guardado tem {len(antes)}: mantido o guardado')
        return 1
    agora = datetime.now(ZoneInfo('America/Sao_Paulo')).isoformat(timespec='seconds')
    if cortes == antes and str(velho.get('gerado_em'))[:10] == agora[:10]:
        print('plano igual ao guardado')
        return 0
    alvo.write_text(json.dumps({'gerado_em': agora, 'cortes': cortes}, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(f'{len(cortes)} cortes guardados em {destino}')
    return 0


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:3]))
