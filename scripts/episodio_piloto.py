"""Episódio-piloto de ponta a ponta: roteiro → voz → imagens → render → validação.

Uso: python scripts/episodio_piloto.py --pauta I05 --minutos 8 --saida piloto
Saída: video_1080p.mp4, previa_720p.mp4, legendas.srt, roteiro.json, descricao.txt, relatorio.json
Teto do piloto: R$ 8 (o livro-caixa barra antes de passar).
"""
import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / 'scripts'))

from teste_roteiro import preparar_banco                    # noqa: E402
from tronqueira.estados import mudar_estado                 # noqa: E402
from tronqueira.roteiro import gerar_roteiro                # noqa: E402
from tronqueira import livro_caixa, midia, montagem, render  # noqa: E402

TETO_PILOTO_CENTAVOS = 1000


def gasto(con):
    return con.execute('SELECT COALESCE(SUM(cost_cents),0) FROM cost_events').fetchone()[0]


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--pauta', default='I05')
    a.add_argument('--minutos', type=int, default=8)
    a.add_argument('--saida', default='piloto')
    a.add_argument('--roteiro', default='', help='roteiro.json já aprovado (não gera de novo)')
    a.add_argument('--lote', default='', help='nome de um lote de imagens já criado (batches/...)')
    a.add_argument('--imagens', default='lote', choices=['lote', 'avulsa'], help='modo de gerar as imagens')
    a.add_argument('--cancelar', default='', help='lote parado a cancelar antes de começar')
    a.add_argument('--reusar-imagens', default='', help='pasta com bNN.png de uma execução anterior (mesmo roteiro)')
    args = a.parse_args()
    saida = Path(args.saida)
    saida.mkdir(parents=True, exist_ok=True)
    livro_caixa.TETO_VIDEO_CENTAVOS = livro_caixa.TETO_MES_CENTAVOS = TETO_PILOTO_CENTAVOS
    rel = {'pauta': args.pauta, 'etapas': {}}
    with tempfile.TemporaryDirectory() as tmp:
        con = preparar_banco(Path(tmp) / 'piloto.db')
        ep = 'EP-P001'
        con.execute("INSERT INTO episodes (episode_id, pauta_id, state, created_at, updated_at) VALUES (?,?,'PAUTA','t','t')",
                    (ep, args.pauta))
        mudar_estado(con, ep, 'APROVADA', 'piloto')
        mudar_estado(con, ep, 'PESQUISA', 'acervo aceito')

        # 1. roteiro (ou o aprovado de uma execução anterior)
        if args.roteiro:
            rot = json.loads(Path(args.roteiro).read_text(encoding='utf-8'))
            con.execute('INSERT INTO script_versions (script_id, episode_id, version, model, prompt_hash, body_json, gate_result, created_at) '
                        "VALUES ('EP-P001-R1', ?, 1, 'reaproveitado', '-', ?, '{}', 't')", (ep, json.dumps(rot, ensure_ascii=False)))
            mudar_estado(con, ep, 'ROTEIRO', f'roteiro reaproveitado de {args.roteiro}')
            r = {'ok': True, 'script_id': 'EP-P001-R1', 'historico': 'reaproveitado'}
        else:
            r = gerar_roteiro(con, ep, minutos=args.minutos)
        rel['etapas']['roteiro'] = {'ok': r['ok'], 'historico': r.get('historico'), 'gasto_centavos': gasto(con)}
        if not r['ok']:
            rel['erro'] = r.get('ultimos_erros') or r.get('motivo')
            (saida / 'relatorio.json').write_text(json.dumps(rel, ensure_ascii=False, indent=1), encoding='utf-8')
            sys.exit('roteiro reprovado')
        rot = json.loads(con.execute('SELECT body_json FROM script_versions WHERE script_id=?', (r['script_id'],)).fetchone()[0])
        (saida / 'roteiro.json').write_text(json.dumps(rot, ensure_ascii=False, indent=1), encoding='utf-8')
        mudar_estado(con, ep, 'REVISADO', 'piloto: o revisor narrativo ainda não existe')
        mudar_estado(con, ep, 'MIDIA', 'piloto')
        tradicao = con.execute('SELECT tradicao FROM topics WHERE pauta_id=?', (args.pauta,)).fetchone()[0]

        # 2. voz, bloco a bloco
        pasta_voz, auds = saida / 'voz', {}
        pasta_voz.mkdir(exist_ok=True)
        for ato in sorted({b.get('ato', 1) for b in rot['blocos']}):
            auds.update(midia.gerar_voz_ato(con, ep, ato, [b for b in rot['blocos'] if b.get('ato', 1) == ato], pasta_voz))
        rel['etapas']['voz'] = {'blocos': len(auds), 'gasto_acumulado_centavos': gasto(con), 'alinhamento': {}}
        for diag in sorted(pasta_voz.glob('ato*.alinhamento.json')):
            d = json.loads(diag.read_text(encoding='utf-8'))
            rel['etapas']['voz']['alinhamento'][diag.name.split('.')[0]] = {k: d.get(k) for k in ('metodo', 'casadas', 'texto_sobras_inicio', 'sobras')}
            if d.get('sobras_inicio'):
                print(f"AVISO {diag.name}: a voz falou antes do texto: {d.get('texto_sobras_inicio')!r} (cortado fora)", flush=True)

        # 3. imagens (em lote ou avulsas), com refação avulsa do que faltar
        pasta_img = saida / 'imagens'
        if args.cancelar:
            print('cancelando lote parado:', args.cancelar, midia.cancelar_lote(args.cancelar), flush=True)
        if args.reusar_imagens:
            pasta_img.mkdir(parents=True, exist_ok=True)
            imgs_ant = {b['ordem']: Path(args.reusar_imagens) / f"b{b['ordem']:02d}.png" for b in rot['blocos']}
            imgs_ant = {k: v for k, v in imgs_ant.items() if v.exists()}
            lote = {'lote': f'reaproveitadas de {args.reusar_imagens}', 'imagens': imgs_ant,
                    'falhas': [{'bloco': b['ordem']} for b in rot['blocos'] if b['ordem'] not in imgs_ant]}
        elif args.imagens == 'avulsa':
            lote = midia.gerar_imagens_avulsas(con, ep, rot['blocos'], tradicao, pasta_img)
        else:
            lote = midia.gerar_imagens_lote(con, ep, rot['blocos'], tradicao, pasta_img, lote_existente=args.lote or None)
        imgs = dict(lote['imagens'])
        for f in lote['falhas']:
            b = next(x for x in rot['blocos'] if x['ordem'] == f['bloco'])
            for tentativa in (1, 2):
                p = midia.gerar_imagem_avulsa(con, ep, b, tradicao, pasta_img, tentativa)
                if p:
                    imgs[b['ordem']] = p
                    break
        rel['etapas']['imagens'] = {'lote': lote['lote'], 'entregues_no_lote': len(lote['imagens']),
                                    'falhas_no_lote': lote['falhas'], 'faltando': [b['ordem'] for b in rot['blocos'] if b['ordem'] not in imgs],
                                    'gasto_acumulado_centavos': gasto(con)}
        if len(imgs) < len(rot['blocos']):
            (saida / 'relatorio.json').write_text(json.dumps(rel, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
            sys.exit('faltaram imagens')
        mudar_estado(con, ep, 'RENDER', 'mídia completa')

        # 4. render e validação
        cenas, sons_faltando = montagem.cenas_do_roteiro(rot, imgs, auds)
        v = render.renderizar(cenas, str(saida / 'video_1080p.mp4'))
        rel['etapas']['render'] = {k: v.get(k) for k in ('ok', 'erros', 'duracao_s', 'lufs')}
        rel['etapas']['render']['sons_faltando'] = sons_faltando
        if v['ok']:
            mudar_estado(con, ep, 'VALIDADO', 'render validado')
        subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', str(saida / 'video_1080p.mp4'), '-vf', 'scale=-2:720',
                        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-preset', 'veryfast', '-crf', '26', '-c:a', 'aac', '-b:a', '128k',
                        str(saida / 'previa_720p.mp4')], check=True)
        srt = Path(v['srt'])
        if srt.exists():
            srt.replace(saida / 'legendas.srt')

        # 5. descrição do vídeo e relatório de custo
        desc = [rot.get('titulo_de_trabalho') or '', '']
        if rot.get('aviso_descricao'):
            desc += [rot['aviso_descricao'], '']
        desc += [rot.get('descricao_fontes') or '', '', 'Sons: Freesound (CC0).']
        (saida / 'descricao.txt').write_text('\n'.join(desc), encoding='utf-8')
        rel['custo_total_centavos'] = gasto(con)
        rel['custo_por_etapa'] = [dict(r) for r in con.execute(
            "SELECT provider, COUNT(*) AS chamadas, SUM(cost_cents) AS centavos FROM cost_events GROUP BY provider")]
        rel['estado_final'] = con.execute('SELECT state FROM episodes WHERE episode_id=?', (ep,)).fetchone()[0]
        (saida / 'relatorio.json').write_text(json.dumps(rel, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
        print(json.dumps(rel, ensure_ascii=False, indent=1, default=str))


if __name__ == '__main__':
    main()
