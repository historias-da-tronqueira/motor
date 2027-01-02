"""Deixa a sessão do Flow pronta: a ordem do dia, o primeiro quadro de cada clipe e o texto do pedido (01/01/2027).

    fila_flow.py --pasta /home/user/flow [--dia 2027-01-02T15:27] [--limite 15]

Lê data/aberturas.json e data/plano_shorts.json, baixa do release a pintura de cada pedido e grava EP-XXXX_cN.jpg
(1080x1920) e EP-XXXX_cN.txt na pasta. Só lê: não gera, não gasta crédito e não publica.
"""
import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import abertura  # noqa: E402
from tronqueira.config import repo_dados  # noqa: E402


def baixar_pintura(ep: str, bloco: int, destino: Path) -> bool:
    nome = f'imagens__b{bloco:02d}.png'
    r = subprocess.run(['gh', 'api', f'repos/{repo_dados()}/releases/tags/midia-{ep}', '--jq',
                        f'.assets[]|select(.name=="{nome}")|.id'], capture_output=True, text=True)
    if r.returncode or not r.stdout.strip():
        return False
    r = subprocess.run(['gh', 'api', '-H', 'Accept: application/octet-stream',
                        f'repos/{repo_dados()}/releases/assets/{r.stdout.split()[0]}'], capture_output=True)
    if r.returncode or not r.stdout:
        return False
    destino.write_bytes(r.stdout)
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--pasta', required=True)
    ap.add_argument('--dia')
    ap.add_argument('--limite', type=int, default=15)
    a = ap.parse_args()
    agora = datetime.fromisoformat(a.dia) if a.dia else datetime.now(ZoneInfo('America/Sao_Paulo')).replace(tzinfo=None)
    ler = lambda nome: json.loads((RAIZ / 'data' / nome).read_text(encoding='utf-8'))  # noqa: E731
    prontos, fora = abertura.fila(ler('aberturas.json'), ler('plano_shorts.json')['cortes'], agora)
    pasta = Path(a.pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    for i, r in enumerate(prontos[:a.limite]):
        nome = f"{r['episodio']}_c{r['n']}"
        pintura = pasta / f"{r['episodio']}_b{r['bloco']:02d}.png"
        ok = pintura.exists() or baixar_pintura(r['episodio'], r['bloco'], pintura)
        if ok:
            abertura.quadro_inicial(pintura, r['centro_x'], pasta / f'{nome}.jpg')
            (pasta / f'{nome}.txt').write_text(r['prompt'] + '\n', encoding='utf-8')
        print(f"dia {i // 5 + 1} | {nome} | aplicar até {r['prazo'] or 'o corte ser montado'} | "
              f"{'pronto' if ok else 'PINTURA NÃO ENCONTRADA'} | {r.get('atencao', '')}")
    for r, motivo in fora:
        print(f"fora | {r['episodio']}_c{r['n']} | {motivo}")


if __name__ == '__main__':
    main()
