"""Produção de um episódio de ponta a ponta, com retomada.

Cada chamada a `produzir` leva o episódio o mais longe que der, a partir do estado em que ele está:

    APROVADA → PESQUISA → ROTEIRO → REVISADO → MIDIA → RENDER → VALIDADO

Se algo falha, o episódio vai para FALHA com o motivo, e a próxima chamada retoma do ponto em que parou.
O que já foi pago (voz, imagens) fica na guarda (release privado do episódio) e nunca é gerado de novo: o
livro-caixa reconhece a operação concluída e a guarda devolve o arquivo.
"""
import functools
import hashlib
import json
import shutil
from pathlib import Path

from . import convite, cortes, direcao_arte, elenco, embalagem, filmes, folha, midia, modelos, revisao_corte, montagem, portao_fontes, publicacao, render, revisao, visao
from .estados import mudar_estado
from .roteiro import gerar_roteiro, reaproveitar_roteiro

MAX_VERSOES_ROTEIRO = 2      # depois de 2 roteiros reprovados, a pauta é bloqueada e o titular recebe o aviso
# Cartão de fonte na tela (28/11/2026, titular: "levantar múltiplos pontos e tomar a decisão"): a variação visual
# escolhida para dezembro. Custo zero, reforça o "contado com fonte" e afasta o vídeo do "slideshow genérico" da política
# de conteúdo inautêntico. Uma mudança só, para o aprendizado conseguir medir. Ver docs/DECISOES.md.
CARTAO_FONTE = True
GRUPO_IMAGENS = 6            # imagens geradas entre um envio e outro para a guarda


def criar_episodio(con, pauta_id: str, motivo: str = 'escolhida para produção') -> str:
    n = con.execute('SELECT COUNT(*) FROM episodes').fetchone()[0] + 1
    ep = f'EP-{n:04d}'
    con.execute("INSERT INTO episodes (episode_id, pauta_id, state, created_at, updated_at) VALUES (?,?,'PAUTA',datetime('now'),datetime('now'))",
                (ep, pauta_id))
    con.commit()
    mudar_estado(con, ep, 'APROVADA', motivo)
    return ep


def _estado(con, ep):
    return con.execute('SELECT state, pauta_id FROM episodes WHERE episode_id = ?', (ep,)).fetchone()


def _anterior_da_falha(con, ep):
    ev = con.execute("SELECT from_state FROM episode_events WHERE episode_id = ? AND to_state = 'FALHA' ORDER BY id DESC LIMIT 1",
                     (ep,)).fetchone()
    return ev['from_state'] if ev else None


def _roteiro_aprovado(con, ep) -> dict:
    for r in con.execute('SELECT body_json, gate_result FROM script_versions WHERE episode_id = ? ORDER BY version DESC', (ep,)):
        if json.loads(r['gate_result'] or '{}').get('ok'):
            return json.loads(r['body_json'])
    raise RuntimeError(f'{ep}: nenhum roteiro aprovado')


def minutos_do_episodio(con, ep, minutos: int) -> int:
    """Duração com que o roteiro já escrito nasceu. Retomar um roteiro de 7 min com o alvo novo de 11 o reprovaria por
    tamanho e pagaria outro."""
    r = con.execute('SELECT body_json FROM script_versions WHERE episode_id = ? ORDER BY version DESC LIMIT 1', (ep,)).fetchone()
    return (json.loads(r[0]).get('minutos') if r else None) or filmes.minutos(_estado(con, ep)[1]) or minutos


def _falha(con, ep, rel, motivo):
    mudar_estado(con, ep, 'FALHA', motivo)
    rel['parou_em'] = motivo
    return rel


MAX_IMAGENS_EMPRESTADAS = 2


def _emprestar_imagens(blocos: list, imgs: dict, faltando: list, pasta_img: Path, guarda, pasta: Path) -> list:
    """Até 2 cenas que a conferência reprovou em todas as tentativas usam um enquadramento fechado da cena aprovada
    mais próxima (a anterior, de preferência), como já acontece com o bloco que continua a cena. Em 14/12/2026 o
    EP-0019 (R$ 6,98) foi perdido por UMA imagem com lampião anacrônico. A primeira imagem do vídeo não é emprestada:
    ela é o gancho. Devolve os blocos cobertos."""
    ordens = [b['ordem'] for b in blocos]
    if not faltando or len(faltando) > MAX_IMAGENS_EMPRESTADAS or ordens[0] in faltando:
        return []
    from PIL import Image
    aprovadas, feitos = dict(imgs), []
    for o in faltando:
        i = ordens.index(o)
        fonte = next((aprovadas[x] for x in reversed(ordens[:i]) if x in aprovadas), None)
        if not fonte:
            return feitos
        destino = pasta_img / f'b{o:02d}.png'
        with Image.open(fonte) as im:
            r = visao.recorte_padrao(o)
            w, h = im.size
            caixa = (int(r['x'] * w), int(r['y'] * h), int((r['x'] + r['w']) * w), int((r['y'] + r['h']) * h))
            im.convert('RGB').crop(caixa).resize((w, h), Image.LANCZOS).save(destino)
        imgs[o] = destino
        guarda.guardar(pasta, [f'imagens/{destino.name}'])
        feitos.append(o)
    return feitos


def _guardar_lote(imagens: dict, pasta: Path, guarda):
    """Vão para lote/, e não para imagens/, porque o que está em imagens/ conta como conferido e não passa mais pela
    visão. A retomada tira daqui e confere."""
    (pasta / 'lote').mkdir(exist_ok=True)
    nomes = []
    for p in imagens.values():
        if p.exists():
            shutil.copy(p, pasta / 'lote' / p.name)
            nomes.append(f'lote/{p.name}')
    if nomes:
        guarda.guardar(pasta, nomes)


def _imagens_em_lote(con, ep, com_imagem, tradicao, pasta_img, guarda, pasta, conferir, extra, retratos=None) -> list:
    """As cenas que ainda não têm imagem vão num lote só, pela metade do preço (mesmo modelo, mesmo pedido). Cada
    imagem entregue passa pela mesma conferência por visão do avulso; a reprovada é apagada e o avulso refaz.
    Se o fornecedor recusar o lote para este modelo, segue tudo pelo avulso, sem custo perdido."""
    faltam = [b for b in com_imagem if not (pasta_img / f"b{b['ordem']:02d}.png").exists()]
    if not faltam or 'post' in extra:      # com um cliente falso (testes), as imagens seguem pelo avulso
        return []
    try:
        r = midia.gerar_imagens_lote(con, ep, faltam, tradicao, pasta_img, espera_max_s=modelos.ESPERA_LOTE_S,
                                     retratos=retratos)
    except modelos.LotePendente:
        raise                              # retomado na próxima execução (o id do lote está anotado)
    except (modelos.ErroNaoCobrado, RuntimeError) as e:   # recusado, expirado ou falhou: o avulso cobre tudo
        return [{'bloco': None, 'motivo': f'lote sem imagens, segue pelo avulso: {e}'[:200]}]
    falhas = list(r['falhas'])
    for b in faltam:
        arq = r['imagens'].get(b['ordem'])
        if not arq or not conferir:
            continue
        try:
            parecer = conferir(con, f"{ep}:visao:b{b['ordem']:02d}:r0", arq, b)
        except Exception:                  # saldo, teto ou rede: o lote já foi pago, então guarda tudo antes de parar
            _guardar_lote(r['imagens'], pasta, guarda)
            raise
        if not parecer.get('ok'):
            arq.unlink(missing_ok=True)
            falhas.append({'bloco': b['ordem'], 'tentativa': 0,
                           'motivo': f"visão reprovou: {parecer.get('motivos')} ({parecer.get('motivo')})"[:200]})
    prontas = [p.name for p in r['imagens'].values() if p.exists()]
    if prontas:
        guarda.guardar(pasta, [f'imagens/{n}' for n in prontas])
    return falhas


def produzir(con, ep: str, pasta: Path, guarda, minutos: int = 7, chamar=None, post=None, transcrever=None,
             chamar_revisor=None, conferir=visao.conferir, recortar=visao.escolher_recorte,
             centrar=visao.assunto) -> dict:
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    rel = {'episodio': ep, 'restaurados_da_guarda': guarda.baixar(pasta), 'etapas': {}}
    extra = {k: v for k, v in (('post', post),) if v}

    estado = _estado(con, ep)['state']
    if estado == 'BLOQUEADO':
        rel['parou_em'] = 'episódio bloqueado: precisa de decisão'
        return rel
    if estado == 'FALHA':
        anterior = _anterior_da_falha(con, ep)
        mudar_estado(con, ep, anterior, 'retomada')
        estado = anterior
    pauta = _estado(con, ep)['pauta_id']
    minutos = minutos_do_episodio(con, ep, minutos)

    # pesquisa: só segue se o acervo tem o veredito da pauta
    if estado == 'APROVADA':
        if not con.execute('SELECT 1 FROM pauta_verdicts WHERE pauta_id = ?', (pauta,)).fetchone():
            mudar_estado(con, ep, 'BLOQUEADO', f'pauta {pauta} ainda sem pesquisa aceita')
            rel['parou_em'] = 'pauta sem pesquisa'
            return rel
        mudar_estado(con, ep, 'PESQUISA', 'acervo aceito')
        estado = 'PESQUISA'

    # roteiro
    if estado == 'PESQUISA':
        r = reaproveitar_roteiro(con, ep, minutos)
        if r['ok']:
            rel['etapas']['roteiro'] = {k: r.get(k) for k in ('ok', 'script_id', 'historico', 'reaproveitado')}
            estado = 'ROTEIRO'
    if estado == 'PESQUISA':
        versoes = con.execute('SELECT COUNT(*) FROM script_versions WHERE episode_id = ?', (ep,)).fetchone()[0]
        if versoes >= MAX_VERSOES_ROTEIRO:
            mudar_estado(con, ep, 'BLOQUEADO', f'{versoes} roteiros reprovados')
            rel['parou_em'] = 'roteiro reprovado demais'
            return rel
        try:
            r = gerar_roteiro(con, ep, minutos=minutos, **({'chamar': chamar} if chamar else {}))
        except modelos.LotePendente as e:      # o lote segue na fila: a próxima execução retoma o mesmo pedido
            rel['parou_em'] = f'lote pendente no roteiro: {e}'
            return rel
        rel['etapas']['roteiro'] = {k: r.get(k) for k in ('ok', 'script_id', 'historico', 'motivo')}
        if not r['ok']:
            rel['parou_em'] = 'roteiro reprovado'
            return rel
        estado = 'ROTEIRO'
    # revisão narrativa por outro modelo; reprovada, os atos voltam ao roteirista (até 2 vezes) e depois a pauta trava
    if estado == 'ROTEIRO':
        kw = {k: v for k, v in (('chamar', chamar), ('chamar_revisor', chamar_revisor)) if v}
        try:
            r = revisao.revisar(con, ep, minutos=minutos, **kw)
        except modelos.LotePendente as e:
            rel['parou_em'] = f'lote pendente na revisão: {e}'
            return rel
        rel['etapas']['revisao'] = r['historico']
        if not r['ok']:
            rel['parou_em'] = 'revisão narrativa reprovou'
            return rel
        estado = 'REVISADO'
    # só antes da primeira voz paga: em MIDIA ou depois, mexer na ordem dos blocos perderia o que já foi pago
    if estado == 'REVISADO':
        rel['etapas']['convite'] = convite.aplicar(con, ep)
    rot = _roteiro_aprovado(con, ep)
    (pasta / 'roteiro.json').write_text(json.dumps(rot, ensure_ascii=False, indent=1), encoding='utf-8')
    guarda.guardar(pasta, ['roteiro.json'])
    # texto da embalagem (título, textos e cenas das thumbnails) antes de pagar voz e imagens: se o portão reprovar,
    # o episódio para aqui e não depois do render (EP-0013, 04/12/2026). PROD-OPT-01, 01.7a.
    if estado in ('REVISADO', 'MIDIA'):
        try:
            r = _texto_da_embalagem(con, ep, pauta, rot, pasta, guarda, chamar)
        except (midia.CotaEsgotada, midia.SaldoFornecedorEsgotado, midia.TetoAtingido, midia.OperacaoIncerta,
                modelos.LotePendente) as e:
            return _falha(con, ep, rel, f'{type(e).__name__}: {e}')
        rel['etapas']['embalagem_texto'] = {k: r.get(k) for k in ('ok', 'erros', 'avisos', 'reaproveitado')}
        if not r['ok']:
            return _falha(con, ep, rel, f"embalagem (texto): {r.get('erros')}")
    if estado == 'REVISADO':
        mudar_estado(con, ep, 'MIDIA', 'roteiro revisado')
        estado = 'MIDIA'

    tradicao = con.execute('SELECT tradicao FROM topics WHERE pauta_id = ?', (pauta,)).fetchone()[0]
    # episódio pronto cujos cortes ficaram para trás (ex.: teto atingido no meio, EP-0004): refaz só os cortes,
    # com voz e imagens da guarda (operações já pagas) e sem novo render
    so_cortes = (estado == 'VALIDADO' and (pasta / 'video_1080p.mp4').exists()
                 and (pasta / 'video_1080p.timeline.json').exists() and _sem_cortes(pasta))
    if estado in ('MIDIA', 'RENDER') or so_cortes:
        pasta_voz, pasta_img = pasta / 'voz', pasta / 'imagens'
        try:
            # voz: um pedido por ato; cada ato vai para a guarda assim que fica pronto. Em RENDER ela só é recortada
            # de novo (o arquivo do ato veio da guarda e a operação já está paga).
            auds = {}
            for ato in sorted({b.get('ato', 1) for b in rot['blocos']}):
                blocos = [b for b in rot['blocos'] if b.get('ato', 1) == ato]
                auds.update(midia.gerar_voz_ato(con, ep, ato, blocos, pasta_voz, transcrever=transcrever, **extra))
                guarda.guardar(pasta, [f'voz/ato{ato}.wav', f'voz/ato{ato}.alinhamento.json'])
            rel['etapas']['voz'] = {'blocos': len(auds), 'alinhamento': _diagnosticos(pasta_voz)}

            imgs, falhas = {}, []
            origem = montagem.origem_da_imagem(rot['blocos'])
            com_imagem = [b for b in rot['blocos'] if origem[b['ordem']] == b['ordem']]
            if estado == 'MIDIA':
                retratos = None
                if elenco.ATIVO and elenco.elenco(rot):      # S05-01: um retrato por personagem antes das cenas
                    try:
                        retratos = elenco.gerar_retratos(con, ep, rot, tradicao, pasta / 'elenco', **extra)
                        guarda.guardar(pasta, [f'elenco/{a.name}' for a in retratos.values()])
                    except Exception as e:   # noqa: BLE001  (sem retrato o episódio segue, só com a aparência em texto)
                        retratos = None
                        rel['etapas']['elenco'] = {'erro': str(e)[:200]}
                conferir_cena = (functools.partial(conferir, retratos=retratos)
                                 if retratos and conferir is visao.conferir else conferir)
                if modelos.lote_ativo():      # 13/12: os retratos vão no lote também (reduzidos), sem perder o desconto
                    falhas += _imagens_em_lote(con, ep, com_imagem, tradicao, pasta_img, guarda, pasta, conferir_cena,
                                               extra, retratos=retratos)
                for i in range(0, len(com_imagem), GRUPO_IMAGENS):   # o que o lote não entregou ou a visão reprovou
                    grupo = com_imagem[i:i + GRUPO_IMAGENS]
                    r = midia.gerar_imagens_avulsas(con, ep, grupo, tradicao, pasta_img, conferir=conferir_cena,
                                                    retratos=retratos, **extra)
                    imgs.update(r['imagens'])
                    falhas += r['falhas']
                    guarda.guardar(pasta, [f'imagens/{p.name}' for p in r['imagens'].values()])
                faltando = [b['ordem'] for b in com_imagem if b['ordem'] not in imgs]
                rel['etapas']['imagens'] = {'prontas': len(imgs), 'faltando': faltando,
                                            'reprovadas': [f for f in falhas if 'visão' in f.get('motivo', '')]}
                # só a cena que a visão reprovou; a que o fornecedor não entregou espera a retomada
                reprovados = {f['bloco'] for f in falhas if 'visão' in f.get('motivo', '')}
                emprestadas = (_emprestar_imagens(com_imagem, imgs, faltando, pasta_img, guarda, pasta)
                               if set(faltando) <= reprovados else [])
                if emprestadas:
                    rel['etapas']['imagens']['emprestadas'] = emprestadas
                    faltando = [o for o in faltando if o not in emprestadas]
                if faltando:
                    return _falha(con, ep, rel, f'faltaram imagens: {faltando}')
                mudar_estado(con, ep, 'RENDER', 'mídia completa')
                estado = 'RENDER'
            else:
                imgs = {b['ordem']: pasta_img / f"b{b['ordem']:02d}.png" for b in com_imagem}
            # blocos que continuam a cena: o detalhe a enquadrar sai da imagem e da narração (fica no livro-caixa, de graça
            # na retomada)
            for b in rot['blocos']:
                if origem[b['ordem']] != b['ordem']:
                    b.setdefault('tela', {})['recorte'] = (
                        recortar(con, f"{ep}:recorte:b{b['ordem']:02d}", imgs[origem[b['ordem']]], b['narracao'])
                        if recortar else visao.recorte_padrao(b['ordem']))
            rel['etapas']['imagens_reaproveitadas'] = sum(1 for o, d in origem.items() if o != d)
        except (midia.CotaEsgotada, midia.SaldoFornecedorEsgotado, midia.TetoAtingido, midia.OperacaoIncerta,
                modelos.LotePendente) as e:
            return _falha(con, ep, rel, f'{type(e).__name__}: {e}')

        if estado == 'RENDER':
            if CARTAO_FONTE:
                rel['etapas']['cartoes_fonte'] = montagem.marcar_cartoes(
                    rot, lambda ids: portao_fontes.fonte_curta(con, ids))
            cenas, sons_faltando = montagem.cenas_do_roteiro(rot, imgs, auds)
            rel['etapas']['cenas_localizadas'] = _localizar_todas(con, ep, cenas, centrar)
            v = render.renderizar(cenas, str(pasta / 'video_1080p.mp4'))
            rel['etapas']['render'] = {**{k: v.get(k) for k in ('ok', 'erros', 'duracao_s', 'lufs')}, 'sons_faltando': sons_faltando}
            if not v['ok']:
                return _falha(con, ep, rel, f"render reprovado: {v['erros']}")
            Path(v['srt']).replace(pasta / 'legendas.srt')
            guarda.guardar(pasta, ['video_1080p.mp4', 'legendas.srt', 'video_1080p.timeline.json'])
            try:      # continuidade do vídeo pronto: só avisa (S05-16, S07-18)
                tl = json.loads((pasta / 'video_1080p.timeline.json').read_text(encoding='utf-8'))
                rel['etapas']['folha'] = folha.revisar(con, ep, pasta / 'video_1080p.mp4', tl, rot, pasta / 'folha.jpg')
                guarda.guardar(pasta, ['folha.jpg'])
            except Exception as e:   # noqa: BLE001
                rel['etapas']['folha'] = {'erro': f'{type(e).__name__}: {e}'[:200]}
            # cortes verticais: falha aqui não segura o episódio (vai no relatório e pode ser refeita depois)
            try:
                rel['etapas']['cortes'] = _cortar(con, ep, rot, cenas, pasta, guarda, chamar, centrar)
            except Exception as e:   # noqa: BLE001  (inclusive teto e cota: os cortes podem ser refeitos depois)
                rel['etapas']['cortes'] = {'ok': False, 'erros': [f'{type(e).__name__}: {e}']}
            mudar_estado(con, ep, 'VALIDADO', 'render validado')
            estado = 'VALIDADO'
        elif so_cortes:
            cenas, _ = montagem.cenas_do_roteiro(rot, imgs, auds)
            try:
                rel['etapas']['cortes'] = _cortar(con, ep, rot, cenas, pasta, guarda, chamar, centrar)
            except Exception as e:   # noqa: BLE001
                rel['etapas']['cortes'] = {'ok': False, 'erros': [f'{type(e).__name__}: {e}']}
    # embalagem: título, descrição com capítulos, tags e três thumbnails (fica no estado VALIDADO)
    if estado == 'VALIDADO' and not (pasta / 'metadados.json').exists():
        try:
            r = _embalar(con, ep, pauta, tradicao, rot, pasta, guarda, chamar, conferir, extra)
        except (midia.CotaEsgotada, midia.SaldoFornecedorEsgotado, midia.TetoAtingido, midia.OperacaoIncerta,
                modelos.LotePendente) as e:
            return _falha(con, ep, rel, f'{type(e).__name__}: {e}')
        rel['etapas']['embalagem'] = r
        if not r['ok']:
            return _falha(con, ep, rel, f"embalagem: {r.get('erros')}")
        publicacao.pacote(pasta)
        guarda.guardar(pasta, ['PUBLICAR.md'])
    rel['estado_final'] = _estado(con, ep)['state']
    return rel


def _diagnosticos(pasta_voz: Path) -> dict:
    out = {}
    for d in sorted(pasta_voz.glob('ato*.alinhamento.json')):
        j = json.loads(d.read_text(encoding='utf-8'))
        out[d.name.split('.')[0]] = {k: j.get(k) for k in ('metodo', 'casadas', 'texto_sobras_inicio')}
    return out


def _localizar(con, ep, cena, centrar) -> None:
    """Onde está o assunto da pintura: centro_x (e centro_y, a altura do rosto). Aceita também só o x."""
    r = centrar(con, f"{ep}:assunto:{cena['scene_id']}", cena['image']) if centrar else 0.5
    if isinstance(r, dict):
        cena['centro_x'], cena['centro_y'] = r['x'], r['y']
    else:
        cena['centro_x'] = r


def _localizar_todas(con, ep, cenas, centrar) -> int:
    """Para a montagem viva do longo (22/12/2026). Cena sem localização sai com a câmera antiga: enfeite nunca segura o
    episódio, então o primeiro erro (cota, teto, rede) encerra a busca."""
    n = 0
    for c in cenas if centrar else []:
        if c.get('recorte') or 'centro_x' in c:
            continue
        try:
            _localizar(con, ep, c, centrar)
            n += 1
        except Exception as e:   # noqa: BLE001
            print(f'montagem viva: parou de localizar na cena {c["scene_id"]} ({type(e).__name__}: {e})')
            break
    return n


def _cortar(con, ep, rot, cenas, pasta, guarda, chamar, centrar) -> dict:
    """De 2 a 3 cortes verticais com legenda gravada; a faixa vertical acompanha o assunto de cada imagem."""
    tl = json.loads((pasta / 'video_1080p.timeline.json').read_text(encoding='utf-8'))
    r = cortes.escolher(con, ep, rot, tl, **({'chamar': chamar} if chamar else {}))
    if not r['ok']:
        return {'ok': False, 'erros': r['erros']}
    # revisão cega antes de gastar a montagem (S08-01): o reprovado não vira corte
    aprovados, reprovados = revisao_corte.filtrar(con, ep, rot, r['cortes'], chamar or modelos.chamar)
    (pasta / 'cortes').mkdir(exist_ok=True)
    feitos = []
    for n, c in enumerate(aprovados, 1):
        idx = cortes.indices(rot, c)
        for k in range(idx['i'], idx['j'] + 1):
            if 'centro_x' not in cenas[k]:
                _localizar(con, ep, cenas[k], centrar)
        m = cortes.montar(cenas, tl,
                          pasta / 'video_1080p.mp4', idx, pasta / 'cortes' / f'corte_{n}.mp4')
        feitos.append({**m, 'titulo': c.get('titulo'), 'capa': c.get('capa'),
                       'blocos': [c['bloco_inicial'], c['bloco_final']], 'revisao': c['revisao']['parecer']})
    (pasta / 'cortes' / 'cortes.json').write_text(json.dumps(feitos, ensure_ascii=False, indent=1), encoding='utf-8')
    guarda.guardar(pasta, [f"cortes/{f['arquivo']}" for f in feitos if f['ok']] + ['cortes/cortes.json'])
    return {'ok': all(f['ok'] for f in feitos), 'cortes': feitos,
            'reprovados_na_revisao': [{'blocos': [c['bloco_inicial'], c['bloco_final']], 'titulo': c.get('titulo'),
                                       'erros': c['revisao']['erros']} for c in reprovados]}


def _sem_cortes(pasta: Path) -> bool:
    """Sem cortes.json, ou com ele vazio: o EP-0015 e o EP-0016 gravaram [] porque a revisão cega leu "true" como
    inválido (13/12). Retomar o episódio refaz os cortes; as escolhas e os pareceres já pagos vêm do livro-caixa."""
    arq = pasta / 'cortes' / 'cortes.json'
    if not arq.exists():
        return True
    try:
        dados = json.loads(arq.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return True
    # 14/12: depois do #271 o EP-0015 gravou o corte reprovado no portão técnico (ok: false); a lista não ficou vazia e
    # a retomada seguinte não refez nada. Conta como sem cortes enquanto nenhum estiver aprovado.
    return not any(isinstance(c, dict) and c.get('ok') for c in (dados if isinstance(dados, list) else []))


def cortes_extras(con, ep: str, pasta: Path, guarda, chamar=None, centrar=visao.assunto, transcrever=None) -> dict:
    """Cortes adicionais (4 e 5) de um episódio VALIDADO, sem refazer nada pago: voz e imagens vêm da guarda.
    Os novos cortes entram no fim de cortes/cortes.json (corte_4.mp4, corte_5.mp4)."""
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    rel = {'episodio': ep, 'restaurados_da_guarda': len(guarda.baixar(pasta)), 'etapas': {}}
    if _estado(con, ep)['state'] != 'VALIDADO':
        rel['parou_em'] = 'cortes extras só para episódio VALIDADO'
        return rel
    arq = pasta / 'cortes' / 'cortes.json'
    if not ((pasta / 'video_1080p.mp4').exists() and (pasta / 'video_1080p.timeline.json').exists() and arq.exists()):
        rel['parou_em'] = 'falta vídeo, linha do tempo ou cortes.json na guarda'
        return rel
    existentes = json.loads(arq.read_text(encoding='utf-8'))
    if len(existentes) >= 3 + cortes.MAX_EXTRAS:
        rel['etapas']['cortes_extras'] = {'ok': True, 'novos': 0, 'motivo': 'já tem os cortes extras'}
        return rel
    rot = json.loads((pasta / 'roteiro.json').read_text(encoding='utf-8'))
    pasta_voz, pasta_img = pasta / 'voz', pasta / 'imagens'
    auds = {}
    for ato in sorted({b.get('ato', 1) for b in rot['blocos']}):
        blocos = [b for b in rot['blocos'] if b.get('ato', 1) == ato]
        auds.update(midia.gerar_voz_ato(con, ep, ato, blocos, pasta_voz, transcrever=transcrever))   # já paga: só recorta
    origem = montagem.origem_da_imagem(rot['blocos'])
    imgs = {b['ordem']: pasta_img / f"b{origem[b['ordem']]:02d}.png" for b in rot['blocos']}
    cenas, _ = montagem.cenas_do_roteiro(rot, imgs, auds)
    tl = json.loads((pasta / 'video_1080p.timeline.json').read_text(encoding='utf-8'))
    r = cortes.escolher_extras(con, ep, rot, tl, existentes, cortes.MAX_EXTRAS - max(0, len(existentes) - 3),
                               **({'chamar': chamar} if chamar else {}))
    aprovados, _ = revisao_corte.filtrar(con, ep, rot, r['cortes'], chamar or modelos.chamar)
    feitos = []
    for k, c in enumerate(aprovados, start=len(existentes) + 1):
        idx = cortes.indices(rot, c)
        for x in range(idx['i'], idx['j'] + 1):
            if 'centro_x' not in cenas[x]:
                _localizar(con, ep, cenas[x], centrar)
        m = cortes.montar(cenas, tl, pasta / 'video_1080p.mp4', idx, pasta / 'cortes' / f'corte_{k}.mp4')
        feitos.append({**m, 'titulo': c.get('titulo'), 'capa': c.get('capa'),
                       'blocos': [c['bloco_inicial'], c['bloco_final']], 'extra': True})
    if feitos:
        arq.write_text(json.dumps(existentes + feitos, ensure_ascii=False, indent=1), encoding='utf-8')
        guarda.guardar(pasta, [f"cortes/{f['arquivo']}" for f in feitos if f['ok']] + ['cortes/cortes.json'])
    rel['etapas']['cortes_extras'] = {'ok': all(f['ok'] for f in feitos), 'novos': len(feitos),
                                      'propostos': r.get('propostos'), 'cortes': feitos}
    return rel


TEXTO_EMBALAGEM = 'embalagem_texto.json'


def _assinatura_roteiro(rot) -> str:
    """Muda se a narração mudar: o texto da embalagem feito para outra versão do roteiro não vale."""
    narr = json.dumps([b.get('narracao') for b in rot['blocos']], ensure_ascii=False)
    return hashlib.sha256(narr.encode('utf-8')).hexdigest()[:16]


def _texto_da_embalagem(con, ep, pauta_id, rot, pasta, guarda, chamar) -> dict:
    """Pede e confere o texto da embalagem uma vez por versão do roteiro; o aprovado fica na guarda e é usado no fim."""
    from .execucao import pessoas_reais, protege_menor
    arq, assin = pasta / TEXTO_EMBALAGEM, _assinatura_roteiro(rot)
    if arq.exists():
        salvo = json.loads(arq.read_text(encoding='utf-8'))
        if salvo.get('roteiro') == assin:
            return {'ok': True, 'embalagem': salvo['embalagem'], 'avisos': salvo.get('avisos'), 'reaproveitado': True}
    pauta = dict(con.execute('SELECT * FROM topics WHERE pauta_id = ?', (pauta_id,)).fetchone())
    r = embalagem.pedir(con, ep, rot, pauta, protege_menor(con, pauta_id), pessoas_reais(con, pauta_id),
                        **({'chamar': chamar} if chamar else {}))
    if r['ok']:
        arq.write_text(json.dumps({'roteiro': assin, 'embalagem': r['embalagem'], 'avisos': r.get('avisos')},
                                  ensure_ascii=False, indent=1), encoding='utf-8')
        guarda.guardar(pasta, [TEXTO_EMBALAGEM])
    return r


def _embalar(con, ep, pauta_id, tradicao, rot, pasta, guarda, chamar, conferir, extra) -> dict:
    pauta = dict(con.execute('SELECT * FROM topics WHERE pauta_id = ?', (pauta_id,)).fetchone())
    r = _texto_da_embalagem(con, ep, pauta_id, rot, pasta, guarda, chamar)
    if not r['ok']:
        return {'ok': False, 'erros': r['erros']}
    emb = r['embalagem']
    # as três artes de fundo, com a composição de thumbnail; conferidas pela visão como as cenas
    # a miniatura usa o tom que domina o episódio (continuidade com o vídeo; roteiro antigo: terror)
    luz = direcao_arte.tom_dominante(rot.get('blocos') or [])
    blocos = [{'ordem': 91 + i, 'narracao': th['cena'], 'luz': luz,
               'tela': {'imagem': th['cena'] + ' ' + embalagem.COMPOSICAO}}
              for i, th in enumerate(emb['thumbnails'])]
    g = midia.gerar_imagens_avulsas(con, ep, blocos, tradicao, pasta / 'thumbs', conferir=conferir, **extra)
    # a arte limpa (sem texto nem selo) fica guardada: refazer texto ou selo depois não paga de novo
    guarda.guardar(pasta, [f'thumbs/{Path(f).name}' for f in g['imagens'].values()])
    cor = embalagem.COR_LINHA.get(pauta.get('linha'), '#9E1B1B')
    thumbs = []
    for i, (b, th) in enumerate(zip(blocos, emb['thumbnails']), 1):
        if b['ordem'] in g['imagens']:
            thumbs.append(embalagem.compor_thumbnail(g['imagens'][b['ordem']], th['texto'], cor, pasta / f'thumbnail_{i}.jpg').name)
    if not thumbs:
        return {'ok': False, 'erros': ['nenhuma arte de thumbnail saiu']}
    tl = json.loads((pasta / 'video_1080p.timeline.json').read_text(encoding='utf-8'))
    filme = filmes.da_pauta(pauta_id)
    caps = embalagem.capitulos(rot, tl, [c['nome'] for c in filme['capitulos']] if filme else emb.get('capitulos') or [])
    meta = {'titulo': emb['titulo'], 'titulos_alternativos': emb.get('titulos_alternativos'),
            'descricao': embalagem.descricao(emb, rot, caps, pauta.get('category')), 'tags': emb.get('tags'), 'thumbnails': thumbs,
            'capitulos': caps, 'legenda': 'legendas.srt', 'conteudo_sintetico': True, 'idioma': 'pt-BR',
            'thumbnails_textos': [th['texto'] for th in emb['thumbnails']],
            'thumbnails_familias': [th.get('familia') for th in emb['thumbnails']],   # teste T1
            'linha': pauta.get('linha'),
            'thumbnails_fundos': [f"thumbs/b{b['ordem']:02d}.png" for b in blocos if b['ordem'] in g['imagens']]}
    (pasta / 'descricao.txt').write_text(meta['descricao'], encoding='utf-8')
    (pasta / 'metadados.json').write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding='utf-8')
    guarda.guardar(pasta, thumbs + ['descricao.txt', 'metadados.json'])
    return {'ok': True, 'titulo': meta['titulo'], 'thumbnails': thumbs, 'capitulos': len(caps)}
