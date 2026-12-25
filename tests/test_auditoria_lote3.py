"""Lote 3 da auditoria (25/12/2026): pausa central, envio que retoma, retrato na visão, folha de contato, custos e metas."""
import json
import sqlite3
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
import requests
from PIL import Image

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / 'scripts'))
from tronqueira import custos, db, folha, metas, midia, pausa, visao, youtube  # noqa: E402


def test_pausa(tmp_path, monkeypatch):
    f = tmp_path / 'pausa.json'
    assert pausa.motivo(f) is None
    f.write_text('{"pausado": false}')
    assert pausa.motivo(f) is None
    f.write_text('{"pausado": true, "motivo": "férias"}')
    assert pausa.motivo(f) == 'férias'
    f.write_text('{quebrado')
    assert pausa.motivo(f)
    monkeypatch.setattr(pausa, 'ARQUIVO', f)
    with pytest.raises(SystemExit) as e:
        pausa.parar_se_pausado('x')
    assert e.value.code == 0
    assert json.loads((RAIZ / 'docs' / 'pausa.json').read_text(encoding='utf-8'))['pausado'] in (True, False)


class R:
    def __init__(self, code, js=None, headers=None):
        self.status_code, self._js, self.headers = code, js, headers or {}

    def json(self):
        return self._js

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(str(self.status_code), response=self)


class Rede:
    """Uma sessão só; `roteiro` diz o que cada PUT devolve."""
    def __init__(self, *roteiro):
        self.roteiro, self.faixas, self.sessoes = list(roteiro), [], 0

    def post(self, *a, **k):
        self.sessoes += 1
        return R(200, headers={'Location': 's'})

    def put(self, url, data, headers, **k):
        self.faixas.append(headers['Content-Range'])
        x = self.roteiro.pop(0)
        if isinstance(x, Exception):
            raise x
        return x


def test_envio_que_cai_continua_na_mesma_sessao(tmp_path):
    f = tmp_path / 'v.mp4'
    f.write_bytes(b'x' * 10)
    rede = Rede(requests.ConnectionError(), R(308, headers={'Range': 'bytes=0-3'}), R(200, {'id': 'V1'}))
    assert youtube.enviar_video('tk', f, {}, rede, dormir=lambda s: None) == 'V1'
    assert rede.sessoes == 1 and rede.faixas == ['bytes 0-9/10', 'bytes */10', 'bytes 4-9/10']


def test_envio_que_ja_tinha_entrado_nao_sobe_de_novo(tmp_path):
    f = tmp_path / 'v.mp4'
    f.write_bytes(b'x' * 10)
    rede = Rede(R(503), R(200, {'id': 'V2'}))
    assert youtube.enviar_video('tk', f, {}, rede, dormir=lambda s: None) == 'V2'
    rede = Rede(R(400))
    with pytest.raises(requests.HTTPError):
        youtube.enviar_video('tk', f, {}, rede, dormir=lambda s: None)


def test_agendamento_diferente_do_pedido_aparece():
    def leitura(**st):
        return lambda *a: {'items': [{'status': st}]}
    quando = '2099-01-01T22:00:00Z'
    ok = leitura(privacyStatus='private', uploadStatus='uploaded', publishAt='2099-01-01T22:00:00.000Z')
    assert youtube.conferir_agendamento('tk', 'V', quando, ok) == []
    assert youtube.conferir_agendamento('tk', 'V', quando, leitura(privacyStatus='private'))
    assert 'rejected' in youtube.conferir_agendamento('tk', 'V', quando, leitura(uploadStatus='rejected', privacyStatus='public'))[0]
    assert youtube.conferir_agendamento('tk', 'V', quando, lambda *a: {'items': []})


@pytest.fixture
def con(tmp_path):
    return db.conectar(str(tmp_path / 'e.db')) if hasattr(db, 'conectar') else db.abrir(str(tmp_path / 'e.db'))


def _cena(tmp_path):
    for n in ('cena', 'retrato'):
        Image.new('RGB', (64, 36), 'red').save(tmp_path / f'{n}.png')
    return {'ordem': 3, 'narracao': 'O coronel saiu.', 'tela': {'imagem': 'coronel', 'personagens': ['Coronel', 'Ninguém']}}


def test_visao_compara_com_o_retrato_e_so_insiste_uma_vez(con, tmp_path):
    bloco, vistos = _cena(tmp_path), []

    def chamar(modelo, sistema, usuario, maximo, temperatura, imagem):
        vistos.append((usuario, imagem))
        return {'fiel_a_cena': 5, 'personagem_trocado': True, 'motivo': 'mais novo'}, {}
    ret = {'coronel': tmp_path / 'retrato.png'}
    r0 = visao.conferir(con, 'EP-0001:visao:b03:r0', tmp_path / 'cena.png', bloco, chamar, retratos=ret)
    r2 = visao.conferir(con, 'EP-0001:visao:b03:r2', tmp_path / 'cena.png', bloco, chamar, retratos=ret)
    assert not r0['ok'] and r0['motivos'] == ['personagem_trocado'] and r2['ok'] and r2['aviso']
    assert len(vistos[0][1]) == 2 and vistos[0][1][1][0] == 'image/jpeg' and 'retrato de Coronel' in vistos[0][0]
    assert 'reference faces' in midia._correcao_anacronismo(r0)
    # sem retrato, o pedido continua o de antes
    visao.conferir(con, 'EP-0001:visao:b04:r0', tmp_path / 'cena.png', bloco,
                   lambda *a, imagem, **k: (vistos.append(imagem), ({'fiel_a_cena': 5}, {}))[1])
    assert isinstance(vistos[-1], bytes)


def test_folha_de_contato_do_video(con, tmp_path):
    v = tmp_path / 'v.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=red:s=320x180:r=10:d=4', str(v)], check=True)
    tl = {'cenas': [{'inicio': i, 'fim': i + 0.6} for i in range(4)] + [{'inicio': 3.2, 'fim': 3.8}] * 2}
    r = folha.revisar(con, 'EP-0001', v, tl, {'blocos': [{'narracao': 'a'}]}, tmp_path / 'folha.jpg',
                      lambda *a, **k: ({'nota': 4, 'problemas': [{'quadros': [1, 2], 'o_que': 'rosto'}, 'lixo']}, {}))
    im = Image.open(tmp_path / 'folha.jpg')
    assert im.size == (1600, 360) and im.getpixel((100, 100))[0] > 200 and im.getpixel((100, 280))[0] > 200
    assert r == {'nota': 4, 'problemas': [{'quadros': [1, 2], 'o_que': 'rosto'}]}


def test_ato_mal_dito_e_regravado_uma_vez(con, tmp_path, monkeypatch):
    bloco = [{'ordem': 1, 'narracao': 'um dois tres quatro cinco seis sete oito'}]
    pedidos = []
    monkeypatch.setattr(midia, '_audio_da_resposta', lambda r: (b'', ''))
    monkeypatch.setattr(midia, '_gravar_wav', lambda d, m, destino: destino.write_bytes(b'x'))
    monkeypatch.setattr(midia, '_duracao', lambda w: 3.0)

    def dividir(wav, blocos, pasta, transcrever=None):
        wav.with_suffix('.alinhamento.json').write_text(json.dumps({'metodo': 'whisper', 'por_bloco': [0.2]}))
        return {1: wav}
    monkeypatch.setattr(midia, 'dividir_ato', dividir)
    midia.gerar_voz_ato(con, 'EP-0001', 1, bloco, tmp_path, post=lambda *a, **k: pedidos.append(1) or {})
    assert len(pedidos) == 2          # a segunda também saiu ruim: fica com ela, sem laço
    midia.gerar_voz_ato(con, 'EP-0001', 1, bloco, tmp_path, post=lambda *a, **k: pedidos.append(1) or {})
    assert len(pedidos) == 2          # retomada não paga de novo


def test_custos_e_metas():
    c = sqlite3.connect(':memory:')
    c.executescript("""CREATE TABLE operations (op_id, provider, cost_cents, estimate_cents, status, created_at);
        CREATE TABLE episodes (episode_id, state);
        CREATE TABLE metricas_video (video_id, marco, coletado_em, dados);
        CREATE TABLE videos_canal (video_id, titulo, publicado_em, duracao_s, short);
        CREATE TABLE caracteristicas (video_id, episodio);
        CREATE TABLE metricas_redes (plataforma, post_id, dia, publicado_em, episodio, corte, formato, texto, dados);
        INSERT INTO episodes VALUES ('EP-0001','VALIDADO'),('EP-0002','FALHA');
        INSERT INTO operations VALUES ('EP-0001:voz','tts',600,100,'ok','2026-12-05'),('EP-0002:voz','tts',200,200,'ok','2026-12-06'),
          ('EP-0001:x','tts',900,900,'ok','2026-11-30');""")
    d = custos.do_mes(c, date(2026, 12, 10))
    assert d['total'] == 800 and d['por_aprovado'] == 800 and d['perdido'] == {'EP-0002': 200}
    assert d['projecao'] == 800 / 10 * 31 and [x[0] for x in d['acima']] == ['EP-0001:voz']
    assert '(**passa do teto**).' in custos.resumo(c, date(2026, 12, 10), 1000)[0]
    for i, (ep, f) in enumerate([('EP-0001', 0.4)] + [('EP-0034', 0.6)] * 10):
        c.execute('INSERT INTO metricas_video VALUES (?,?,?,?)', (str(i), 'D+7', '', json.dumps({'curva_retencao': [[0.1, f]]})))
        c.execute('INSERT INTO videos_canal VALUES (?,?,?,?,0)', (str(i), '', '', 600))
        c.execute('INSERT INTO caracteristicas VALUES (?,?)', (str(i), ep))
    L = metas.resumo(c)
    assert 'antes 40%, agora 60%; **meta batida**' in L[0] and 'nenhum vídeo novo' in L[1]


def test_comentario_ja_respondido_ou_de_outro_canal_nao_recebe_resposta():
    import comentarios as cm
    eu, outro = {'authorChannelId': {'value': cm.CANAL}}, {'authorChannelId': {'value': 'x'}}

    class RQ:
        def __init__(self, itens):
            self.itens = itens

        def get(self, *a, **k):
            return R(200, {'items': self.itens})
    def conversa(canal, *resp):
        return [{'snippet': {'channelId': canal}, 'replies': {'comments': [{'snippet': s} for s in resp]}}]
    assert cm.impedimento(RQ(conversa(cm.CANAL, outro)), {}, 'p') is None
    assert cm.impedimento(RQ(conversa(cm.CANAL, eu)), {}, 'p') == 'o canal já respondeu'
    assert cm.impedimento(RQ(conversa('outro')), {}, 'p') == 'não é de um vídeo do canal'
    agora = datetime(2026, 12, 25, 15, tzinfo=timezone.utc)
    itens = conversa(cm.CANAL, {**eu, 'publishedAt': '2026-12-25T04:00:00Z'}, {**eu, 'publishedAt': '2026-12-25T02:00:00Z'})
    assert cm.respostas_de_hoje(RQ(itens), {}, agora) == 1


# ---------------- séries ----------------

from tronqueira import embalagem, series  # noqa: E402


def test_dados_das_series_batem_com_o_acervo():
    pautas = {json.loads(l)['pauta_id']: json.loads(l) for l in (RAIZ / 'data' / 'pautas.jsonl').read_text(encoding='utf-8').splitlines() if l.strip()}
    vistas = set()
    for s in series.carregar():
        assert len(s['partes']) >= 2 and s['partes'][-1]['deixa_aberto'] is None
        for p in s['partes']:
            assert p['pauta'] in pautas and p['pauta'] not in vistas
            vistas.add(p['pauta'])


def test_parte_seguinte_so_entra_com_a_anterior_pronta():
    assert series.proxima_parte({}) is None and 'E35' in series.reservadas({}) and 'E29' not in series.reservadas({})
    assert series.proxima_parte({'E29': 'FALHA'}) is None and series.proxima_parte({'E29': 'BLOQUEADO'}) is None
    assert series.proxima_parte({'E29': 'VALIDADO'}) == 'E35'
    assert series.proxima_parte({'E29': 'VALIDADO', 'E35': 'VALIDADO'}) == 'E39'
    assert series.proxima_parte({'E29': 'VALIDADO', 'E35': 'VALIDADO', 'E39': 'VALIDADO'}) is None


def test_fio_aberto_so_no_ultimo_ato_e_fechado_na_ultima_parte():
    um, dois, tres = (series.da_pauta(p) for p in ('E29', 'E35', 'E39'))
    assert series.da_pauta('E01') is None and series.lembretes(None, 1, 3) == []
    assert not any('deixa aberto' in l for l in series.lembretes(um, 1, 3))
    assert any(um['deixa_aberto'] in l for l in series.lembretes(um, 3, 3))
    assert any('UMA frase' in l for l in series.lembretes(dois, 1, 3)) and len(dois['ja_aconteceu']) == 1
    assert any('se fecha aqui' in l for l in series.lembretes(tres, 3, 3))
    d = embalagem.descricao({'gancho_descricao': 'g', 'resumo': 'r'}, {'serie': dois}, [])
    assert 'Série "O coveiro da Calunga": história 2 de 3.' in d


def test_titulos_do_radar_entram_como_referencia(tmp_path):
    import radar_demanda
    p = {'protagonista': 'Exu Tranca Ruas', 'titulo': 'Tranca Ruas: o homem', 'category': 'Ficção com entidade'}
    f = tmp_path / 'radar.json'
    f.write_text(json.dumps({radar_demanda.consulta(*p.values()): {'top': [{'titulo': 'A', 'views_dia': 10.4}]}}))
    assert embalagem.titulos_em_alta(p, f) == [{'titulo': 'A', 'views_por_dia': 10}]
    assert embalagem.titulos_em_alta(p, tmp_path / 'nao_existe.json') == []
