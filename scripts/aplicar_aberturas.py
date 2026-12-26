"""Remonta o Short com a abertura animada (26/12/2026), sem API paga e sem publicar nada.

    aplicar_aberturas.py --banco DB --pasta /tmp/ab [--episodio EP-0034] [--simular]

Lê data/aberturas.json. Para cada clipe aprovado cujo corte ainda não está no YouTube:
- baixa o clipe da branch `aberturas` (EP-XXXX/abertura_N.mp4) e confere o sha256 com o do parecer;
- remonta o corte com o mesmo trecho, título, capa e áudio, trocando só os primeiros segundos da imagem;
- confere com o mesmo portão técnico dos outros cortes e, se passar, troca o arquivo no release midia-<EP>. A versão
  sem clipe fica guardada em cortes/v1/.
Reprovou, faltou arquivo ou o clipe não coube: o release fica como estava e o Short sai como sempre saiu.
Os centros da pintura vêm do estado, já pagos; a chave do Gemini não entra nesta rotina.
"""
import argparse
import json
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / 'scripts'))
from tronqueira import abertura, cortes, midia, montagem, shorts  # noqa: E402
from tronqueira.config import repo_dados  # noqa: E402
from tronqueira.guarda import GuardaRelease  # noqa: E402

RAMO = 'aberturas'
REGISTRO = RAIZ / 'data' / 'aberturas.json'


def baixar_clipe(ep: str, n: int, destino: Path) -> Path | None:
    r = subprocess.run(['gh', 'api', '-H', 'Accept: application/vnd.github.raw',
                        f'repos/{repo_dados()}/contents/{ep}/abertura_{n}.mp4?ref={RAMO}'], capture_output=True)
    if r.returncode or not r.stdout:
        return None
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(r.stdout)
    return destino


def chaves_no_canal(banco) -> set:
    """Shorts que já estão no YouTube, publicados ou agendados: arquivo enviado não se troca."""
    from publicar_shorts import completar_envios, envios_do_canal, ids_conhecidos, separar_envios
    from tronqueira import youtube
    tk = youtube.token_do_canal()
    ocupados, por_chave, _ = separar_envios(completar_envios(tk, envios_do_canal(tk), ids_conhecidos(banco)))
    return set(por_chave) | set(ocupados)


def pendentes(registros: list, no_canal: set, episodio: str = None) -> tuple:
    """(a aplicar, pulados com o motivo). Vale o registro mais novo de cada corte."""
    fazer, pulados = [], []
    for ep, n in sorted({(r['episodio'], r['n']) for r in registros if r.get('estado') == 'aprovado'}):
        r = abertura.do_corte(registros, ep, n)
        if episodio and ep != episodio:
            continue
        motivos = abertura.aprovado(r)
        if shorts.chave_short(ep, n) in no_canal or (r.get('titulo') and shorts.titulo_short(r['titulo']) in no_canal):
            motivos.append('o Short já está no YouTube')
        if motivos:
            pulados.append({'episodio': ep, 'n': n, 'motivo': '; '.join(motivos)})
        else:
            fazer.append(r)
    return fazer, pulados


def centros_pagos(con, ep: str, cenas: list) -> None:
    """Preenche centro_x e centro_y com o que a visão já respondeu na produção. Sem resposta, fica o meio."""
    for c in cenas:
        linha = con.execute("SELECT result_ref FROM operations WHERE op_id = ? AND status = 'ok'",
                            (f"{ep}:assunto:{c['scene_id']}",)).fetchone()
        try:
            d = json.loads(linha[0])
            c['centro_x'], c['centro_y'] = float(d['x']), float(d.get('y', 0.36))
        except (TypeError, ValueError, KeyError):
            continue


def _sem_gastar(*_a, **_k):
    raise RuntimeError('a voz deste ato não está na guarda; esta rotina não gera voz')


def aplicar(con, ep: str, registros: list, pasta: Path, guarda, clipe=baixar_clipe, transcrever=None) -> list:
    pasta = Path(pasta)
    guarda.baixar(pasta)
    arq = pasta / 'cortes' / 'cortes.json'
    lista = json.loads(arq.read_text(encoding='utf-8'))
    rot = json.loads((pasta / 'roteiro.json').read_text(encoding='utf-8'))
    tl = json.loads((pasta / 'video_1080p.timeline.json').read_text(encoding='utf-8'))
    cenas, saida = None, []
    for r in registros:
        n, item = r['n'], {'episodio': ep, 'n': r['n']}
        saida.append(item)
        if not 1 <= n <= len(lista) or not lista[n - 1].get('ok', True):
            item['motivo'] = 'corte não existe no release'
            continue
        atual = lista[n - 1]
        if (atual.get('abertura') or {}).get('sha256') == r['sha256']:
            item.update(ok=True, motivo='já aplicada')
            continue
        video = clipe(ep, n, pasta / 'aberturas' / f'abertura_{n}.mp4')
        motivos = abertura.aprovado(r, video) if video else ['clipe não está na branch aberturas']
        if motivos:
            item['motivo'] = '; '.join(motivos)
            continue
        if cenas is None:
            auds = {}
            for ato in sorted({b.get('ato', 1) for b in rot['blocos']}):
                auds.update(midia.gerar_voz_ato(con, ep, ato, [b for b in rot['blocos'] if b.get('ato', 1) == ato],
                                                pasta / 'voz', post=_sem_gastar, transcrever=transcrever))
            origem = montagem.origem_da_imagem(rot['blocos'])
            imgs = {b['ordem']: pasta / 'imagens' / f"b{origem[b['ordem']]:02d}.png" for b in rot['blocos']}
            cenas, _ = montagem.cenas_do_roteiro(rot, imgs, auds)
            centros_pagos(con, ep, cenas)
        idx = cortes.indices(rot, {'bloco_inicial': atual['blocos'][0], 'bloco_final': atual['blocos'][1],
                                   'capa': atual.get('capa'), 'titulo': atual.get('titulo')})
        idx['abertura'] = {'arquivo': video, 'centro_x': r['centro_x'], 'ate': r.get('ate')}
        novo = pasta / 'aberturas' / atual['arquivo']
        m = cortes.montar(cenas, tl, pasta / 'video_1080p.mp4', idx, novo)
        if not m['ok'] or not m['abertura']['usada']:
            item['motivo'] = '; '.join(m['erros']) or m['abertura'].get('motivo')
            continue
        antigo, v1 = pasta / 'cortes' / atual['arquivo'], pasta / 'cortes' / 'v1' / atual['arquivo']
        enviar = [f"cortes/{atual['arquivo']}", 'cortes/cortes.json']
        if antigo.exists() and not v1.exists():
            v1.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(antigo, v1)
            enviar.insert(0, f"cortes/v1/{atual['arquivo']}")       # a cópia sobe antes da troca
        shutil.copy2(novo, antigo)
        lista[n - 1] = {**atual, **{k: m[k] for k in ('lufs', 'legenda_palavras', 'duracao_s')},
                        'abertura': {'sha256': r['sha256'], 'segundos': m['abertura']['segundos'], 'modelo': r.get('modelo')}}
        arq.write_text(json.dumps(lista, ensure_ascii=False, indent=1), encoding='utf-8')
        guarda.guardar(pasta, enviar)
        item.update(ok=True, segundos=m['abertura']['segundos'])
    return saida


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--banco', required=True)
    a.add_argument('--pasta', required=True)
    a.add_argument('--episodio')
    a.add_argument('--simular', action='store_true', help='só mostra o que seria remontado')
    args = a.parse_args()
    registros = json.loads(REGISTRO.read_text(encoding='utf-8')) if REGISTRO.exists() else []
    fazer, pulados = pendentes(registros, chaves_no_canal(args.banco), args.episodio)
    for p in pulados:
        print('PULADO', p['episodio'], p['n'], p['motivo'])
    if args.simular or not fazer:
        print('A APLICAR', [(r['episodio'], r['n']) for r in fazer])
        return
    con = sqlite3.connect(args.banco)
    con.row_factory = sqlite3.Row
    falhas = 0
    for ep in sorted({r['episodio'] for r in fazer}):
        try:
            feitos = aplicar(con, ep, [r for r in fazer if r['episodio'] == ep], Path(args.pasta) / ep, GuardaRelease(ep))
        except Exception as e:   # noqa: BLE001 — um episódio com defeito não segura os outros
            feitos = [{'episodio': ep, 'n': None, 'motivo': f'{type(e).__name__}: {str(e)[:200]}'}]
        for f in feitos:
            falhas += not f.get('ok')
            print('APLICADA' if f.get('ok') else 'MANTIDO SEM CLIPE', f['episodio'], f['n'], f.get('segundos', ''),
                  f.get('motivo', ''), flush=True)
        shutil.rmtree(Path(args.pasta) / ep, ignore_errors=True)
    sys.exit(1 if falhas else 0)


if __name__ == '__main__':
    main()
