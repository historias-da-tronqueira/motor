"""Produção de ponta a ponta com APIs falsas: falha no meio, retomada num "runner" novo, nada pago duas vezes."""
import base64
import io
import json
import shutil
import subprocess

import pytest
from PIL import Image

from tronqueira.estado import abrir_producao
from tronqueira.estados import mudar_estado
from tronqueira.guarda import GuardaLocal
from tronqueira.producao import criar_episodio, produzir

pytestmark = pytest.mark.skipif(not shutil.which('ffmpeg'), reason='ffmpeg ausente')

BLOCOS = [
    {'ordem': 1, 'ato': 1, 'funcao': 'gancho', 'narracao': 'um dois tres quatro',
     'som': {'ambiente': 'noite_mata', 'efeito': None}, 'tela': {'imagem': 'x', 'movimento': 'zoom_in'}},
    {'ordem': 2, 'ato': 1, 'funcao': 'ritual', 'narracao': 'cinco seis sete oito',
     'som': {'ambiente': 'silencio', 'efeito': 'fosforo_vela'}, 'tela': {'imagem': 'y', 'movimento': 'pan_direita'}},
    {'ordem': 3, 'ato': 2, 'funcao': 'desfecho', 'narracao': 'nove dez onze doze',
     'som': {'ambiente': 'vento_forte', 'efeito': None}, 'tela': {'imagem': 'z', 'movimento': 'zoom_out'}},
]


def _wav(segundos):
    r = subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', f'sine=f=220:d={segundos}', '-ar', '24000', '-ac', '1',
                        '-f', 'wav', '-'], capture_output=True, check=True)
    return r.stdout


def _png():
    b = io.BytesIO()
    Image.new('RGB', (1376, 768), (60, 40, 30)).save(b, 'PNG')
    return b.getvalue()


class ApiFalsa:
    """Voz: 4 s por ato. Imagem: falha (sem imagem) para os blocos em `sem_imagem`."""
    def __init__(self, sem_imagem=()):
        self.sem_imagem, self.chamadas = set(sem_imagem), []

    def __call__(self, caminho, corpo, **kw):
        self.chamadas.append(caminho)
        if caminho == 'interactions':
            return {'steps': [{'content': [{'type': 'audio', 'mime_type': 'audio/wav',
                                            'data': base64.b64encode(_wav(4)).decode()}]}]}
        texto = corpo['contents'][0]['parts'][0]['text']
        if any(f'Scene: {c}' in texto for c in self.sem_imagem):
            return {'candidates': [{'content': {'parts': [{'text': 'recusado'}]}}]}
        return {'candidates': [{'content': {'parts': [{'inlineData': {'mimeType': 'image/png',
                                                                      'data': base64.b64encode(_png()).decode()}}]}}]}


def transcrever_falso(wav):
    # os blocos de cada ato falados em sequência, 0,4 s por palavra, com 0,6 s entre blocos
    palavras = {1: ['um', 'dois', 'tres', 'quatro', '|', 'cinco', 'seis', 'sete', 'oito'],
                2: ['nove', 'dez', 'onze', 'doze']}[int(wav.stem[-1])]
    t, out = 0.2, []
    for p in palavras:
        if p == '|':
            t += 0.6
            continue
        out.append((p, t, t + 0.35))
        t += 0.4
    return out


NOTAS_BOAS = {'gancho': 4, 'clareza': 4, 'conflito': 4, 'ritmo': 4, 'desfecho': 4, 'voz': 4}


def revisor_aprova(modelo, sistema, usuario, max_saida):
    return {'notas': NOTAS_BOAS, 'problemas': [], 'fatos': [], 'repete_trama_de': None, 'resumo': 'ok'}, {'promptTokenCount': 1000, 'candidatesTokenCount': 100}


EMB = {'titulo': 'Teste: o preço do raio', 'titulos_alternativos': ['a', 'b'],
       'thumbnails': [{'familia': 'conflito', 'texto': ['Pagou', 'o preço'], 'cena': 'um rei diante do fogo'},
                      {'familia': 'misterio', 'texto': ['Não chame'], 'cena': 'figura velada no portão'},
                      {'familia': 'conflito', 'texto': ['E a sua', 'culpa?'], 'cena': 'homem e entidade frente a frente'}],
       'gancho_descricao': 'Um rei chamou o raio.', 'resumo': 'Resumo.', 'capitulos': ['Um', 'Dois', 'Três'],
       'tags': ['xangô', 'itã'], 'hashtags': ['#xango', '#ita', '#umbanda']}


def embalador(modelo, sistema, usuario, max_saida):
    tarefa = json.loads(usuario)['tarefa']
    if tarefa == 'cortes verticais':      # o episódio de teste é curto demais para corte: a etapa reprova sem parar o resto
        return {'cortes': [{'bloco_inicial': 1, 'bloco_final': 3, 'capa': ['Teste', 'curto'], 'titulo': 't'}]}, \
            {'input_tokens': 1000, 'output_tokens': 100}
    if tarefa == 'promessa':              # conferência da promessa da embalagem (auditoria S09-01)
        return {'problemas': []}, {'promptTokenCount': 800, 'candidatesTokenCount': 20}
    assert tarefa == 'embalagem'
    return EMB, {'input_tokens': 2000, 'output_tokens': 500}


def _episodio_com_roteiro(con):
    ep = criar_episodio(con, 'E43')
    mudar_estado(con, ep, 'PESQUISA', 'teste')
    rot = {'titulo_de_trabalho': 'Teste', 'blocos': BLOCOS, 'descricao_fontes': 'Fontes: teste'}
    con.execute("INSERT INTO script_versions (script_id, episode_id, version, model, prompt_hash, body_json, gate_result, created_at) "
                "VALUES (?, ?, 1, 'teste', '-', ?, ?, 't')", (f'{ep}-R1', ep, json.dumps(rot), json.dumps({'ok': True})))
    mudar_estado(con, ep, 'ROTEIRO', 'teste')
    return ep


def test_falha_no_meio_e_retomada_sem_pagar_de_novo(tmp_path, monkeypatch):
    import tronqueira.montagem as montagem
    monkeypatch.setattr(montagem, 'prompt_imagem', lambda b, t=None: f"Scene: {b['tela']['imagem']}")
    import tronqueira.midia as midia
    monkeypatch.setattr(midia, 'prompt_imagem', lambda b, t=None: f"Scene: {b['tela']['imagem']}")
    con = abrir_producao(tmp_path / 'prod.db')
    ep = _episodio_com_roteiro(con)
    guarda = GuardaLocal(ep, tmp_path / 'releases')

    # 1ª execução: a imagem do bloco 3 nunca vem
    api1 = ApiFalsa(sem_imagem={'z'})
    rel = produzir(con, ep, tmp_path / 'runner1', guarda, post=api1, transcrever=transcrever_falso,
                   chamar_revisor=revisor_aprova, conferir=None, recortar=None,
                   chamar=embalador, centrar=None)
    assert 'faltaram imagens' in rel['parou_em']
    assert con.execute('SELECT state FROM episodes WHERE episode_id=?', (ep,)).fetchone()[0] == 'FALHA'
    assert api1.chamadas.count('interactions') == 2                      # voz dos 2 atos

    # 2ª execução num runner vazio: a guarda devolve voz e imagens; só a imagem que faltou é gerada
    api2 = ApiFalsa()
    rel = produzir(con, ep, tmp_path / 'runner2', guarda, post=api2, transcrever=transcrever_falso,
                   chamar_revisor=revisor_aprova, conferir=None, recortar=None,
                   chamar=embalador, centrar=None)
    assert rel['estado_final'] == 'VALIDADO', rel
    assert 'voz/ato1.wav' in rel['restaurados_da_guarda'] and 'imagens/b01.png' in rel['restaurados_da_guarda']
    assert api2.chamadas.count('interactions') == 0                      # voz não foi paga de novo
    assert len([c for c in api2.chamadas if 'generateContent' in c]) == 1 + 3  # só a imagem do bloco 3, mais 3 thumbnails
    assert rel['etapas']['render']['ok']
    # o vídeo e a descrição foram para a guarda
    assert (guarda.dir / 'video_1080p.mp4').exists() and (guarda.dir / 'descricao.txt').exists()
    meta = json.loads((guarda.dir / 'metadados.json').read_text())
    assert meta['titulo'] == EMB['titulo'] and meta['thumbnails'] == ['thumbnail_1.jpg', 'thumbnail_2.jpg', 'thumbnail_3.jpg']
    assert (guarda.dir / 'thumbnail_1.jpg').exists() and meta['conteudo_sintetico']
    # livro-caixa: cada operação paga uma única vez
    pagas = con.execute("SELECT op_id FROM operations WHERE status='ok' ORDER BY op_id").fetchall()
    ids = [r[0] for r in pagas]
    assert len(ids) == len(set(ids)) and sum(1 for i in ids if ':voz:' in i) == 2


def test_pauta_sem_pesquisa_fica_bloqueada(tmp_path):
    con = abrir_producao(tmp_path / 'prod.db')
    con.execute("DELETE FROM pauta_verdicts WHERE pauta_id = 'F01'")   # simula pauta ainda sem lote aceito
    con.commit()
    ep = criar_episodio(con, 'F01')
    rel = produzir(con, ep, tmp_path / 'r', GuardaLocal(ep, tmp_path / 'g'))
    assert rel['parou_em'] == 'pauta sem pesquisa'
    assert con.execute('SELECT state FROM episodes WHERE episode_id=?', (ep,)).fetchone()[0] == 'BLOQUEADO'


def test_visao_reprova_e_a_imagem_e_gerada_de_novo(tmp_path, monkeypatch):
    import tronqueira.midia as midia
    monkeypatch.setattr(midia, 'prompt_imagem', lambda b, t=None: f"Scene: {b['tela']['imagem']}")
    con = abrir_producao(tmp_path / 'prod.db')
    vistas = []

    def conferir(con_, op_id, arquivo, bloco):
        vistas.append(op_id)
        return {'ok': op_id.endswith(':r2'), 'motivos': ['texto_ou_marca'], 'motivo': 'letreiro'}

    api = ApiFalsa()
    r = midia.gerar_imagens_avulsas(con, 'EP-0001', BLOCOS[:1], None, tmp_path / 'img', post=api, conferir=conferir)
    assert 1 in r['imagens'] and vistas == ['EP-0001:visao:b01:r1', 'EP-0001:visao:b01:r2']
    assert 'visão reprovou' in r['falhas'][0]['motivo']
    assert len([c for c in api.chamadas if 'generateContent' in c]) == 2


def test_bloco_que_continua_usa_a_imagem_anterior_com_recorte(tmp_path, monkeypatch):
    """P4: o bloco 2 continua a cena do 1 (permitido aqui só para o teste); só 2 imagens são geradas para 3 blocos."""
    import copy
    import tronqueira.midia as midia
    monkeypatch.setattr(midia, 'prompt_imagem', lambda b, t=None: f"Scene: {b['tela']['imagem']}")
    con = abrir_producao(tmp_path / 'prod.db')
    ep = _episodio_com_roteiro(con)
    blocos = copy.deepcopy(BLOCOS)
    blocos[2]['ato'] = 1
    blocos[2]['tela'] = {'continua': True, 'movimento': 'pan_direita'}
    rot = {'titulo_de_trabalho': 'Teste', 'blocos': blocos, 'descricao_fontes': 'x'}
    con.execute('UPDATE script_versions SET body_json=? WHERE episode_id=?', (json.dumps(rot), ep))
    con.commit()

    def transcrever(wav):
        ws = ['um', 'dois', 'tres', 'quatro', 'cinco', 'seis', 'sete', 'oito', 'nove', 'dez', 'onze', 'doze']
        return [(w, 0.2 + i * 0.3, 0.45 + i * 0.3) for i, w in enumerate(ws)]

    api = ApiFalsa()
    rel = produzir(con, ep, tmp_path / 'r', GuardaLocal(ep, tmp_path / 'g'), post=api, transcrever=transcrever,
                   chamar_revisor=revisor_aprova, conferir=None, recortar=None,
                   chamar=embalador, centrar=None)
    assert rel['estado_final'] == 'VALIDADO', rel
    assert len([c for c in api.chamadas if 'generateContent' in c]) == 2 + 3
    assert rel['etapas']['imagens_reaproveitadas'] == 1


def test_recorte_aproveita_resposta_com_lista_entre_aspas(tmp_path):
    from tronqueira import modelos, visao
    con = abrir_producao(tmp_path / 'p.db')
    img = tmp_path / 'x.png'
    img.write_bytes(b'x')

    def chamar(*a, **k):
        raise modelos.RespostaInvalida('x', {'promptTokenCount': 1000, 'candidatesTokenCount': 40},
                                       '{\n  "box_2d": "[115, 227, 1000, 680],\n  "detalhe": "as mãos do rei"\n}')
    r = visao.escolher_recorte(con, 'T:1', img, 'n', chamar=chamar)
    assert r['detalhe'] == 'as mãos do rei' and r['w'] == 0.85 and 0 <= r['x'] <= 0.15
    assert visao.escolher_recorte(con, 'T:1', img, 'n', chamar=None) == r          # retomada: vem do livro-caixa


def test_texto_da_embalagem_reprovado_para_antes_de_pagar_voz_e_imagens(tmp_path):
    con = abrir_producao(tmp_path / 'prod.db')
    ep = _episodio_com_roteiro(con)
    guarda = GuardaLocal(ep, tmp_path / 'releases')
    ruim = {**EMB, 'thumbnails': [{**t, 'texto': ['Cinco palavras demais', 'aqui']} for t in EMB['thumbnails']]}

    def embalador_ruim(modelo, sistema, usuario, max_saida):
        assert json.loads(usuario)['tarefa'] in ('embalagem', 'encurtar_thumbnails')   # o encurtar também erra aqui
        return ruim, {'input_tokens': 2000, 'output_tokens': 500}

    api = ApiFalsa()
    rel = produzir(con, ep, tmp_path / 'r', guarda, post=api, transcrever=transcrever_falso,
                   chamar_revisor=revisor_aprova, conferir=None, recortar=None, chamar=embalador_ruim, centrar=None)
    assert 'embalagem (texto)' in rel['parou_em'] and api.chamadas == []          # nem voz nem imagem
    assert not (guarda.dir / 'embalagem_texto.json').exists()


def test_texto_aprovado_fica_na_guarda_e_nao_e_pedido_de_novo(tmp_path, monkeypatch):
    import tronqueira.midia as midia
    monkeypatch.setattr(midia, 'prompt_imagem', lambda b, t=None: f"Scene: {b['tela']['imagem']}")
    con = abrir_producao(tmp_path / 'prod.db')
    ep = _episodio_com_roteiro(con)
    guarda = GuardaLocal(ep, tmp_path / 'releases')
    pedidos = []

    def contar(modelo, sistema, usuario, max_saida):
        pedidos.append(json.loads(usuario)['tarefa'])
        return embalador(modelo, sistema, usuario, max_saida)

    rel = produzir(con, ep, tmp_path / 'r1', guarda, post=ApiFalsa(sem_imagem={'z'}), transcrever=transcrever_falso,
                   chamar_revisor=revisor_aprova, conferir=None, recortar=None, chamar=contar, centrar=None)
    assert 'faltaram imagens' in rel['parou_em'] and pedidos == ['embalagem', 'promessa']
    assert (guarda.dir / 'embalagem_texto.json').exists()
    rel = produzir(con, ep, tmp_path / 'r2', guarda, post=ApiFalsa(), transcrever=transcrever_falso,
                   chamar_revisor=revisor_aprova, conferir=None, recortar=None, chamar=contar, centrar=None)
    assert rel['estado_final'] == 'VALIDADO' and pedidos.count('embalagem') == 1 and pedidos.count('promessa') == 1
    assert rel['etapas']['embalagem_texto']['reaproveitado'] is True


def test_cortes_vazios_contam_como_sem_cortes(tmp_path):
    from tronqueira import producao
    assert producao._sem_cortes(tmp_path)
    (tmp_path / 'cortes').mkdir()
    (tmp_path / 'cortes' / 'cortes.json').write_text('[]', encoding='utf-8')
    assert producao._sem_cortes(tmp_path)
    (tmp_path / 'cortes' / 'cortes.json').write_text('[{"arquivo": "corte_1.mp4", "ok": false}]', encoding='utf-8')
    assert producao._sem_cortes(tmp_path)          # só reprovados: refaz (EP-0015, 14/12)
    (tmp_path / 'cortes' / 'cortes.json').write_text('[{"arquivo": "corte_1.mp4", "ok": true}]', encoding='utf-8')
    assert not producao._sem_cortes(tmp_path)
