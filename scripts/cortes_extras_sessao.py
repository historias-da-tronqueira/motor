"""Cortes extras feitos na sessão do Claude, sem API paga e sem GitHub Actions (autorizado pelo titular em 05/12/2026).

O caminho normal (producao.cortes_extras) pede os trechos ao Sonnet e o centro do assunto à visão do Gemini, num
workflow. Aqui, quem escolhe os trechos é o Claude da sessão, lendo os blocos com tempo, e o enquadramento fica no
centro da pintura. O resto é o mesmo código:
- voz e imagens vêm da guarda (release), sem gerar nada de novo;
- cortes.ajustar e cortes.checar conferem a janela de 61 a 90 s, o começo fora do ritual e a capa;
- não pode sobrepor corte existente nem outro corte novo;
- cortes.montar monta o vertical e roda validar_vertical (faixas, sincronia, decodificação, volume, legenda);
- só o corte aprovado é guardado, e o cortes.json ganha os novos no fim.

Onde fica guardado: o proxy da sessão não deixa enviar arquivo binário para o release (só corpo JSON). Por isso os
cortes novos vão para a branch órfã `cortes-extras` (pasta <EP>/), por git push. A agenda_manual tira de lá a URL
temporária (download_url com token do GitHub), e o publicador do YouTube lê de lá também (19/12/2026).

19/12/2026: a sessão também não baixa o modelo do Whisper (huggingface.co fechado no proxy), e sem ele não há tempo
de palavra para a legenda. O caminho passa a ser: o Claude da sessão escolhe os trechos (listar) e o workflow
cortes_sessao.yml monta no Actions com essas escolhas e grava no release (--guardar release), sem API paga.

    cortes_extras_sessao.py listar --banco DB --episodio EP-0011 --pasta /tmp/cx/EP-0011
    cortes_extras_sessao.py montar --banco DB --episodio EP-0011 --pasta /tmp/cx/EP-0011 --escolhas escolhas.json [--sem-enviar]

escolhas.json: [{"bloco_inicial": 23, "bloco_final": 26, "capa": ["Linha 1", "Linha 2"], "titulo": "...", "por_que": "...",
                 "centros": {"23": 0.65, "24": 0.5}}]   # centros: onde está o assunto em cada pintura, de 0 a 1
"refaz": 2 refaz o corte 2, com o mesmo número (só corte escolhido na sessão e ainda não enviado às redes).
"curto": true na escolha troca a janela para 30 a 45 s (teste de duração T6, 26/12/2026).
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import cortes, midia, montagem  # noqa: E402
from tronqueira.guarda import GuardaRelease  # noqa: E402
from tronqueira.config import repo_dados  # noqa: E402

MAX_POR_EPISODIO = 6   # 3 da produção + até 3 extras (05/12/2026: "cerca de 3 cortes a mais por longo")


def _preparar(banco, ep, pasta: Path):
    con = sqlite3.connect(banco)
    con.row_factory = sqlite3.Row
    estado = con.execute('SELECT state FROM episodes WHERE episode_id = ?', (ep,)).fetchone()
    if not estado or estado['state'] != 'VALIDADO':
        raise SystemExit(f'{ep}: cortes extras só para episódio VALIDADO')
    guarda = GuardaRelease(ep)
    if not (pasta / 'video_1080p.mp4').exists():
        guarda.baixar(pasta)
    rot = json.loads((pasta / 'roteiro.json').read_text(encoding='utf-8'))
    tl = json.loads((pasta / 'video_1080p.timeline.json').read_text(encoding='utf-8'))
    existentes = json.loads((pasta / 'cortes' / 'cortes.json').read_text(encoding='utf-8'))
    do_ramo = cortes_do_ramo(ep)
    if do_ramo and len(do_ramo) > len(existentes):
        existentes = do_ramo          # o cortes.json mais novo é o da branch cortes-extras
    return con, guarda, rot, tl, existentes


def cortes_do_ramo(ep: str):
    import subprocess
    r = subprocess.run(['gh', 'api', '-H', 'Accept: application/vnd.github.raw',
                        f'repos/{repo_dados()}/contents/{ep}/cortes.json?ref={RAMO}'],
                       capture_output=True, text=True)
    return json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip().startswith('[') else None


def _faixas(rot, lista):
    ordens = [b['ordem'] for b in rot['blocos']]
    out = []
    for c in lista:
        try:
            out.append((ordens.index(int(c['blocos'][0] if 'blocos' in c else c['bloco_inicial'])),
                        ordens.index(int(c['blocos'][1] if 'blocos' in c else c['bloco_final']))))
        except (KeyError, ValueError, TypeError, IndexError):
            continue
    return out


def pode_refazer(n, existentes) -> bool:
    return isinstance(n, int) and 1 <= n <= len(existentes) and existentes[n - 1].get('escolhido_por') == 'claude-sessao'


def validar_escolhas(escolhas, existentes, rot, tl) -> tuple:
    """Devolve (aprovadas, recusadas com motivo). Mesmas regras de escolher_extras, com capa obrigatória."""
    ordens = [b['ordem'] for b in rot['blocos']]
    refeitos = {c.get('refaz') for c in escolhas if pode_refazer(c.get('refaz'), existentes)}
    ficam = [e for n, e in enumerate(existentes, 1) if n not in refeitos]
    usados = _faixas(rot, ficam)
    vagas = MAX_POR_EPISODIO - len(ficam)
    boas, ruins = [], []
    for c in escolhas:
        if c.get('refaz') is not None and c['refaz'] not in refeitos:
            ruins.append({**c, 'erros': [f"não dá para refazer o corte {c['refaz']}: só os escolhidos na sessão"]})
            continue
        c = cortes.ajustar(dict(c), rot, tl)
        c['capa'] = cortes.limpar_capa(c.get('capa'))
        erros = [e for e in cortes.checar([c], rot, tl) if 'cortes (são' not in e]
        if not erros:
            i, j = ordens.index(int(c['bloco_inicial'])), ordens.index(int(c['bloco_final']))
            if any(not (j < a or i > b) for a, b in usados):
                erros.append('sobrepõe corte existente ou outro novo')
            elif len(boas) >= vagas:
                erros.append(f'episódio já tem {MAX_POR_EPISODIO} cortes')
            elif not (c.get('titulo') or '').strip() or len(c['titulo']) > 70 or '#' in c['titulo']:
                erros.append('título de 1 a 70 caracteres, sem hashtag')
            else:
                usados.append((i, j))
        (ruins if erros else boas).append({**c, 'erros': erros} if erros else c)
    return boas, ruins


def listar(con, rot, tl, existentes):
    usados = _faixas(rot, existentes)
    print(f"Título: {rot.get('titulo_de_trabalho')}")
    print('Cortes existentes:', [(c.get('blocos'), c.get('capa'), c.get('titulo')) for c in existentes])
    for k, b in enumerate(cortes.blocos_com_tempo(rot, tl)):
        marca = '#' if any(a <= k <= z for a, z in usados) else ' '
        print(f"{marca} b{b['bloco']:>2} {b['inicio_s']:6.1f}-{b['fim_s']:6.1f} ({b['duracao_s']:4.1f}s) "
              f"[{b['funcao']}] {b['narracao']}")


def montar_escolhas(con, guarda, ep, pasta, rot, tl, existentes, escolhas, enviar=True, onde='ramo'):
    boas, ruins = validar_escolhas(escolhas, existentes, rot, tl)
    for r in ruins:
        print('RECUSADO', r.get('bloco_inicial'), r.get('bloco_final'), r['erros'])
    if not boas:
        return []
    pasta_voz, pasta_img = pasta / 'voz', pasta / 'imagens'
    auds = {}
    for ato in sorted({b.get('ato', 1) for b in rot['blocos']}):
        blocos = [b for b in rot['blocos'] if b.get('ato', 1) == ato]
        auds.update(midia.gerar_voz_ato(con, ep, ato, blocos, pasta_voz))   # já paga: só recorta e transcreve
    origem = montagem.origem_da_imagem(rot['blocos'])
    imgs = {b['ordem']: pasta_img / f"b{origem[b['ordem']]:02d}.png" for b in rot['blocos']}
    cenas, _ = montagem.cenas_do_roteiro(rot, imgs, auds)
    feitos, todos, k_novo = [], list(existentes), len(existentes)
    for c in boas:
        if c.get('refaz'):
            k = c['refaz']
        else:
            k = k_novo = k_novo + 1
        idx = cortes.indices(rot, c)
        centros = {str(b): float(v) for b, v in (c.get('centros') or {}).items()}
        for x in range(idx['i'], idx['j'] + 1):
            # enquadramento escolhido olhando a pintura (0 = borda esquerda, 1 = direita); sem indicação, o centro
            cenas[x]['centro_x'] = min(max(centros.get(str(rot['blocos'][x]['ordem']), 0.5), 0.0), 1.0)
        m = cortes.montar(cenas, tl, pasta / 'video_1080p.mp4', idx, pasta / 'cortes' / f'corte_{k}.mp4')
        feitos.append({**m, 'titulo': c['titulo'], 'capa': c['capa'], 'blocos': [c['bloco_inicial'], c['bloco_final']],
                       'extra': True, 'escolhido_por': 'claude-sessao', **({'curto': True} if c.get('curto') is True else {})})
        if c.get('refaz'):
            if m['ok']:               # refeito que reprovou não derruba o que já estava bom
                todos[k - 1] = feitos[-1]
        else:
            todos.append(feitos[-1])
        print('CORTE', k, 'ok' if m['ok'] else 'REPROVADO', m.get('erros'), m.get('lufs'), c['titulo'])
    # só o envio mexe no cortes.json: a prévia não pode virar "existente" na próxima rodada
    arq = pasta / 'cortes' / ('cortes.json' if enviar else 'cortes.previa.json')
    arq.write_text(json.dumps(todos, ensure_ascii=False, indent=1), encoding='utf-8')
    if enviar and onde == 'release':
        guarda.guardar(pasta, [f"cortes/{f['arquivo']}" for f in feitos if f['ok']] + ['cortes/cortes.json'])
        print(f"guardado no release midia-{ep}: {', '.join(f['arquivo'] for f in feitos if f['ok'])}")
    elif enviar:
        guardar_no_ramo(ep, [pasta / 'cortes' / f['arquivo'] for f in feitos if f['ok']] + [arq])
    return feitos


RAMO = 'cortes-extras'


def guardar_no_ramo(ep: str, arquivos: list, ramo: str = RAMO) -> None:
    """Commit dos arquivos em <ep>/ na branch órfã, por git (sem API de upload), e push."""
    import shutil
    import subprocess
    import tempfile
    run = lambda *a, cwd=None: subprocess.run(a, cwd=cwd, check=True, capture_output=True, text=True)   # noqa: E731
    with tempfile.TemporaryDirectory() as tmp:
        wt = Path(tmp) / 'ramo'
        existe = subprocess.run(['git', 'fetch', '-q', 'origin', ramo], cwd=RAIZ, capture_output=True).returncode == 0
        if existe:
            run('git', 'worktree', 'add', '-q', '--detach', str(wt), 'FETCH_HEAD', cwd=RAIZ)
        else:
            run('git', 'worktree', 'add', '-q', '--detach', str(wt), cwd=RAIZ)
            run('git', 'checkout', '-q', '--orphan', ramo, cwd=wt)
            run('git', 'rm', '-rfq', '.', cwd=wt)
        try:
            (wt / ep).mkdir(parents=True, exist_ok=True)
            for a in arquivos:
                shutil.copy2(a, wt / ep / Path(a).name)
            run('git', 'add', ep, cwd=wt)
            nomes = ', '.join(Path(a).name for a in arquivos)
            run('git', 'commit', '-q', '-m', f'{ep}: {nomes}\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\n'
                'Claude-Session: https://claude.ai/code/session_012VEG2tHfWutFo1KnkMYLBN', cwd=wt)
            run('git', 'push', '-q', 'origin', f'HEAD:refs/heads/{ramo}', cwd=wt)
        finally:
            subprocess.run(['git', 'worktree', 'remove', '--force', str(wt)], cwd=RAIZ, capture_output=True)
    print(f'guardado em {ramo}/{ep}: {", ".join(Path(a).name for a in arquivos)}')


def main():
    a = argparse.ArgumentParser()
    a.add_argument('acao', choices=['listar', 'montar'])
    a.add_argument('--banco', required=True)
    a.add_argument('--episodio', required=True)
    a.add_argument('--pasta', required=True)
    a.add_argument('--escolhas')
    a.add_argument('--sem-enviar', action='store_true')
    a.add_argument('--guardar', choices=['ramo', 'release'], default='ramo',
                   help='release: no Actions, que envia binário; ramo: na sessão (branch cortes-extras)')
    args = a.parse_args()
    pasta = Path(args.pasta)
    con, guarda, rot, tl, existentes = _preparar(args.banco, args.episodio, pasta)
    if args.acao == 'listar':
        listar(con, rot, tl, existentes)
        return
    escolhas = json.loads(Path(args.escolhas).read_text(encoding='utf-8'))
    feitos = montar_escolhas(con, guarda, args.episodio, pasta, rot, tl, existentes, escolhas, not args.sem_enviar,
                             args.guardar)
    print(json.dumps([{k: f.get(k) for k in ('arquivo', 'ok', 'titulo', 'blocos', 'erros')} for f in feitos],
                     ensure_ascii=False, indent=1))
    if len(feitos) < len(escolhas) or not all(f['ok'] for f in feitos):
        sys.exit(1)       # escolha recusada ou corte reprovado: a execução fica vermelha para alguém olhar


if __name__ == '__main__':
    main()
