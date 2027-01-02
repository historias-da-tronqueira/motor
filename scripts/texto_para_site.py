"""Exporta a narração de um episódio publicado para a página dele no site (SEO: o Google lê texto, não vídeo).

Uso: python scripts/texto_para_site.py BANCO EP-0011 [EP-0012 ...] --saida DIR
Grava DIR/<youtube_video_id>.json com {episodio, youtube, titulo, paragrafos}. O site
(historias-da-tronqueira.github.io, ferramentas/gerar_episodios.py) mostra o texto em "A história".

Regras: só o roteiro aprovado que virou vídeo (a última versão com portão ok, a mesma que produzir usa);
só a narração (nada de fontes, notas, imagem ou som); blocos seguidos no mesmo cenário viram um parágrafo.
Episódio sem youtube_video_id no calendário não é exportado (ainda não está no ar).
"""
import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira.convite import so_historia   # noqa: E402


def roteiro_aprovado(con, ep: str) -> dict | None:
    for body, gate in con.execute('SELECT body_json, gate_result FROM script_versions WHERE episode_id = ? '
                                  'ORDER BY version DESC', (ep,)):
        if json.loads(gate or '{}').get('ok'):
            return json.loads(body)
    return None


PALAVRAS_POR_PARAGRAFO = 70
REPETIDA = re.compile(r'\b(\w{2,}) \1\b', re.I)


def paragrafos(rot: dict) -> list[str]:
    """Junta os blocos em parágrafos de leitura: quebra ao mudar de ato ou de cenário, e a cada ~70 palavras."""
    saida, atual, chave = [], [], object()
    for b in sorted(so_historia(rot.get('blocos', [])), key=lambda b: b.get('ordem', 0)):
        texto = REPETIDA.sub(r'\1', ' '.join((b.get('narracao') or '').split()))   # "lá lá" de digitação
        if not texto:
            continue
        c = ((b.get('tela') or {}).get('cenario'), b.get('ato'))
        if atual and (c != chave or sum(len(t.split()) for t in atual) >= PALAVRAS_POR_PARAGRAFO):
            saida.append(' '.join(atual))
            atual = []
        atual.append(texto)
        chave = c
    if atual:
        saida.append(' '.join(atual))
    return saida


def exportar(con, ep: str, calendario: list, saida: Path) -> Path | None:
    item = next((c for c in calendario if c.get('episodio') == ep), {})
    vid = item.get('youtube_video_id')
    rot = roteiro_aprovado(con, ep)
    if not vid or not rot:
        print(f'{ep}: sem vídeo no ar ou sem roteiro aprovado, não exportado', file=sys.stderr)
        return None
    dados = {'episodio': ep, 'youtube': vid, 'titulo': item.get('titulo') or rot.get('titulo_de_trabalho'),
             'paragrafos': paragrafos(rot)}
    arq = saida / f'{vid}.json'
    arq.write_text(json.dumps(dados, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    return arq


def main(argv=None):
    a = argparse.ArgumentParser()
    a.add_argument('banco')
    a.add_argument('episodios', nargs='+')
    a.add_argument('--saida', required=True)
    args = a.parse_args(argv)
    cal = json.loads((RAIZ / 'docs' / 'calendario_lancamento.json').read_text(encoding='utf-8'))
    con = sqlite3.connect(args.banco)
    saida = Path(args.saida)
    saida.mkdir(parents=True, exist_ok=True)
    for ep in args.episodios:
        arq = exportar(con, ep, cal, saida)
        if arq:
            print(arq)


if __name__ == '__main__':
    main()
