"""Cortes verticais (etapa 11)."""
import json
import subprocess

from PIL import Image

from tronqueira import cortes
from tronqueira.render import linha_do_tempo

ROT = {'blocos': [{'ordem': i, 'funcao': f} for i, f in
                  enumerate(['gancho', 'ritual', 'apresentacao', 'conflito', 'virada', 'climax', 'desfecho', 'fechamento'], 1)]}
TL = {'cenas': [{'inicio': 21.0 * k, 'duracao_s': 21.0} for k in range(8)]}   # 3 blocos = 63 s (mínimo 61)


def test_checar_duracao_ritual_sobreposicao_e_capa():
    bom = [{'bloco_inicial': 1, 'bloco_final': 1 + 2, 'capa': ['O raio', 'cobrou']},
           {'bloco_inicial': 5, 'bloco_final': 7, 'capa': ['Não chame']}]
    bom[0]['bloco_final'] = 3
    assert cortes.checar([{**bom[0], 'bloco_inicial': 3, 'bloco_final': 5}, bom[1]], ROT, TL) != []   # sobrepõe
    erros = ' | '.join(cortes.checar([{'bloco_inicial': 2, 'bloco_final': 4, 'capa': ['Uma capa longa demais aqui']},
                                      {'bloco_inicial': 6, 'bloco_final': 6, 'capa': ['Ok', 'ok']}], ROT, TL))
    assert 'ritual' in erros and 'capa' in erros and '21 s' in erros
    assert cortes.checar([{'bloco_inicial': 3, 'bloco_final': 5, 'capa': ['O raio', 'cobrou']},
                          {'bloco_inicial': 6, 'bloco_final': 8, 'capa': ['Não chame']}], ROT, TL) == []


def test_legenda_ate_3_palavras_sem_terminar_em_ligacao_e_palavra_dita_amarela():
    ps = [(w, 0.4 * i, 0.4 * i + 0.35) for i, w in enumerate('Ele chamou o raio para provar que era poderoso.'.split())]
    grupos = [' '.join(x[0] for x in g) for g in cortes._grupos(ps)]
    assert all(len(g.split()) <= 3 for g in grupos) and not any(g.split()[-1] in ('o', 'que', 'para') for g in grupos)
    ass = cortes.legenda_ass(ps, ['O raio', 'cobrou'], 10.0)
    assert '{\\c&H4DD3FF&}ELE{\\c&HFFFFFF&} CHAMOU' in ass
    assert 'Style: Capa,Anton' in ass and 'O RAIO\\N{\\c&H4DD3FF&}COBROU' in ass and 'NO CANAL' in ass


def test_corte_vertical_1080x1920_com_audio_do_episodio(tmp_path):
    cenas = []
    for i in range(2):
        img, aud = tmp_path / f'i{i}.png', tmp_path / f'a{i}.wav'
        Image.new('RGB', (1920, 1080), (60 + 40 * i, 40, 30)).save(img)
        subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'sine=f=300:d=2', '-ar', '24000', '-ac', '1', str(aud)], check=True)
        cenas.append({'scene_id': f'B{i}', 'image': img, 'audio': aud, 'movement': 'zoom_in', 'centro_x': 0.3,
                      'palavras': [['UM', 0.2, 0.6], ['DOIS.', 0.7, 1.2]]})
    tl = linha_do_tempo(cenas)
    longo = tmp_path / 'longo.mp4'
    # o longo de verdade sai normalizado em -14 LUFS; o portão do vertical confere o mesmo alvo
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=black:s=320x180:d=6', '-f', 'lavfi', '-i',
                    'sine=f=200:d=6', '-af', 'loudnorm=I=-14:TP=-1.5:LRA=11', '-ar', '48000', '-shortest',
                    '-pix_fmt', 'yuv420p', str(longo)], check=True)
    r = cortes.montar(cenas, tl, longo, {'i': 0, 'j': 1, 'capa': ['Teste']}, tmp_path / 'c.mp4')
    assert r['ok'], r
    assert r['legenda_palavras'] == 4 and abs(r['lufs'] + 14) <= cortes.TOLERANCIA_LU_CORTE
    # o mesmo corte sem palavras com tempo (transcrição falhou) não sai
    sem = [{**c, 'palavras': []} for c in cenas]
    r2 = cortes.montar(sem, tl, longo, {'i': 0, 'j': 1, 'capa': ['Teste']}, tmp_path / 'c2.mp4')
    assert not r2['ok'] and any('sem legenda' in e for e in r2['erros'])
    # longo mudo: o corte sai sem som e é reprovado
    mudo = tmp_path / 'mudo.mp4'
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=black:s=320x180:d=6', '-f', 'lavfi', '-i',
                    'anullsrc=r=48000:cl=mono', '-t', '6', '-pix_fmt', 'yuv420p', str(mudo)], check=True)
    r3 = cortes.montar(cenas, tl, mudo, {'i': 0, 'j': 1, 'capa': ['Teste']}, tmp_path / 'c3.mp4')
    assert not r3['ok'] and any('mudo' in e for e in r3['erros'])


def test_legenda_rala_fora_de_ordem_ou_sem_cobertura_reprova():
    assert cortes.checar_legenda([], 30) == ['sem legenda: nenhuma palavra com tempo (transcrição falhou)']
    assert any('rala' in e for e in cortes.checar_legenda([('a', 0, 1), ('b', 20, 29)], 30))
    assert any('fora de ordem' in e for e in cortes.checar_legenda([('a', 5, 6), ('b', 1, 2)] * 20, 30))
    boas = [(f'p{i}', i * 0.4, i * 0.4 + 0.3) for i in range(70)]
    assert cortes.checar_legenda(boas, 30) == []
    assert any('metade' in e for e in cortes.checar_legenda(boas[:30], 30))


def test_legenda_fica_acima_da_interface_das_plataformas():
    # TikTok, Reels e Shorts cobrem ~420 px embaixo com botões e legenda do post
    assert cortes.H - cortes.Y_LEGENDA >= 420


def test_aproveita_os_cortes_bons_e_tira_capa_fora_da_regra():
    propostos = [{'bloco_inicial': '3', 'bloco_final': '5', 'capa': ['Ele chamou o raio', 'e o raio queimou a casa']},
                 {'bloco_inicial': 6, 'bloco_final': 6, 'capa': ['Curto', 'demais']},          # 21 s: fora
                 {'bloco_inicial': 6, 'bloco_final': 8, 'capa': ['Não chame']},
                 {'bloco_inicial': 4, 'bloco_final': 6, 'capa': ['Sobrepõe', 'o primeiro']}]
    bons = cortes.aproveitar(propostos, ROT, TL)
    assert [(c['bloco_inicial'], c['capa']) for c in bons] == [('3', None), (6, ['Não chame'])]


def test_caixa_valida_aceita_formatos_tortos():
    from tronqueira import visao
    assert visao.caixa_valida({'box_2d': [1, 2, 3, 4]}) == [1, 2, 3, 4]
    assert visao.caixa_valida({'box_2d': [[1, 2, 3, 4]]}) == [1, 2, 3, 4]
    assert visao.caixa_valida([{'box_2d': '[1, 2, 3, 4]'}]) == [1, 2, 3, 4]
    assert visao.caixa_valida({'box_2d': [1, 2]}) is None and visao.caixa_valida({'x': 1}) is None


def test_ajustar_encaixa_o_corte_na_janela_pelas_pontas():
    longo = cortes.ajustar({'bloco_inicial': 3, 'bloco_final': 7, 'capa': ['x', 'y']}, ROT, TL)      # 105 s
    assert (longo['bloco_inicial'], longo['bloco_final']) == (3, 6)                                  # 84 s
    curto = cortes.ajustar({'bloco_inicial': 4, 'bloco_final': 5}, ROT, TL)                          # 42 s
    assert (curto['bloco_inicial'], curto['bloco_final']) == (4, 6)                                  # 63 s
    ritual = cortes.ajustar({'bloco_inicial': 2, 'bloco_final': 4}, ROT, TL)
    assert (ritual['bloco_inicial'], ritual['bloco_final']) == (3, 5)
    torto = {'bloco_inicial': 'x', 'bloco_final': 3}
    assert cortes.ajustar(torto, ROT, TL) is torto


def test_cortes_extras_nao_sobrepoem_os_existentes_nem_entre_si():
    from tronqueira import db
    rot = {'titulo_de_trabalho': 'x', 'blocos': [{'ordem': i, 'narracao': f'b{i}', 'funcao': 'ritual' if i == 2 else None}
                                                 for i in range(1, 21)]}
    tl = {'cenas': [{'inicio': 10.0 * (i - 1), 'duracao_s': 10.0} for i in range(1, 21)]}
    existentes = [{'blocos': ['3', '9'], 'capa': ['A', 'B'], 'titulo': 't1'}]
    resposta = {'cortes': [{'bloco_inicial': 5, 'bloco_final': 11, 'capa': ['X', 'Y'], 'titulo': 'sobrepõe'},
                           {'bloco_inicial': 12, 'bloco_final': 18, 'capa': ['Nova', 'virada'], 'titulo': 'bom'}]}
    con = db.conectar(':memory:')
    r = cortes.escolher_extras(con, 'EP-T', rot, tl, existentes,
                               chamar=lambda *a, **k: (resposta, {'input_tokens': 10, 'output_tokens': 10}))
    assert [c['titulo'] for c in r['cortes']] == ['bom']


def test_extras_aceita_resposta_vazia():
    from tronqueira import db
    rot = {'titulo_de_trabalho': 'x', 'blocos': [{'ordem': i, 'narracao': 'b'} for i in range(1, 11)]}
    tl = {'cenas': [{'inicio': 10.0 * (i - 1), 'duracao_s': 10.0} for i in range(1, 11)]}
    r = cortes.escolher_extras(db.conectar(':memory:'), 'EP-U', rot, tl, [],
                               chamar=lambda *a, **k: ({'cortes': []}, {'input_tokens': 10, 'output_tokens': 10}))
    assert r['ok'] and r['cortes'] == []


def test_emenda_entre_blocos_com_alguns_centesimos_de_sobra_e_encaixada():
    # 14/12: o único corte do EP-0015 (revisão nota 5) caiu em "tempos fora de ordem" por jitter na emenda dos blocos
    tl = {'cenas': [{'inicio': 10.0, 'duracao_s': 4.0}, {'inicio': 14.0, 'duracao_s': 4.0}]}
    cenas = [{'palavras': [['era', 0.1, 1.0], ['uma', 1.2, 3.9], ['vez', 3.95, 4.2]]},
             {'palavras': [['ela', -0.1, 0.6], ['fugiu', 0.7, 2.0], ['pela', 2.1, 3.0], ['parede', 3.1, 4.25]]}]
    p = cortes.juntar_palavras(cenas, tl, 0, 1)
    assert [x[1] for x in p] == sorted(x[1] for x in p)
    assert all(0 <= a <= f <= 8.0 for _, a, f in p)
    assert p[2] == ('vez', 3.95, 4.0) and p[3][1] == 4.0


def test_palavra_que_cruza_a_borda_e_encaixada_e_a_que_fica_fora_sai():
    # EP-0015, 14/12: "Contam" em -1,68 a 0,10 s no primeiro bloco do corte
    tl = {'cenas': [{'inicio': 0.0, 'duracao_s': 4.0}, {'inicio': 4.0, 'duracao_s': 4.0}]}
    cenas = [{'palavras': [['Contam', -1.68, 0.10], ['que', 0.2, 0.5], ['b', 3.0, 3.5]]},
             {'palavras': [['c', -2.0, -1.5], ['d', 1.0, 1.4], ['e', 3.8, 4.9], ['f', 5.0, 5.5]]}]
    p = cortes.juntar_palavras(cenas, tl, 0, 1)
    assert p[0] == ('Contam', 0.0, 0.10) and 'c' not in [x[0] for x in p] and 'f' not in [x[0] for x in p]
    assert ('e', 7.8, 8.0) in p and not any('fora de ordem' in e for e in cortes.checar_legenda(p, 8.0))


def test_desvio_grande_dentro_do_bloco_nao_e_mascarado_e_o_erro_aponta_a_palavra():
    erros = cortes.checar_legenda([('a', 0.1, 0.5), ('b', 3.0, 3.5), ('c', 2.0, 2.5), ('d', 5.0, 5.4)], 8.0)
    assert any('fora de ordem' in e and '"c"' in e for e in erros)


def test_pedido_de_cortes_exige_que_o_trecho_se_situe_sozinho():
    from tronqueira import db
    pedidos = []

    def chamar(modelo, sistema, usuario, max_saida):
        pedidos.append(usuario)
        return {'cortes': []}, {'input_tokens': 1, 'output_tokens': 1}
    rot = {'titulo_de_trabalho': 't', 'blocos': [{'ordem': i, 'narracao': 'x', 'funcao': 'cena'} for i in range(1, 9)]}
    tl = {'cenas': [{'inicio': 10.0 * i, 'duracao_s': 10.0} for i in range(8)]}
    con = db.conectar(':memory:')
    cortes.escolher(con, 'EP-T', rot, tl, chamar)
    cortes.escolher_extras(con, 'EP-T', rot, tl, [], chamar=chamar)
    assert pedidos and all('quem é o personagem' in p for p in pedidos)
    ops = [r[0] for r in con.execute('SELECT op_id FROM operations')]
    assert 'EP-T:cortes:extras:v3' in ops


def test_corte_curto_usa_a_janela_do_teste_e_o_normal_nao_muda():
    c = {'bloco_inicial': 4, 'bloco_final': 5, 'capa': ['Só', 'isso']}
    sem = lambda k: [e for e in cortes.checar([k], ROT, TL) if 'cortes (são' not in e]   # noqa: E731
    assert any('42 s' in e for e in sem(c)) and not sem({**c, 'curto': True})
    assert cortes.ajustar({**c, 'bloco_final': 7, 'curto': True}, ROT, TL)['bloco_final'] == 5


def test_palavras_no_mesmo_instante_nao_empilham_a_legenda():
    ps = [('às', 1.0, 1.0), ('cegas,', 1.0, 1.5), ('sem', 1.5, 1.8)]
    falas = [l.split(',')[1:3] for l in cortes.legenda_ass(ps, [], 10.0).splitlines() if ',Fala,,' in l]
    assert len(falas) == 2 and all(a[1] <= b[0] for a, b in zip(falas, falas[1:]))


def test_refazer_so_corte_da_sessao_e_sem_contar_como_sobreposicao():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
    import cortes_extras_sessao as x
    ex = [{'blocos': [2, 3]}, {'blocos': [4, 5], 'escolhido_por': 'claude-sessao'}]
    e = {'bloco_inicial': 4, 'bloco_final': 5, 'capa': ['Só', 'isso'], 'titulo': 't', 'curto': True}
    assert not x.validar_escolhas([e], ex, ROT, TL)[0]
    assert len(x.validar_escolhas([{**e, 'refaz': 2}], ex, ROT, TL)[0]) == 1
    assert 'não dá para refazer' in x.validar_escolhas([{**e, 'refaz': 1}], ex, ROT, TL)[1][0]['erros'][0]
