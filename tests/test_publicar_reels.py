"""Publicador próprio dos Reels (Meta direto), seguindo a agenda dos Shorts. HTTP e envio falsos: nada sai da máquina."""
import importlib.util
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('publicar_reels', RAIZ / 'scripts' / 'publicar_reels.py')
pr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pr)

CFG = {'META_PAGE_TOKEN': 'tk', 'META_PAGE_ID': 'P', 'META_IG_ID': 'IG', 'META_APP_ID': 'APP'}
ITEM = {'episodio': 'EP-0009', 'n': 1, 'arquivo': 'corte_1.mp4', 'dia': '2026-12-09', 'hora': '18:00',
        'titulo': 'Ela jogou o manto e ouviu: isso não mata a fome de ninguém #shorts'}
AS_18H10 = datetime(2026, 12, 9, 21, 10, tzinfo=timezone.utc)     # 18h10 em Brasília


class Resp:
    def __init__(self, corpo, status=200):
        self.corpo, self.status_code, self.text = corpo, status, str(corpo)

    def json(self):
        return self.corpo


class Http:
    """Responde às leituras das contas; legendas_ig e legendas_fb simulam o que já está publicado."""
    def __init__(self, legendas_ig=(), legendas_fb=()):
        self.ig, self.fb, self.gets = list(legendas_ig), list(legendas_fb), []

    def get(self, url, **kw):
        self.gets.append(url)
        if url.endswith('/IG/media'):
            return Resp({'data': [{'id': str(i), 'caption': c} for i, c in enumerate(self.ig)]})
        if url.endswith('/P/video_reels'):
            return Resp({'data': [{'id': str(i), 'description': c} for i, c in enumerate(self.fb)]})
        return Resp({'data': []})


class Envio:
    def __init__(self, falha_em=None):
        self.chamadas, self.falha_em = [], falha_em

    def _f(self, rede, arq, texto, cfg, http):
        self.chamadas.append((rede, texto))
        if rede == self.falha_em:
            raise RuntimeError('caiu')
        return f'{rede.upper()}-1'

    def reel_instagram(self, arq, texto, cfg, http):
        return self._f('ig', arq, texto, cfg, http)

    def reel_facebook(self, arq, texto, cfg, http):
        return self._f('fb', arq, texto, cfg, http)


def _con():
    con = sqlite3.connect(':memory:')
    pr.preparar(con)
    return con


def _rodar(con, http, envio, agora=AS_18H10, conferir=False, agenda=(ITEM,)):
    return pr.publicar(con, list(agenda), agora, CFG, http, envio=envio, conferir=conferir,
                       hashtags=lambda ep: ['#MariaMulambo', '#Umbanda', '#Pombagira', '#Extra'],
                       baixar=lambda it, pasta: pasta / 'c.mp4')


def test_horario_nas_redes_e_7_minutos_depois_do_youtube():
    assert pr.quando(ITEM) == datetime(2026, 12, 9, 21, 7, tzinfo=timezone.utc)


def test_legenda_sem_link_sem_youtube_e_com_tres_hashtags():
    t = pr.legenda(ITEM, ['#A', '#B', '#C', '#D'])
    assert t == ('Ela jogou o manto e ouviu: isso não mata a fome de ninguém. A história completa está no canal '
                 'Histórias da Tronqueira (link no perfil). #A #B #C')
    assert 'youtube' not in t.lower() and 'http' not in t


def test_publica_nas_duas_redes_e_registra():
    con, envio = _con(), Envio()
    feitos = _rodar(con, Http(), envio)
    assert [r for r, _ in envio.chamadas] == ['ig', 'fb']
    assert [st for _, _, st in feitos] == ['ok IG-1', 'ok FB-1']
    assert con.execute("SELECT count(*) FROM publicacoes_redes WHERE status='ok'").fetchone()[0] == 2


def test_segunda_execucao_nao_publica_de_novo():
    con, envio = _con(), Envio()
    _rodar(con, Http(), envio)
    assert _rodar(con, Http(), envio) == [] and len(envio.chamadas) == 2


def test_o_que_ja_saiu_pelo_windsor_nao_sai_de_novo():
    ja = 'Ela jogou o manto e ouviu: "isso não mata a fome de ninguém". A história completa está no canal...'
    con, envio = _con(), Envio()
    feitos = _rodar(con, Http(legendas_ig=[ja]), envio)
    assert [r for r, _ in envio.chamadas] == ['fb']
    assert ('EP-0009', 'ig_reel_1', 'já publicado') in feitos


def test_fora_da_janela_nao_sai_sozinho():
    tarde = datetime(2026, 12, 10, 4, 0, tzinfo=timezone.utc)          # 7 h depois
    assert _rodar(_con(), Http(), Envio(), agora=tarde) == []
    cedo = datetime(2026, 12, 9, 21, 0, tzinfo=timezone.utc)           # 18h00, antes das 18h07
    assert _rodar(_con(), Http(), Envio(), agora=cedo) == []


def test_conferir_nao_publica_nem_grava():
    con, envio = _con(), Envio()
    feitos = _rodar(con, Http(), envio, conferir=True)
    assert envio.chamadas == [] and [st for _, _, st in feitos] == ['sairia agora', 'sairia agora']
    assert con.execute('SELECT count(*) FROM publicacoes_redes').fetchone()[0] == 0


def test_envio_interrompido_vira_incerto_e_nao_repete():
    con = _con()
    pr._registrar(con, 'EP-0009', 'ig_reel_1', pr.quando(ITEM), 'enviando')
    envio = Envio()
    feitos = _rodar(con, Http(), envio)
    assert ('EP-0009', 'ig_reel_1', 'resultado_incerto') in feitos
    assert [r for r, _ in envio.chamadas] == ['fb']
    assert _rodar(con, Http(), Envio()) == []


def test_erro_numa_rede_nao_segura_a_outra_e_tenta_de_novo_depois():
    con, envio = _con(), Envio(falha_em='ig')
    feitos = _rodar(con, Http(), envio)
    assert feitos[0][2].startswith('erro') and feitos[1][2] == 'ok FB-1'
    envio2 = Envio()
    _rodar(con, Http(), envio2)
    assert [r for r, _ in envio2.chamadas] == ['ig']


def test_anota_no_registro_so_o_que_saiu(tmp_path):
    reg = tmp_path / 'distribuicao.md'
    reg.write_text('| cabeçalho |\n', encoding='utf-8')
    pr.anotar(reg, AS_18H10, [('EP-0009', 'ig_reel_1', 'ok M9'), ('EP-0009', 'fb_reel_1', 'erro: x')])
    linhas = reg.read_text(encoding='utf-8').splitlines()
    assert linhas[-1] == ('| 2026-12-09 | 18:10 | EP-0009 | corte_1 | instagram (Meta direto, M9) | '
                          'publicador próprio do motor |')
    assert len(linhas) == 2


def test_container_do_instagram_leva_o_rotulo_de_ia(tmp_path):
    from tronqueira import meta
    f = tmp_path / 'c.mp4'
    f.write_bytes(b'abc')

    class H:
        def __init__(self):
            self.chamadas = []
            self.r = [Resp({'id': 'C1'}), Resp({'success': True}), Resp({'status_code': 'FINISHED'})]

        def post(self, url, **kw):
            self.chamadas.append(kw)
            return self.r.pop(0)

        def get(self, url, **kw):
            return self.r.pop(0)

    h = H()
    meta.preparar_reel_instagram(f, 'x', CFG, h, espera=lambda s: None)
    assert h.chamadas[0]['data']['is_ai_generated'] == 'true'


def test_item_de_reposicao_so_sai_nas_redes_pedidas():
    item = {**ITEM, 'reposicao': True, 'redes': ['fb'], 'youtube': 'no_canal'}
    envio = Envio()
    feitos = pr.publicar(_con(), [item], AS_18H10, CFG, Http(), envio=envio,
                         hashtags=lambda ep: ['#Umbanda'], baixar=lambda it, pasta: Path('x.mp4'))
    assert [c[0] for c in envio.chamadas] == ['fb']
    assert [f[1] for f in feitos] == ['fb_reel_1']


def test_redes_do_item_sem_campo_sao_as_duas():
    assert pr.redes_do_item(ITEM) == ('ig', 'fb')
    assert pr.redes_do_item({**ITEM, 'redes': ['ig', 'fb']}) == ('ig', 'fb')


def test_fila_junta_plano_do_youtube_e_agenda_manual_sem_repetir(tmp_path):
    import json
    plano = tmp_path / 'agenda_shorts.json'
    plano.write_text(json.dumps([
        {**ITEM, 'dia': '2026-12-20', 'hora': '12:00', 'episodio': 'EP-0013', 'n': 1, 'enviado': True},
        {**ITEM, 'dia': '2026-12-20', 'hora': '18:00', 'episodio': 'EP-0013', 'n': 2, 'enviado': False},
        {**ITEM, 'dia': None, 'hora': None, 'episodio': 'EP-0013', 'n': 3, 'enviado': False, 'quarentena': 'x'},
        {**ITEM, 'enviado': True},
    ]), encoding='utf-8')
    manual = tmp_path / 'manual.json'
    manual.write_text(json.dumps([{**ITEM, 'hora': '12:00'}, {**ITEM, 'episodio': 'EP-0011', 'n': 4}]), encoding='utf-8')
    fila = pr.carregar_agenda([plano, tmp_path / 'nao_existe.json', manual])
    assert [(i['episodio'], i['n'], i['dia'], i['hora']) for i in fila] == [
        ('EP-0009', 1, '2026-12-09', '18:00'),          # o plano do YouTube ganha da agenda manual
        ('EP-0013', 1, '2026-12-20', '12:00')]           # o que ainda não foi ao YouTube não entra
    # EP-0011 corte 4 caiu na mesma vaga (09/12 18:00) que o plano já ocupa: fica de reserva, sem 2 Reels na vaga


def test_reposicao_nao_some_atras_do_corte_original(tmp_path):
    import json
    manual = tmp_path / 'manual.json'
    manual.write_text(json.dumps([
        {**ITEM, 'dia': '2026-12-05', 'hora': '12:00'},
        {**ITEM, 'dia': '2026-12-20', 'hora': '12:00', 'reposicao': True, 'redes': ['fb'], 'youtube': 'no_canal'},
    ]), encoding='utf-8')
    fila = pr.carregar_agenda([manual])
    assert [(i['dia'], bool(i.get('reposicao'))) for i in fila] == [('2026-12-05', False), ('2026-12-20', True)]


def test_registro_de_distribuicao_vira_guarda_contra_repeticao(tmp_path):
    reg = tmp_path / 'distribuicao.md'
    reg.write_text('| 2026-12-09 | 18:13 | EP-0009 | corte_1 | instagram (Windsor, 1801) | rotina |\n'
                   '| 2026-12-09 | 18:14 | EP-0009 | corte_1 | facebook (Windsor, reel 99) | rotina |\n', encoding='utf-8')
    assert pr.publicados_no_registro(reg) == {('EP-0009', 1, 'ig'), ('EP-0009', 1, 'fb')}
    con, envio = _con(), Envio()
    feitos = pr.publicar(con, [ITEM], AS_18H10, CFG, Http(), envio=envio, registro=reg, ler_conta=False,
                         hashtags=lambda ep: [], baixar=lambda it, p: p / 'c.mp4')
    assert envio.chamadas == [] and all(st == 'já publicado' for _, _, st in feitos)


def test_envio_por_url_do_windsor_nao_baixa_o_arquivo(monkeypatch):
    class EnvioUrl(Envio):
        usa_url = True
    monkeypatch.setattr(pr, 'url_do_corte', lambda it, pasta=None: 'https://exemplo/corte.mp4')
    con, envio = _con(), EnvioUrl()

    def nao_baixa(it, p):
        raise AssertionError('não devia baixar')

    feitos = pr.publicar(con, [ITEM], AS_18H10, CFG, Http(), envio=envio, ler_conta=False,
                         hashtags=lambda ep: ['#A'], baixar=nao_baixa)
    assert [st for _, _, st in feitos] == ['ok IG-1', 'ok FB-1']


def test_windsor_monta_as_acoes_e_mascara_a_chave():
    from tronqueira import windsor

    class R:
        def __init__(self, status, corpo):
            self.status_code, self._c, self.text = status, corpo, str(corpo)

        def json(self):
            return self._c

    class H:
        def __init__(self, resp):
            self.resp, self.chamadas = resp, []

        def post(self, url, params=None, json=None, timeout=None):
            self.chamadas.append((url, params, json))
            return self.resp

    h = H(R(200, {'result': {'media_id': '1797'}}))
    e = windsor.Envio(chave='SEGREDO', http=h)
    assert e.reel_instagram('https://v', 'legenda') == '1797'
    url, params, corpo = h.chamadas[0]
    assert url.endswith('/instagram/actions') and corpo['params']['is_ai_generated'] is True
    assert corpo['account'] == windsor.CONTA_IG and params == {'api_key': 'SEGREDO'}
    h2 = H(R(403, 'write_actions_disabled for key SEGREDO'))
    try:
        windsor.Envio(chave='SEGREDO', http=h2).reel_facebook('https://v', 'x')
        assert False
    except windsor.ErroWindsor as err:
        assert 'SEGREDO' not in str(err) and '403' in str(err)
    assert windsor.identificador('Published Reel. Video id: 1181660534365396.') == '1181660534365396'


def test_longo_no_facebook_pelo_windsor_agenda_com_horario_utc(monkeypatch):
    from tronqueira import windsor
    chamadas = []

    class H:
        def post(self, url, params=None, json=None, timeout=None):
            chamadas.append(json)

            class R:
                status_code, text = 200, 'Scheduled video post. Video id: 555.'

                def json(self):
                    raise ValueError
            return R()

    vid = windsor.Envio(chave='k', http=H()).video_facebook('https://v', 'T', 'D', agendar_em=4070988000)
    assert vid == '555' and chamadas[0]['params']['scheduled_publish_time'] == '2099-01-01T22:00:00Z'


def test_agenda_manual_so_preenche_vaga_vazia_e_nunca_passa_de_dois_por_dia(tmp_path):
    import json
    plano = tmp_path / 'agenda_shorts.json'
    plano.write_text(json.dumps([
        {**ITEM, 'dia': '2026-12-25', 'hora': '12:00', 'episodio': 'EP-0030', 'n': 1, 'enviado': True}]),
        encoding='utf-8')
    manual = tmp_path / 'manual.json'
    manual.write_text(json.dumps([
        {**ITEM, 'dia': '2026-12-25', 'hora': '12:00', 'episodio': 'EP-0016', 'n': 2},
        {**ITEM, 'dia': '2026-12-25', 'hora': '18:00', 'episodio': 'EP-0015', 'n': 1}]), encoding='utf-8')
    fila = pr.carregar_agenda([plano, manual])
    assert [(i['episodio'], i['hora']) for i in fila] == [('EP-0030', '12:00'), ('EP-0015', '18:00')]


def test_reserva_publica_quando_a_meta_recusa():
    con, envio, reserva = _con(), Envio(falha_em='ig'), Envio()
    feitos = pr.publicar(con, [ITEM], AS_18H10, CFG, Http(), envio=envio, reserva=reserva,
                         hashtags=lambda ep: ['#A'], baixar=lambda it, p: p / 'c.mp4')
    assert [st for _, _, st in feitos] == ['ok IG-1 (reserva)', 'ok FB-1']
    assert [r for r, _ in reserva.chamadas] == ['ig']


def test_reserva_nao_repete_post_que_a_meta_publicou_apesar_do_erro():
    texto = pr.legenda(ITEM, ['#A'])

    class HttpQuePublicou(Http):
        def get(self, url, **kw):
            if url.endswith('/IG/media') and len(self.gets) >= 3:
                self.ig = [texto]
            return super().get(url, **kw)

    con, envio, reserva = _con(), Envio(falha_em='ig'), Envio()
    feitos = pr.publicar(con, [ITEM], AS_18H10, CFG, HttpQuePublicou(), envio=envio, reserva=reserva,
                         hashtags=lambda ep: ['#A'], baixar=lambda it, p: p / 'c.mp4')
    assert feitos[0][2] == 'ok (conferido na conta)' and reserva.chamadas == []


def test_sem_reserva_o_erro_fica_registrado():
    con, envio = _con(), Envio(falha_em='ig')
    feitos = _rodar(con, Http(), envio)
    assert feitos[0][2].startswith('erro: RuntimeError: caiu')


# --- stories: cada Reel novo no Instagram é repetido nos stories (pedido do titular, 15/12) ---

class EnvioComStory(Envio):
    def __init__(self, falha_em=None, story_falha=False):
        super().__init__(falha_em)
        self.story_falha = story_falha

    def story_instagram(self, arq, cfg, http):
        self.chamadas.append(('story', None))
        if self.story_falha:
            raise RuntimeError('story recusado')
        return 'ST-1'


def test_reel_novo_no_instagram_vai_tambem_para_os_stories_depois_dos_reels():
    con, envio = _con(), EnvioComStory()
    feitos = _rodar(con, Http(), envio)
    assert [r for r, _ in envio.chamadas] == ['ig', 'fb', 'story']
    assert ('EP-0009', 'ig_story_1', 'ok ST-1') in feitos
    assert _rodar(con, Http(), envio) == [] and len(envio.chamadas) == 3


def test_erro_no_story_nao_desfaz_o_reel_e_tenta_de_novo_sem_repostar_o_reel():
    con, envio = _con(), EnvioComStory(story_falha=True)
    feitos = _rodar(con, Http(), envio)
    assert ('EP-0009', 'ig_reel_1', 'ok IG-1') in feitos
    story = [st for _, chave, st in feitos if chave == 'ig_story_1'][0]
    assert story.startswith('story com erro') and not story.startswith('erro')
    envio2 = EnvioComStory()
    feitos2 = _rodar(con, Http(), envio2)
    assert [r for r, _ in envio2.chamadas] == ['story'] and feitos2 == [('EP-0009', 'ig_story_1', 'ok ST-1')]


def test_story_para_depois_de_tres_tentativas():
    con = _con()
    for _ in range(pr.MAX_TENTATIVAS):
        _rodar(con, Http(), EnvioComStory(story_falha=True))
    envio = EnvioComStory()
    assert _rodar(con, Http(), envio) == [] and envio.chamadas == []


def test_reel_que_ja_estava_na_conta_nao_vira_story():
    ja = 'Ela jogou o manto e ouviu: "isso não mata a fome de ninguém". A história completa está no canal...'
    con, envio = _con(), EnvioComStory()
    _rodar(con, Http(legendas_ig=[ja]), envio)
    assert [r for r, _ in envio.chamadas] == ['fb']


def test_story_interrompido_vira_incerto_e_nao_repete():
    con = _con()
    _rodar(con, Http(), Envio())                                  # Reels saem sem story (envio sem stories)
    pr._registrar(con, 'EP-0009', 'ig_story_1', pr.quando(ITEM), 'enviando')
    envio = EnvioComStory()
    assert _rodar(con, Http(), envio) == [('EP-0009', 'ig_story_1', 'resultado_incerto')]
    assert envio.chamadas == [] and _rodar(con, Http(), envio) == []


def test_conferir_mostra_o_story_sem_gravar():
    con, envio = _con(), EnvioComStory()
    feitos = _rodar(con, Http(), envio, conferir=True)
    assert [c for _, c, _ in feitos] == ['ig_reel_1', 'fb_reel_1', 'ig_story_1'] and envio.chamadas == []
    assert con.execute('SELECT count(*) FROM publicacoes_redes').fetchone()[0] == 0


def test_sem_stories_publica_so_os_reels():
    con, envio = _con(), EnvioComStory()
    pr.publicar(con, [ITEM], AS_18H10, CFG, Http(), envio=envio, hashtags=lambda ep: [],
                baixar=lambda it, pasta: pasta / 'c.mp4', stories=False)
    assert [r for r, _ in envio.chamadas] == ['ig', 'fb']


def test_registro_anota_o_story_como_stories(tmp_path):
    reg = tmp_path / 'distribuicao.md'
    pr.anotar(reg, AS_18H10, [('EP-0009', 'ig_story_1', 'ok ST-1')])
    assert 'corte_1 | instagram stories (Meta direto, ST-1)' in reg.read_text(encoding='utf-8')


def test_story_no_instagram_usa_o_mesmo_envio_com_rotulo_e_sem_legenda(tmp_path):
    arq = tmp_path / 'c.mp4'
    arq.write_bytes(b'abc')

    class H:
        def __init__(self):
            self.posts = []

        def post(self, url, **kw):
            self.posts.append((url, kw.get('data')))
            return Resp({'id': 'C1'} if url.endswith('/media') else {'id': 'S1'} if 'publish' in url else {})

        def get(self, url, **kw):
            return Resp({'status_code': 'FINISHED'})

    h = H()
    assert pr.meta.story_instagram(arq, {'META_PAGE_TOKEN': 'x', 'META_IG_ID': 'IG'}, h, espera=lambda s: None) == 'S1'
    campos = h.posts[0][1]
    assert campos['media_type'] == 'STORIES' and campos['is_ai_generated'] == 'true'
    assert campos['upload_type'] == 'resumable' and 'caption' not in campos
    assert h.posts[1][1] == b'abc' and h.posts[2][1]['creation_id'] == 'C1'


ATRASADO = {'episodio': 'EP-0016', 'n': 1, 'arquivo': 'corte_1.mp4', 'dia': '2026-12-08', 'hora': '12:00',
            'titulo': 'Voltou à encruzilhada #shorts', 'reposicao': True, 'redes': ['ig', 'fb']}
NA_CONTA = 'Ela jogou o manto e ouviu: isso não mata a fome de ninguém. A história completa'


def _repor(con, http, envio, candidatos, agora=AS_18H10, agenda=(ITEM,)):
    return pr.publicar(con, list(agenda), agora, CFG, http, envio=envio, hashtags=lambda ep: ['#A', '#B', '#C'],
                       baixar=lambda it, pasta: pasta / 'c.mp4', candidatos=list(candidatos))


def test_vaga_com_corte_que_a_rede_ja_tem_vai_para_a_reposicao():
    con, envio = _con(), Envio()
    http = Http(legendas_ig=[NA_CONTA], legendas_fb=[NA_CONTA])
    _repor(con, http, envio, [ITEM, ATRASADO])
    assert [(r, t.split('.')[0]) for r, t in envio.chamadas] == [('ig', 'Voltou à encruzilhada'),
                                                               ('fb', 'Voltou à encruzilhada')]
    _repor(con, http, envio, [ITEM, ATRASADO, {**ATRASADO, 'episodio': 'EP-0018', 'titulo': 'Outro corte'}])
    assert len(envio.chamadas) == 2          # a vaga já foi usada: nada de terceira peça


def test_reposicao_nao_entra_quando_a_vaga_tem_peca_nova_nem_antes_da_data():
    envio = Envio()
    _repor(_con(), Http(['outra'], ['outra']), envio, [ITEM, ATRASADO])
    assert len(envio.chamadas) == 2 and all('manto' in t for _, t in envio.chamadas)
    envio = Envio()
    _repor(_con(), Http([NA_CONTA], [NA_CONTA]), envio, [{**ATRASADO, 'dia': '2026-12-20'}])
    assert envio.chamadas == []


def test_reposicao_so_na_rede_livre_e_nunca_com_conta_ilegivel():
    envio = Envio()
    _repor(_con(), Http([NA_CONTA], ['outra']), envio, [ATRASADO])
    assert [(r, t.split(' ')[0]) for r, t in envio.chamadas] == [('fb', 'Ela'), ('ig', 'Voltou')]
    envio = Envio()
    _repor(_con(), Http([NA_CONTA], []), envio, [ATRASADO], agenda=())
    assert [r for r, _ in envio.chamadas] == ['ig']


def test_reposicao_nao_repete_o_que_a_conta_ja_tem_nem_corte_velho_do_plano():
    envio = Envio()
    velho = {**ITEM, 'episodio': 'EP-0001', 'titulo': 'Muito antigo', 'dia': '2026-11-01'}
    tem = Http([NA_CONTA, 'Voltou à encruzilhada. A história'], [NA_CONTA, 'Voltou à encruzilhada. A história'])
    _repor(_con(), tem, envio, [ATRASADO, velho])
    assert envio.chamadas == []


def test_fila_devolve_quem_perdeu_a_vaga(tmp_path):
    import json
    a, b, sobra = tmp_path / 'a.json', tmp_path / 'b.json', []
    a.write_text(json.dumps([{**ITEM, 'enviado': True}]))
    b.write_text(json.dumps([{**ATRASADO, 'dia': ITEM['dia'], 'hora': ITEM['hora']}]))
    assert len(pr.carregar_agenda([str(a), str(b)], sobra)) == 1
    assert [i['episodio'] for i in sobra] == ['EP-0016']


def test_corte_longo_vira_story_de_59_segundos(tmp_path):
    import shutil
    import subprocess
    import pytest
    import publicar_reels as pr
    if not shutil.which('ffmpeg'):
        pytest.skip('sem ffmpeg')
    def video(nome, s):
        f = tmp_path / nome
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f'color=s=90x160:r=5:d={s}', '-f', 'lavfi',
                        '-i', f'anullsrc=d={s}', '-shortest', str(f)], check=True)
        return f
    curto, longo = video('a.mp4', 5), video('b.mp4', 66)
    assert pr.para_story(curto) == (curto, False)
    saida, cortado = pr.para_story(longo)
    assert cortado and pr.para_story(saida) == (saida, False)


def test_story_cortado_tem_link_proprio(tmp_path):
    import subprocess
    import pytest
    import publicar_reels as pr
    arq, feitos = tmp_path / 'story_EP-0005_corte_5.mp4', []
    arq.write_bytes(b'v')
    it = {'episodio': 'EP-0005', 'n': 5, 'arquivo': 'corte_5.mp4'}
    u = pr.url_do_story(it, arq, rodar=lambda c, **k: feitos.append(c),
                        assinar=lambda ep, nome, exato: f'https://x/{ep}/{nome}/{exato}')
    assert u == 'https://x/EP-0005/stories__corte_5.mp4/True'
    assert feitos[0][:4] == ['gh', 'release', 'upload', 'midia-EP-0005'] and (tmp_path / 'stories__corte_5.mp4').exists()

    def falha(*a, **k):
        raise subprocess.CalledProcessError(1, 'gh', stderr='sem permissão')
    with pytest.raises(RuntimeError, match='sem permissão'):
        pr.url_do_story(it, arq, rodar=falha)


def test_execucao_que_chega_pouco_antes_espera_a_vaga():
    """26/12/2026: começou às 18h04 de Brasília, a vaga era 18h07, e a noite ficou sem Reel."""
    import publicar_reels as pr
    from datetime import datetime, timezone
    t = lambda h, m: datetime(2026, 12, 26, h, m, tzinfo=timezone.utc)
    assert pr.falta_para_a_vaga(t(21, 4)) == 180
    assert pr.falta_para_a_vaga(t(14, 50)) == 17 * 60
    assert pr.falta_para_a_vaga(t(14, 30)) == 0      # longe demais: não segura a máquina
    assert pr.falta_para_a_vaga(t(21, 7)) == 0       # já abriu: é publicação normal


def test_main_espera_e_publica_na_mesma_execucao(monkeypatch, tmp_path):
    import publicar_reels as pr
    passadas, dormiu = [], []
    for k in ('META_PAGE_TOKEN', 'META_PAGE_ID', 'META_IG_ID', 'META_APP_ID'):
        monkeypatch.setenv(k, 'x')
    monkeypatch.delenv('WINDSOR_API_KEY', raising=False)
    monkeypatch.setattr(pr, 'conferir_contas', lambda *a: None)
    monkeypatch.setattr(pr, 'carregar_agenda', lambda *a: [])
    monkeypatch.setattr(pr.meta, '_http', lambda *a: None)
    monkeypatch.setattr(pr, 'publicar', lambda *a, **k: passadas.append(1) or ([('EP', 'ig_reel_1', 'ok')] if len(passadas) > 1 else []))
    monkeypatch.setattr(pr, 'falta_para_a_vaga', lambda agora: 180.0)
    monkeypatch.setattr(pr.time, 'sleep', dormiu.append)
    monkeypatch.setattr(pr.sys, 'argv', ['x', '--banco', str(tmp_path / 'b.db'), '--agenda', 'a.json'])
    from tronqueira import pausa
    monkeypatch.setattr(pausa, 'parar_se_pausado', lambda *a: None)
    assert pr.main() == 0 and len(passadas) == 2 and dormiu == [185.0]
