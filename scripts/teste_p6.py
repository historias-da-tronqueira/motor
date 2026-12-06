"""P6 com o roteiro do piloto (pago, cerca de R$ 0,70): título, descrição com capítulos, tags e as três thumbnails."""
import json
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import embalagem, midia, montagem, render, visao   # noqa: E402
from tronqueira.estado import abrir_producao                        # noqa: E402
from tronqueira.execucao import pessoas_reais, protege_menor        # noqa: E402


def main(pasta_voz, saida):
    saida = Path(saida)
    saida.mkdir(parents=True, exist_ok=True)
    con = abrir_producao(Path(tempfile.mkdtemp()) / 'p.db')
    rot = json.loads((RAIZ / 'docs/piloto/roteiro_I05.json').read_text(encoding='utf-8'))
    pauta = dict(con.execute("SELECT * FROM topics WHERE pauta_id = 'I05'").fetchone())
    r = embalagem.pedir(con, 'T', rot, pauta, protege_menor(con, 'I05'), pessoas_reais(con, 'I05'))
    print('EMBALAGEM', json.dumps(r, ensure_ascii=False, indent=1))
    emb = r['embalagem']
    blocos = [{'ordem': 91 + i, 'narracao': th['cena'], 'tela': {'imagem': th['cena'] + ' ' + embalagem.COMPOSICAO}}
              for i, th in enumerate(emb['thumbnails'])]
    g = midia.gerar_imagens_avulsas(con, 'T', blocos, pauta['tradicao'], saida / 'artes', conferir=visao.conferir)
    print('FALHAS', g['falhas'])
    for i, (b, th) in enumerate(zip(blocos, emb['thumbnails']), 1):
        if b['ordem'] in g['imagens']:
            embalagem.compor_thumbnail(g['imagens'][b['ordem']], th['texto'], embalagem.COR_LINHA.get(pauta['linha']),
                                       saida / f'thumbnail_{i}.jpg')
    auds = {}
    for ato in (1, 2, 3):
        bl = [b for b in rot['blocos'] if b.get('ato') == ato]
        auds.update(midia.dividir_ato(Path(pasta_voz) / f'ato{ato}.wav', bl, Path(pasta_voz)))
    cenas, _ = montagem.cenas_do_roteiro(rot, {b['ordem']: Path('x') for b in rot['blocos']}, auds)
    tl = render.linha_do_tempo(cenas)
    caps = embalagem.capitulos(rot, tl, emb.get('capitulos') or [])
    (saida / 'descricao.txt').write_text(embalagem.descricao(emb, rot, caps), encoding='utf-8')
    (saida / 'legendas.srt').write_text(render.gerar_srt(cenas, tl), encoding='utf-8')
    print('DESCRICAO\n' + (saida / 'descricao.txt').read_text())
    print('CUSTO_CENTAVOS', con.execute('SELECT SUM(cost_cents) FROM operations').fetchone()[0])


if __name__ == '__main__':
    main(*sys.argv[1:3])
