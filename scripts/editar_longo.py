"""Retira blocos de um longo pronto e monta o vídeo de novo, sem gerar nada: voz, imagens e localização do assunto são as
já pagas (EP-0035, 26/12/2026: o ato 3 recontava o ato 2).

    editar_longo.py --banco estado/tronqueira.db --episodio EP-0035 --retirar 27-32 --pasta PASTA
                    --capitulos '[[1,"A missão"],[8,"A descida"],[17,"O despertar"]]' [--sem-enviar] [--refazer]

Recusa se o longo já foi para o YouTube, se o roteiro sem os blocos não passa nos portões ou se perde alguma fonte. A
versão anterior dos arquivos trocados fica no release com o prefixo v1__ (o vídeo não: ele se refaz com os ativos).
Os números dos blocos não mudam, para imagens e registros continuarem batendo. Se os blocos já saíram, não faz nada; com
--refazer, monta de novo mesmo assim (ex.: depois de uma correção no corte da voz).
"""
import argparse
import difflib
import json
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import (alinhamento, continuidade, embalagem, licencas, midia, montagem, producao, publicacao,  # noqa: E402
                        render, roteiro)
from tronqueira.livro_caixa import agora  # noqa: E402

TROCADOS = ['roteiro.json', 'embalagem_texto.json', 'metadados.json', 'descricao.txt']


def faixa(texto: str) -> set:
    """'27-32,40' -> {27..32, 40}"""
    out = set()
    for p in texto.split(','):
        a, _, b = p.strip().partition('-')
        out |= set(range(int(a), int(b or a) + 1))
    return out


def sem_blocos(rot: dict, fora: set) -> dict:
    ordens = {b['ordem'] for b in rot['blocos']}
    if not fora <= ordens and fora & ordens:
        raise SystemExit(f'só parte dos blocos existe: {sorted(fora & ordens)}')
    if {rot['blocos'][0]['ordem'], rot['blocos'][-1]['ordem']} & fora:
        raise SystemExit('o gancho e o fechamento não saem')
    return {**rot, 'blocos': [b for b in rot['blocos'] if b['ordem'] not in fora]}


def portoes(con, antes: dict, rot: dict) -> dict:
    """Os mesmos portões do roteiro novo, e nenhuma fonte a menos."""
    pauta, bl = rot['pauta_id'], rot['blocos']
    claims, autores = roteiro.carregar_claims(con), roteiro.autores_da_pauta(con, pauta)
    p = roteiro.avaliar(rot, claims, autores)
    erros = (roteiro.checar_estrutura(bl, rot.get('minutos') or 7) + p['erros'] + continuidade.conferir(rot['escaleta'], bl)
             + roteiro.avaliar_execucao(bl, roteiro.pessoas_reais(con, pauta), protege_menor=roteiro.protege_menor(con, pauta)))
    perdidas = set(roteiro.avaliar(antes, claims, autores)['claims_usadas']) - set(p['claims_usadas'])
    if erros or perdidas:
        raise SystemExit(f'não editado: erros {erros}; fontes perdidas {sorted(perdidas)}')
    return {'ok': True, 'erros': [], 'avisos': p['avisos'], 'claims_usadas': p['claims_usadas'],
            'palavras': roteiro.palavras(bl), 'blocos': len(bl)}


def registrar(con, ep: str, rot: dict, portao: dict, fora: set) -> str:
    """Nova versão do roteiro no banco, se a última ainda não for esta."""
    u = dict(con.execute('SELECT * FROM script_versions WHERE episode_id = ? ORDER BY version DESC LIMIT 1', (ep,)).fetchone())
    if [b['narracao'] for b in json.loads(u['body_json'])['blocos']] == [b['narracao'] for b in rot['blocos']]:
        return u['script_id']
    v = u['version'] + 1
    u.update(script_id=f'{ep}-R{v}', version=v, model='edição sem modelo', created_at=agora(),
             body_json=json.dumps(rot, ensure_ascii=False),
             gate_result=json.dumps({**portao, 'edicao': f'retirados os blocos {sorted(fora)}'}, ensure_ascii=False))
    con.execute(f"INSERT INTO script_versions ({','.join(u)}) VALUES ({','.join('?' * len(u))})", list(u.values()))
    con.commit()
    return u['script_id']


def recortar_voz(antes: dict, rot: dict, pasta: Path) -> dict:
    """{ordem: wav}. O ato que perdeu blocos vira um arquivo só com os trechos que ficaram."""
    fica, auds = {b['ordem'] for b in rot['blocos']}, {}
    for ato in sorted({b['ato'] for b in rot['blocos']}):
        todos = [b for b in antes['blocos'] if b['ato'] == ato]
        meus, wav = [b for b in todos if b['ordem'] in fica], pasta / 'voz' / f'ato{ato}.wav'
        if len(meus) < len(todos):
            tmp = pasta / 'tmp_voz'
            tmp.mkdir(exist_ok=True)
            partes = midia.dividir_ato(shutil.copy(wav, tmp / wav.name) and tmp / wav.name, todos, tmp)
            entradas = [x for b in meus for x in ('-i', str(partes[b['ordem']]))]
            subprocess.run(['ffmpeg', '-y', '-v', 'error', *entradas, '-filter_complex',
                            f'concat=n={len(meus)}:v=0:a=1[a]', '-map', '[a]', str(wav)], check=True)
            shutil.rmtree(tmp)
        auds.update(midia.dividir_ato(wav, meus, pasta / 'voz'))
    return auds


def conferir_video(pasta: Path, rot: dict, fora: list) -> dict:
    """Ouve o vídeo pronto: o texto que ficou está lá e as frases retiradas não estão."""
    n = alinhamento.normalizar
    dito = [x for x in (n(p) for p, _, _ in alinhamento.transcrever(pasta / 'video_1080p.mp4')) if x]
    quer = [x for x in (n(w) for b in rot['blocos'] for w in b['narracao'].split()) if x]
    casadas = sum(m.size for m in difflib.SequenceMatcher(None, quer, dito, autojunk=False).get_matching_blocks()) / len(quer)
    tem = lambda ws, k=5: {tuple(ws[i:i + k]) for i in range(len(ws) - k + 1)}
    fica, sobrou = tem(quer), set()
    for b in fora:
        sobrou |= (tem([x for x in (n(w) for w in b['narracao'].split()) if x]) - fica) & tem(dito)
    return {'casadas': round(casadas, 3), 'retirado_que_ainda_se_ouve': [' '.join(s) for s in sobrou]}


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--banco', required=True)
    a.add_argument('--episodio', required=True)
    a.add_argument('--retirar', required=True)
    a.add_argument('--capitulos', required=True)
    a.add_argument('--pasta', type=Path, required=True)
    a.add_argument('--sem-enviar', action='store_true')
    a.add_argument('--refazer', action='store_true')
    a = a.parse_args()
    ep, fora, pasta = a.episodio, faixa(a.retirar), a.pasta
    cal = json.loads((RAIZ / 'docs' / 'calendario_lancamento.json').read_text(encoding='utf-8'))
    if any(c['episodio'] == ep and c.get('youtube_video_id') for c in cal):
        raise SystemExit(f'{ep} já está no YouTube: trocar o vídeo de lá é outra decisão')
    from tronqueira.guarda import GuardaRelease
    guarda = GuardaRelease(ep)
    pasta.mkdir(parents=True, exist_ok=True)
    guarda.baixar(pasta)
    con = sqlite3.connect(a.banco)
    con.row_factory = sqlite3.Row
    antes = json.loads((pasta / 'roteiro.json').read_text(encoding='utf-8'))
    rot = sem_blocos(antes, fora)
    v1 = pasta / 'v1' / 'roteiro.json'
    retirados = [b for b in (json.loads(v1.read_text(encoding='utf-8')) if v1.exists() else antes)['blocos'] if b['ordem'] in fora]
    if len(rot['blocos']) == len(antes['blocos']) and not a.refazer:
        print(f'{ep}: os blocos já tinham saído; nada a fazer')
        return
    portao = portoes(con, antes, rot)
    (pasta / 'v1').mkdir(exist_ok=True)
    for r in TROCADOS + [f"voz/ato{x}.wav" for x in sorted({b['ato'] for b in antes['blocos'] if b['ordem'] in fora})]:
        if not v1.exists() or r != 'roteiro.json' and not (pasta / 'v1' / r.replace('/', '_')).exists():
            shutil.copy(pasta / r, pasta / 'v1' / r.replace('/', '_'))          # a primeira versão nunca é coberta

    auds = recortar_voz(antes, rot, pasta)
    origem = montagem.origem_da_imagem(rot['blocos'])
    imgs = {o: pasta / 'imagens' / f'b{origem[o]:02d}.png' for o in origem}
    cenas, falta = montagem.cenas_do_roteiro(rot, imgs, auds)
    for c in cenas:                                # só o que já foi localizado; nada de chamar modelo
        r = con.execute("SELECT result_ref FROM operations WHERE op_id = ? AND status = 'ok'", (f"{ep}:assunto:{c['scene_id']}",)).fetchone()
        if r and r[0]:
            p = json.loads(r[0])
            c['centro_x'], c['centro_y'] = p['x'], p.get('y')
    v = render.renderizar(cenas, str(pasta / 'video_1080p.mp4'))
    Path(v['srt']).replace(pasta / 'legendas.srt')
    ouvido = conferir_video(pasta, rot, retirados)
    direitos = licencas.verificar(json.loads(licencas.REGISTRO.read_text(encoding='utf-8')))
    rel = {'episodio': ep, 'render': {k: v[k] for k in ('ok', 'erros', 'duracao_s', 'lufs')}, 'sons_faltando': falta, 'ouvido': ouvido, 'direitos': direitos}
    print(json.dumps(rel, ensure_ascii=False, indent=1), flush=True)
    if not v['ok'] or direitos or falta or ouvido['casadas'] < 0.85 or ouvido['retirado_que_ainda_se_ouve']:
        raise SystemExit('reprovado na conferência: nada foi trocado')

    tl = json.loads((pasta / 'video_1080p.timeline.json').read_text(encoding='utf-8'))
    inicio = {b['ordem']: c['inicio'] for b, c in zip(rot['blocos'], tl['cenas'])}
    caps = [(inicio[o], nome) for o, nome in json.loads(a.capitulos)]
    emb = json.loads((pasta / 'embalagem_texto.json').read_text(encoding='utf-8'))
    emb['roteiro'], emb['embalagem']['capitulos'] = producao._assinatura_roteiro(rot), [n for _, n in caps]
    meta = json.loads((pasta / 'metadados.json').read_text(encoding='utf-8'))
    meta.update(capitulos=caps, descricao=embalagem.descricao(emb['embalagem'], rot, caps, rot.get('categoria')))
    for nome, d in (('roteiro.json', rot), ('embalagem_texto.json', emb), ('metadados.json', meta)):
        (pasta / nome).write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8')
    (pasta / 'descricao.txt').write_text(meta['descricao'], encoding='utf-8')
    publicacao.pacote(pasta)
    if a.sem_enviar:
        print('conferido, sem enviar')
        return
    print('roteiro', registrar(con, ep, rot, portao, fora))
    guarda.guardar(pasta, [f'v1/{p.name}' for p in sorted((pasta / 'v1').iterdir())])
    voz = [f'voz/ato{x}{s}' for x in sorted({b['ato'] for b in rot['blocos']}) for s in ('.wav', '.alinhamento.json')]
    # o roteiro vai por último: se o envio cair no meio, rodar de novo refaz tudo
    guarda.guardar(pasta, ['video_1080p.mp4', 'video_1080p.timeline.json', 'legendas.srt', *TROCADOS[1:], 'PUBLICAR.md', *voz, 'roteiro.json'])
    print(f'{ep}: versão editada no release')


if __name__ == '__main__':
    main()
