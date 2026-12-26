"""Produz (ou retoma) um episódio no GitHub Actions.

    python scripts/produzir.py --banco estado/tronqueira.db --pauta E43          # episódio novo
    python scripts/produzir.py --banco estado/tronqueira.db --episodio EP-0003   # retoma

O banco vem da branch `estado` (scripts/estado.sh) e volta para ela no fim, mesmo se der erro. A mídia paga fica
no release `midia-EP-NNNN`. Saída em --saida: relatorio.json e, se validado, a prévia 720p para conferir.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira.estado import abrir_producao, resumo_de_gastos   # noqa: E402
from tronqueira.guarda import GuardaRelease                       # noqa: E402
from tronqueira.producao import cortes_extras, criar_episodio, produzir   # noqa: E402


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--banco', default='estado/tronqueira.db')
    g = a.add_mutually_exclusive_group(required=True)
    g.add_argument('--pauta')
    g.add_argument('--episodio')
    a.add_argument('--minutos', type=int, default=7)
    a.add_argument('--saida', default='producao')
    a.add_argument('--refazer-imagens', default='', help='blocos com imagem reprovada na conferência, ex.: 1,9,11')
    a.add_argument('--desbloquear', default='', help='motivo para tirar o episódio de BLOQUEADO (decisão registrada)')
    a.add_argument('--cortes-extras', action='store_true', help='só os cortes 4 e 5 de um episódio VALIDADO')
    args = a.parse_args()
    if not (args.pauta or '').strip() and not (args.episodio or '').strip():
        # 09/12/2026: o workflow foi disparado com os dois campos vazios e caiu num erro de banco sem explicação
        raise SystemExit('preencha "episodio" (ex.: EP-0013) para retomar, ou "pauta" (ex.: E27) para um episódio novo')
    saida = Path(args.saida)
    saida.mkdir(parents=True, exist_ok=True)
    con = abrir_producao(args.banco)
    ep = args.episodio or criar_episodio(con, args.pauta)
    print('episódio', ep, flush=True)
    if args.desbloquear:
        from tronqueira.estados import mudar_estado
        ev = con.execute("SELECT from_state FROM episode_events WHERE episode_id = ? AND to_state = 'BLOQUEADO' "
                         "ORDER BY id DESC LIMIT 1", (ep,)).fetchone()
        mudar_estado(con, ep, ev['from_state'], f'desbloqueado: {args.desbloquear}')
        print('desbloqueado para', ev['from_state'], flush=True)
    if args.refazer_imagens:
        from tronqueira.estados import mudar_estado
        blocos = [int(x) for x in args.refazer_imagens.split(',') if x.strip()]
        GuardaRelease(ep).apagar([f'{d}/b{b:02d}.png' for d in ('imagens', 'lote') for b in blocos])
        mudar_estado(con, ep, 'MIDIA', f'imagens reprovadas na conferência humana: {blocos}')
        print('refazendo imagens', blocos, flush=True)
    try:
        if args.cortes_extras:
            rel = cortes_extras(con, ep, saida / ep, GuardaRelease(ep))
        else:
            rel = produzir(con, ep, saida / ep, GuardaRelease(ep), minutos=args.minutos)
    except Exception as e:                       # o erro fica no relatório; o banco é gravado do mesmo jeito
        import traceback
        rel = {'episodio': ep, 'erro': f'{type(e).__name__}: {e}', 'pilha': traceback.format_exc()[-2000:]}
    rel['gastos'] = resumo_de_gastos(con)
    con.close()
    (saida / 'relatorio.json').write_text(json.dumps(rel, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(json.dumps(rel, ensure_ascii=False, indent=1, default=str))
    video = saida / ep / 'video_1080p.mp4'
    if rel.get('estado_final') == 'VALIDADO' and video.exists():
        subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', str(video), '-vf', 'scale=-2:720', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
                        '-preset', 'veryfast', '-crf', '26', '-c:a', 'aac', '-b:a', '128k', str(saida / 'previa_720p.mp4')],
                       check=True)
    if rel.get('erro') or rel.get('parou_em'):
        sys.exit(f"parou: {rel.get('erro') or rel.get('parou_em')}")


if __name__ == '__main__':
    main()
