"""Render de ponta a ponta com mídia de teste (sem nenhuma API)."""
import json
import shutil
import subprocess

import pytest
from PIL import Image, ImageDraw

from tronqueira.render import renderizar, linha_do_tempo, PAUSA_ENTRE_CENAS, duracao

pytestmark = pytest.mark.skipif(not shutil.which('ffmpeg'), reason='ffmpeg ausente')


def _imagem(caminho, cor):
    img = Image.new('RGB', (1600, 900), cor)
    d = ImageDraw.Draw(img)
    for i in range(0, 1600, 80):            # textura para o movimento ser visível
        d.line([(i, 0), (i + 400, 900)], fill=(cor[0] // 2 + 60, cor[1] // 2 + 40, 30), width=6)
    img.save(caminho)


def _fala(caminho, segundos, freq):
    # tom modulado imitando fala, só para teste
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i',
                    f'sine=frequency={freq}:duration={segundos}', '-af', 'volume=0.3,tremolo=f=4:d=0.6',
                    '-ar', '24000', str(caminho)], check=True)


@pytest.fixture
def cenas(tmp_path):
    dados = [('S01', (90, 20, 20), 2.0, 220, 'zoom_in', 'Era noite na encruzilhada quando a vela acendeu sozinha.'),
             ('S02', (20, 30, 70), 3.5, 180, 'pan_direita', 'O caminhoneiro parou o caminhão e ouviu alguém chamar o nome dele.'),
             ('S03', (60, 50, 20), 2.5, 250, 'zoom_out', 'Acende a vela.')]
    out = []
    for sid, cor, seg, f, mov, texto in dados:
        img, aud = tmp_path / f'{sid}.png', tmp_path / f'{sid}.wav'
        _imagem(img, cor)
        _fala(aud, seg, f)
        out.append({'scene_id': sid, 'image': img, 'audio': aud, 'movement': mov, 'texto': texto})
    return out


def test_linha_do_tempo_vem_do_audio(cenas):
    tl = linha_do_tempo(cenas)
    assert [c['fala_s'] for c in tl['cenas']] == pytest.approx([2.0, 3.5, 2.5], abs=0.02)
    assert tl['total_s'] == pytest.approx(8.0 + 3 * PAUSA_ENTRE_CENAS, abs=0.03)
    assert tl['cenas'][1]['inicio'] == pytest.approx(2.0 + PAUSA_ENTRE_CENAS, abs=0.02)


def test_render_passa_no_portao_tecnico(cenas, tmp_path):
    trilha = tmp_path / 'trilha.wav'
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'anoisesrc=d=3:c=pink:a=0.05',
                    '-ar', '48000', str(trilha)], check=True)
    r = renderizar(cenas, tmp_path / 'ep.mp4', trilha=str(trilha))
    assert r['ok'], r
    assert r['duracao_s'] == pytest.approx(8.0 + 3 * PAUSA_ENTRE_CENAS, abs=0.25)
    srt = open(r['srt'], encoding='utf-8').read()
    assert srt.startswith('1\n00:00:00,000 --> ') and 'Acende a vela.' in srt


def test_movimento_invalido_e_recusado(cenas):
    cenas[0]['movement'] = 'giro_360'
    with pytest.raises(ValueError):
        linha_do_tempo(cenas)


def test_legenda_ambiente_e_efeito_entram_no_render(cenas, tmp_path):
    amb, efe = tmp_path / 'amb.wav', tmp_path / 'efe.wav'
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'anoisesrc=c=pink:a=0.3', '-t', '1.5', str(amb)], check=True)
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'sine=f=90:d=0.8', str(efe)], check=True)
    cenas[0].update(legenda="Rio de Janeiro, 1971 · 'aspas' e dois: pontos", ambiente=amb, efeito=efe)
    cenas[1].update(ambiente=amb)          # ambiente mais curto que a cena: entra em loop
    rel = renderizar(cenas, str(tmp_path / 'v.mp4'))
    assert rel['ok'], rel


def test_ponte_do_roteiro_para_o_render(tmp_path, monkeypatch):
    from tronqueira import montagem
    (tmp_path / 'ambiente').mkdir()
    (tmp_path / 'ambiente' / 'chuva.wav').write_bytes(b'x')
    monkeypatch.setattr(montagem, 'SONS', tmp_path)
    rot = {'blocos': [{'ordem': 1, 'narracao': 'a', 'tela': {'imagem': 'Uma vela acesa.', 'legenda': None, 'movimento': 'zoom_out'},
                       'som': {'ambiente': 'chuva', 'efeito': 'trovao'}}]}
    cenas, faltando = montagem.cenas_do_roteiro(rot, {1: 'i.png'}, {1: 'a.wav'})
    assert cenas[0]['ambiente'].name == 'chuva.wav' and cenas[0]['efeito'] is None
    assert faltando == ['efeito/trovao']
    assert 'Uma vela acesa' in montagem.prompt_imagem(rot['blocos'][0]) and 'No text' in montagem.prompt_imagem(rot['blocos'][0])


def test_cenario_vem_da_tradicao():
    from tronqueira import montagem
    assert 'Yoruba' in montagem.prompt_imagem({'tela': {'imagem': 'Um rei'}}, 'Candomblé (Ketu, iorubá)')
    assert 'Dahomey' in montagem.prompt_imagem({'tela': {'imagem': 'Uma serpente'}}, 'Jeje (vodum)')
    assert 'Brazil' in montagem.prompt_imagem({'tela': {'imagem': 'Um caminhão'}}, 'Universo de terreiro')


def test_faixas_pretas_sao_cortadas_ou_reprovadas(tmp_path):
    from PIL import Image
    from tronqueira.montagem import tratar_imagem
    leve = Image.new('RGB', (1376, 768), (90, 60, 40))
    leve.paste((0, 0, 0), (0, 0, 1376, 30)); leve.paste((0, 0, 0), (0, 738, 1376, 768))
    leve.save(tmp_path / 'a.png')
    r = tratar_imagem(tmp_path / 'a.png', tmp_path / 'a_ok.png')
    assert r['ok'] and r['cortou_faixas'] and Image.open(tmp_path / 'a_ok.png').size == (1920, 1080)
    assert Image.open(tmp_path / 'a_ok.png').getpixel((960, 5)) != (0, 0, 0)
    pesada = Image.new('RGB', (1376, 768), (90, 60, 40))
    pesada.paste((0, 0, 0), (0, 0, 1376, 120)); pesada.save(tmp_path / 'b.png')
    assert not tratar_imagem(tmp_path / 'b.png', tmp_path / 'b_ok.png')['ok']


def test_imagens_em_lote_com_api_falsa(tmp_path, con_vazio=None):
    import base64, io, json
    from PIL import Image
    from tronqueira import midia
    from tronqueira.db import conectar
    con = conectar(str(tmp_path / 'm.db'))
    buf = io.BytesIO(); Image.new('RGB', (1376, 768), (80, 50, 30)).save(buf, 'PNG')
    png = base64.b64encode(buf.getvalue()).decode()
    blocos = [{'ordem': 1, 'tela': {'imagem': 'Uma vela'}}, {'ordem': 2, 'tela': {'imagem': 'Um rei'}}]
    estados = iter([{'name': 'batches/x', 'metadata': {'state': 'BATCH_STATE_RUNNING'}},
                    {'name': 'batches/x', 'metadata': {'state': 'BATCH_STATE_SUCCEEDED'},
                     'response': {'inlinedResponses': {'inlinedResponses': [
                         {'metadata': {'key': 'b01'}, 'response': {'candidates': [{'content': {'parts': [{'inlineData': {'data': png}}]}}]}},
                         {'metadata': {'key': 'b02'}, 'error': {'message': 'bloqueado'}}]}}}])
    r = midia.gerar_imagens_lote(con, 'EP-X', blocos, 'Candomblé (Ketu, iorubá)', tmp_path / 'img',
                                 post=lambda c, corpo: next(estados), get=lambda n: next(estados), dormir=lambda s: None)
    assert list(r['imagens']) == [1] and r['falhas'][0]['bloco'] == 2
    assert Image.open(r['imagens'][1]).size == (1920, 1080)
    custo = con.execute("SELECT cost_cents FROM cost_events WHERE op_id='EP-X:imagens:lote'").fetchone()[0]
    assert custo == 10      # 1 imagem a US$ 0,017 x 5,60, arredondado para cima


def test_espera_respeita_retry_delay_do_google():
    from tronqueira.midia import _espera_pedida
    assert _espera_pedida('{"retryDelay": "37s"}', 0) == 38
    assert _espera_pedida('', 0) == 15 and _espera_pedida('', 3) == 60


def test_voz_do_ato_e_cortada_nos_silencios_entre_blocos(tmp_path):
    from tronqueira import midia
    # três "falas" de 4, 2 e 3 s separadas por 1 s de silêncio, com uma pausa curta (0,4 s) dentro da primeira
    partes = ['sine=f=200:d=1.8', 'anullsrc=r=24000:cl=mono:d=0.4', 'sine=f=200:d=1.8', 'anullsrc=r=24000:cl=mono:d=1',
              'sine=f=220:d=2', 'anullsrc=r=24000:cl=mono:d=1', 'sine=f=240:d=3']
    args = []
    for p in partes:
        args += ['-f', 'lavfi', '-i', p if 'anullsrc' in p else p + ':sample_rate=24000']
    n = len(partes)
    filtro = ''.join(f'[{i}:a]' for i in range(n)) + f'concat=n={n}:v=0:a=1[a]'
    wav = tmp_path / 'ato.wav'
    subprocess.run(['ffmpeg', '-y', '-v', 'error', *args, '-filter_complex', filtro, '-map', '[a]', '-ac', '1', str(wav)], check=True)
    blocos = [{'ordem': 1, 'narracao': ' '.join(['p'] * 8)}, {'ordem': 2, 'narracao': ' '.join(['p'] * 4)},
              {'ordem': 3, 'narracao': ' '.join(['p'] * 6)}]
    saida = midia.dividir_ato(wav, blocos, tmp_path, transcrever=lambda w: [])   # sem fala reconhecível: corte por silêncio
    dur = [midia._duracao(saida[i]) for i in (1, 2, 3)]
    # cortes no meio das pausas de 1 s (e não na pausa curta de 0,4 s dentro da primeira fala)
    assert abs(dur[0] - 4.5) < 0.2 and abs(dur[1] - 3.0) < 0.2 and abs(dur[2] - 3.5) < 0.2, dur


def test_cota_esgotada_nao_espera_horas(monkeypatch):
    import io, urllib.error
    from tronqueira import midia
    monkeypatch.setenv('GEMINI_API_KEY', 'x')
    corpo = b'{"error": {"code": 429, "details": [{"retryDelay": "20772s"}]}}'
    def falha(*a, **k):
        raise urllib.error.HTTPError('u', 429, 'quota', {}, io.BytesIO(corpo))
    monkeypatch.setattr(midia.urllib.request, 'urlopen', falha)
    esperas = []
    with pytest.raises(midia.CotaEsgotada):
        midia._post('models/x:generateContent', {}, dormir=esperas.append)
    assert esperas == []


def test_alinhamento_corta_entre_palavras_e_descarta_instrucao_lida():
    from tronqueira.alinhamento import alinhar
    # a voz leu 3 palavras de instrução antes do texto e ouviu "Xango" sem acento e "kossô" como "cosso"
    falado = [('Narre', 0.0, 0.4), ('com', 0.4, 0.6), ('calma.', 0.6, 1.0),
              ('O', 2.0, 2.1), ('rei', 2.1, 2.4), ('chamou', 2.4, 2.8), ('o', 2.8, 2.9), ('raio.', 2.9, 3.3),
              ('Xango', 4.1, 4.6), ('nao', 4.6, 4.8), ('morreu.', 4.8, 5.3),
              ('Oba', 6.0, 6.3), ('cosso.', 6.3, 6.8)]
    blocos = ['O rei chamou o raio.', 'Xangô não morreu.', 'Obá kò so.']
    r = alinhar(blocos, falado, 7.5)
    c = r['cortes']
    assert r['sobras_inicio'] == 3 and r['texto_sobras_inicio'] == 'Narre com calma.'
    assert abs(c[0] - 1.85) < 0.01                      # a instrução lida fica fora do bloco 1
    assert abs(c[1] - 3.7) < 0.01 and abs(c[2] - 5.65) < 0.01 and c[3] == 7.5
    assert r['casadas'] >= 0.8


def test_alinhamento_sem_sobras_comeca_no_zero():
    from tronqueira.alinhamento import alinhar
    falado = [('Um', 0.3, 0.5), ('dois.', 0.5, 0.9), ('Tres', 1.6, 2.0), ('quatro.', 2.0, 2.4)]
    r = alinhar(['Um dois.', 'Três quatro.'], falado, 3.0)
    assert r['cortes'][0] == 0.0 and abs(r['cortes'][1] - 1.25) < 0.01 and r['sobras_inicio'] == 0


def test_dividir_ato_usa_o_tempo_das_palavras(tmp_path):
    from tronqueira import midia
    wav = tmp_path / 'ato1.wav'
    subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'sine=f=200:d=6:sample_rate=24000', '-ac', '1', str(wav)], check=True)
    falado = [('instrução', 0.0, 0.8), ('a', 1.0, 1.5), ('b', 1.5, 2.0), ('c', 3.0, 3.5), ('d', 3.5, 4.0)]
    saida = midia.dividir_ato(wav, [{'ordem': 1, 'narracao': 'a b'}, {'ordem': 2, 'narracao': 'c d'}], tmp_path,
                              transcrever=lambda w: falado)
    assert abs(midia._duracao(saida[1]) - 1.65) < 0.05 and abs(midia._duracao(saida[2]) - 3.5) < 0.05
    diag = json.loads((tmp_path / 'ato1.alinhamento.json').read_text())
    assert diag['metodo'] == 'whisper' and diag['texto_sobras_inicio'] == 'instrução'


def test_pedido_de_voz_leva_a_direcao_fora_do_texto():
    from tronqueira import midia
    corpo = midia._pedido_voz('Ele chamou o raio.')
    item = corpo['input'][0]['content'][0]
    assert item['text'] == 'Ele chamou o raio.'
    assert item['annotations'][0]['type'] == 'speech_metadata' and item['annotations'][0]['style'] == midia.VOZ_ESTILO
    assert corpo['generation_config']['speech_config'] == [{'voice': 'Algenib'}]


def test_audio_da_resposta_interactions_e_generatecontent():
    import base64
    from tronqueira import midia
    d = base64.b64encode(b'RIFFxxxx').decode()
    inter = {'steps': [{'type': 'user_input'}, {'type': 'model_output', 'content': [{'type': 'audio', 'data': d, 'mime_type': 'audio/wav'}]}]}
    assert midia._audio_da_resposta(inter) == (b'RIFFxxxx', 'audio/wav')
    antigo = {'candidates': [{'content': {'parts': [{'inlineData': {'data': d, 'mimeType': 'audio/L16;rate=24000'}}]}}]}
    assert midia._audio_da_resposta(antigo)[1] == 'audio/l16;rate=24000'


def test_muitas_cenas_com_fusao_mantem_duracao_e_nunca_cai_em_silencio_digital(tmp_path):
    """14 cenas (passa do grupo de 12 da fusão) com fala entrecortada de silêncio: a duração bate com a linha do
    tempo e nenhum trecho do vídeo fica em silêncio digital (o "corte seco" do piloto)."""
    import numpy as np
    out = []
    for i in range(14):
        img, aud = tmp_path / f'C{i}.png', tmp_path / f'C{i}.wav'
        _imagem(img, (30 + i * 10, 40, 60))
        # 0,6 s de tom e 0,6 s de silêncio absoluto
        subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'sine=f=300:d=0.6', '-f', 'lavfi', '-i',
                        'anullsrc=r=24000:cl=mono', '-filter_complex', '[0:a][1:a]concat=n=2:v=0:a=1,atrim=0:1.2[a]',
                        '-map', '[a]', '-ar', '24000', '-ac', '1', str(aud)], check=True)
        out.append({'scene_id': f'C{i:02d}', 'image': img, 'audio': aud, 'movement': 'zoom_in'})
    rel = renderizar(out, str(tmp_path / 'muitas.mp4'))
    assert abs(rel['duracao_s'] - linha_do_tempo(out)['total_s']) < 0.25, rel
    pcm = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(tmp_path / 'muitas.mp4'), '-f', 's16le', '-ac', '1',
                          '-ar', '16000', '-'], capture_output=True, check=True).stdout
    a = np.frombuffer(pcm, np.int16).astype(float)
    janelas = a[: len(a) // 1600 * 1600].reshape(-1, 1600)
    assert (np.abs(janelas).max(axis=1) > 0).all(), 'há trecho de silêncio digital'


def test_detalhe_da_mesma_imagem_entra_em_corte_seco_e_mantem_a_duracao(tmp_path):
    img, a1, a2 = tmp_path / 'I.png', tmp_path / 'a1.wav', tmp_path / 'a2.wav'
    _imagem(img, (80, 60, 40))
    for a in (a1, a2):
        subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'sine=f=300:d=1.5', '-ar', '24000', '-ac', '1', str(a)], check=True)
    cenas = [{'scene_id': 'B01', 'image': img, 'audio': a1, 'movement': 'zoom_in'},
             {'scene_id': 'B02', 'image': img, 'audio': a2, 'movement': 'zoom_out',
              'recorte': {'x': 0.1, 'y': 0.1, 'w': 0.72, 'h': 0.72}}]
    rel = renderizar(cenas, str(tmp_path / 'corte.mp4'))
    assert rel['ok'], rel['erros']
    assert abs(rel['duracao_s'] - linha_do_tempo(cenas)['total_s']) < 0.15


def test_alinhamento_da_o_tempo_de_cada_palavra_com_a_grafia_do_roteiro():
    from tronqueira.alinhamento import alinhar
    falado = [('O', 0.2, 0.3), ('rei', 0.3, 0.6), ('chamou', 0.6, 1.0), ('o', 1.0, 1.1), ('raio', 1.1, 1.5),
              ('Xango', 2.0, 2.5), ('cosso', 2.5, 3.0)]
    r = alinhar(['O rei chamou o raio.', 'Xangô, Obá kò so.'], falado, 3.5)
    assert [p[0] for p in r['palavras'][0]] == ['O', 'rei', 'chamou', 'o', 'raio.']
    b2 = r['palavras'][1]
    assert [p[0] for p in b2] == ['Xangô,', 'Obá', 'kò', 'so.']
    assert b2[0][1] == 2.0                                     # achada: tempo falado
    assert 2.5 <= b2[1][1] < b2[2][1] < b2[3][1] <= 3.5        # não achadas: interpoladas, em ordem


def test_srt_por_palavra_quebra_em_42_caracteres_e_respeita_o_tempo_da_fala():
    from tronqueira.render import gerar_srt
    palavras = [[p, 0.5 + i * 0.4, 0.8 + i * 0.4] for i, p in enumerate(
        'Naquela noite o rei subiu ao alto do palácio. Ninguém sabia o que ele levava na bolsa de pano.'.split())]
    cenas = [{'texto': 'x', 'palavras': palavras}]
    tl = {'cenas': [{'inicio': 10.0, 'duracao_s': 12.0, 'fala_s': 9.0}]}
    srt = gerar_srt(cenas, tl)
    legendas = [b.split('\n')[2] for b in srt.strip().split('\n\n')]
    assert legendas[:2] == ['Naquela noite o rei subiu', 'ao alto do palácio.']
    assert all(len(l) <= 42 for l in legendas) and not any(l.split()[-1] in ('do', 'que', 'na') for l in legendas)
    tempos = [b.split('\n')[1] for b in srt.strip().split('\n\n')]
    assert all(tempos[i].split(' --> ')[1] < tempos[i + 1].split(' --> ')[0] for i in range(len(tempos) - 1))
    assert srt.startswith('1\n00:00:10,500 -->')


def test_trilha_por_ato_toca_continua_e_abaixa_sob_a_voz(tmp_path):
    from tronqueira.montagem import TRILHAS
    out = []
    for i, tr in enumerate(['misterio_1.mp3', 'misterio_1.mp3', 'suspense_1.mp3']):
        img, aud = tmp_path / f'T{i}.png', tmp_path / f'T{i}.wav'
        _imagem(img, (40 + 20 * i, 40, 50))
        subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'sine=f=250:d=3', '-ar', '24000', '-ac', '1', str(aud)], check=True)
        out.append({'scene_id': f'T{i}', 'image': img, 'audio': aud, 'movement': 'zoom_in', 'trilha': TRILHAS / tr})
    rel = renderizar(out, str(tmp_path / 'trilha.mp4'))
    assert rel['ok'], rel['erros']


def test_trilha_do_ato_vem_da_escaleta_ou_do_padrao():
    from tronqueira.montagem import trilhas_por_ato
    rot = {'titulo_de_trabalho': 'X', 'blocos': [{'ato': 1}, {'ato': 2}, {'ato': 3}],
           'escaleta': {'atos': [{'ato': 1, 'trilha': 'suspense'}, {'ato': 2, 'trilha': 'inventado'}]}}
    t = trilhas_por_ato(rot)
    assert t[1].name.startswith('suspense_') and t[2].name.startswith('suspense_') and t[3].name.startswith('melancolia_')
    assert all(p.exists() for p in t.values())


def test_cena_iberica_troca_cenario_e_pessoas():
    from tronqueira.montagem import prompt_imagem
    p = prompt_imagem({'tela': {'imagem': 'Salão de pedra em Sevilha com nobres'}}, 'Quimbanda')
    assert 'Iberian' in p and 'dark skin' not in p
    q = prompt_imagem({'tela': {'imagem': 'Terreiro de chão batido'}}, 'Quimbanda')
    assert 'dark skin' in q and 'Iberian' not in q


def test_lote_descarta_resposta_sem_chave_e_cria_sem_repetir(tmp_path, monkeypatch):
    import base64, io
    from PIL import Image
    from tronqueira import midia
    from tronqueira.db import conectar
    con = conectar(str(tmp_path / 'm.db'))
    buf = io.BytesIO(); Image.new('RGB', (1376, 768), (80, 50, 30)).save(buf, 'PNG')
    png = base64.b64encode(buf.getvalue()).decode()
    img = {'response': {'candidates': [{'content': {'parts': [{'inlineData': {'data': png}}]}}]}}
    blocos = [{'ordem': 1, 'tela': {'imagem': 'Uma vela'}}, {'ordem': 2, 'tela': {'imagem': 'Um rei'}}]
    job = {'name': 'batches/y', 'metadata': {'state': 'BATCH_STATE_SUCCEEDED'},
           'response': {'inlinedResponses': {'inlinedResponses': [img, {'metadata': {'key': 'b02'}, **img}]}}}
    criacoes = []

    def post_real(caminho, corpo, tentativas=6, **kw):
        criacoes.append(tentativas)
        return job

    monkeypatch.setattr(midia, '_post', post_real)
    r = midia.gerar_imagens_lote(con, 'EP-Y', blocos, 'Candomblé (Ketu, iorubá)', tmp_path / 'img', post=midia._post,
                                 get=lambda n: job, dormir=lambda s: None)
    assert criacoes == [1]          # a criação do lote sai com uma única tentativa
    assert list(r['imagens']) == [2] and r['falhas'][0]['bloco'] is None and 'descartada' in r['falhas'][0]['motivo']
    custo = con.execute("SELECT cost_cents FROM cost_events WHERE op_id='EP-Y:imagens:lote'").fetchone()[0]
    assert custo == 20              # as duas imagens foram cobradas, mesmo a descartada


def test_criacao_do_lote_nao_repete_em_5xx(tmp_path, monkeypatch):
    import urllib.error
    from tronqueira import midia
    from tronqueira.db import conectar
    monkeypatch.setenv('GEMINI_API_KEY', 'x')
    tentativas = []

    def urlopen(req, timeout=None):
        tentativas.append(req.full_url)
        raise urllib.error.HTTPError(req.full_url, 503, 'x', {}, io_vazio())

    import io

    def io_vazio():
        return io.BytesIO(b'{"error": "unavailable"}')

    monkeypatch.setattr(midia.urllib.request, 'urlopen', urlopen)
    con = conectar(str(tmp_path / 'm.db'))
    import pytest
    with pytest.raises(RuntimeError, match='503'):
        midia.gerar_imagens_lote(con, 'EP-Z', [{'ordem': 1, 'tela': {'imagem': 'x'}}], 'Umbanda', tmp_path / 'i',
                                 dormir=lambda s: None)
    assert len(tentativas) == 1
    st = con.execute("SELECT status FROM operations WHERE op_id='EP-Z:imagens:lote'").fetchone()[0]
    assert st == 'unknown'          # resultado incerto: não é liberada para reenviar sem reconciliar
