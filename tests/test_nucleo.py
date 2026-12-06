import json
import zipfile
from pathlib import Path

import pytest

from tronqueira.db import conectar
from tronqueira.acervo import importar_lote, importar_pautas, PacoteRecusado
from tronqueira.estados import mudar_estado, TransicaoInvalida
from tronqueira import livro_caixa as lc
from tronqueira.portao_fontes import avaliar, carregar_claims, descricao_fontes, autores_da_pauta, limpar_proposicao

RAIZ = Path(__file__).resolve().parents[1]
LOTES = RAIZ / 'fila_p' / 'lotes_aceitos'


@pytest.fixture
def con(tmp_path):
    c = conectar(str(tmp_path / 't.db'))
    importar_pautas(c, RAIZ / 'data' / 'pautas.jsonl')
    importar_lote(c, LOTES / 'lote01_aceito.zip', '01')
    importar_lote(c, LOTES / 'lote02_aceito.zip', '02')
    return c


def novo_episodio(con, pauta='E43', ep='EP-0001'):
    con.execute("INSERT INTO episodes (episode_id, pauta_id, state, created_at, updated_at) VALUES (?,?, 'PAUTA', 'x', 'x')", (ep, pauta))
    con.commit()
    return ep


# ---------------- acervo ----------------

def test_importa_os_dois_lotes(con):
    n = lambda t: con.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]
    ids_esperados = sorted(
        json.loads(linha)['pauta_id']
        for linha in (RAIZ / 'data' / 'pautas.jsonl').read_text(encoding='utf-8').splitlines()
        if linha.strip()
    )
    ids_importados = sorted(linha[0] for linha in con.execute('SELECT pauta_id FROM topics'))
    assert ids_esperados, 'O catálogo de pautas não pode estar vazio'
    assert ids_importados == ids_esperados
    assert n('sources') == 27 + 29 and n('claims') == 66 + 63 and n('pauta_verdicts') == 10


def test_importa_lote03_fichas(con):
    importar_lote(con, LOTES / 'lote03_aceito.zip', '03')
    assert con.execute("SELECT COUNT(*) FROM claims WHERE claim_id LIKE 'CLM-E05-%'").fetchone()[0] >= 6
    assert con.execute("SELECT category FROM topics WHERE pauta_id='E07'").fetchone()[0] == 'Ficção com entidade'


def test_importa_lote04_obra_autoral(con):
    importar_lote(con, LOTES / 'lote04_aceito.zip', '04')
    autorais = con.execute("SELECT claim_id FROM claims WHERE narrative_origin='obra_autoral' AND protected_narrative=1").fetchall()
    assert [r[0] for r in autorais] == ['CLM-I06-013']


def test_reimportar_nao_duplica(con):
    importar_lote(con, LOTES / 'lote01_aceito.zip', '01')
    assert con.execute('SELECT COUNT(*) FROM claims').fetchone()[0] == 129


def test_veredito_da_pesquisa_manda_na_categoria(con):
    assert con.execute("SELECT category FROM topics WHERE pauta_id='E26'").fetchone()[0] == 'Ficção com entidade'


def test_pacote_invalido_e_recusado(con, tmp_path):
    ruim = tmp_path / 'ruim.zip'
    with zipfile.ZipFile(ruim, 'w') as z:
        z.writestr('source_records.jsonl', '{"source_id": "SRC-L09-001", "url": "", "strength": "forte"}\n')
        z.writestr('evidence_spans.jsonl', '')
        z.writestr('claim_records.jsonl', '')
        z.writestr('pauta_verdicts.jsonl', '')
    with pytest.raises(PacoteRecusado):
        importar_lote(con, ruim, '09')


# ---------------- estados ----------------

def test_fluxo_normal_volta_e_falha(con):
    ep = novo_episodio(con)
    for s in ['APROVADA', 'PESQUISA', 'ROTEIRO', 'REVISADO']:
        mudar_estado(con, ep, s)
    mudar_estado(con, ep, 'ROTEIRO', 'revisor reprovou')        # volta permitida
    mudar_estado(con, ep, 'FALHA', '3 tentativas')
    with pytest.raises(TransicaoInvalida):
        mudar_estado(con, ep, 'RENDER', 'retomada pulando etapa')
    mudar_estado(con, ep, 'ROTEIRO', 'retomada')
    assert con.execute('SELECT COUNT(*) FROM episode_events WHERE episode_id=?', (ep,)).fetchone()[0] == 7


def test_pulo_de_etapa_e_proibido(con):
    ep = novo_episodio(con)
    with pytest.raises(TransicaoInvalida):
        mudar_estado(con, ep, 'RENDER')


# ---------------- livro-caixa ----------------

def test_operacao_ok_nao_cobra_duas_vezes(con):
    chamadas = []
    for _ in range(2):
        with lc.operacao(con, 'EP-1:S01:tts:v1', 'google_tts', 3) as op:
            if op.resultado_existente:
                continue
            chamadas.append(1)
            op.concluir(2, 'r2://audio/s01.wav')
    assert chamadas == [1]
    assert con.execute('SELECT SUM(cost_cents) FROM cost_events').fetchone()[0] == 2


def test_falha_incerta_bloqueia_ate_reconciliar(con):
    with pytest.raises(TimeoutError):
        with lc.operacao(con, 'EP-1:S02:img:v1', 'gemini_image', 5):
            raise TimeoutError('rede caiu depois de enviar')
    with pytest.raises(lc.OperacaoIncerta):
        with lc.operacao(con, 'EP-1:S02:img:v1', 'gemini_image', 5):
            pass
    lc.reconciliar(con, 'EP-1:S02:img:v1', cobrado=False)
    with lc.operacao(con, 'EP-1:S02:img:v1', 'gemini_image', 5) as op:
        op.concluir(4, 'r2://img/s02.png')
    row = con.execute("SELECT status, attempts FROM operations WHERE op_id='EP-1:S02:img:v1'").fetchone()
    assert row['status'] == 'ok' and row['attempts'] == 2


def test_recusa_nao_cobrada_pode_repetir(con):
    with pytest.raises(lc.ErroNaoCobrado):
        with lc.operacao(con, 'EP-1:roteiro:v1', 'gemini', 10):
            raise lc.ErroNaoCobrado('HTTP 429')
    with lc.operacao(con, 'EP-1:roteiro:v1', 'gemini', 10) as op:
        op.concluir(7, 'script:EP-1-R1')


def test_teto_por_video_para_a_producao(con):
    with lc.operacao(con, 'EP-1:a', 'x', 1150) as op:
        op.concluir(1150)
    with pytest.raises(lc.TetoAtingido, match='por vídeo'):
        with lc.operacao(con, 'EP-1:b', 'x', 60):
            pass
    assert con.execute("SELECT COUNT(*) FROM operations WHERE op_id='EP-1:b'").fetchone()[0] == 0


# ---------------- portão de fontes (v2: blocos audiovisuais) ----------------

def bloco(narracao, fontes=None, legenda=None, imagem='rua escura, luz de vela', ordem=1):
    return {'ordem': ordem, 'funcao': 'apresentacao', 'narracao': narracao, 'som': 'tambor grave',
            'tela': {'imagem': imagem, 'legenda': legenda, 'movimento': 'zoom_in'}, 'fontes': fontes or []}


def rot(pauta, categoria, *blocos):
    return {'episode_id': 'EP-T', 'pauta_id': pauta, 'categoria': categoria, 'blocos': list(blocos)}


def regras(r):
    return [e['regra'] for e in r['erros']]


def test_fato_apoiado_passa_sem_dizer_a_fonte(con):
    r = avaliar(rot('E43', 'Interpretação de autor ou corrente',
                    bloco('Naquela noite de domingo, Cacilda de Assis entrou no palco do Chacrinha. Depois, ainda foi '
                          'ao programa de Flávio Cavalcanti, na Tupi.', ['CLM-E43-002'], legenda='Rio de Janeiro · 1971'),
                    bloco('O auditório inteiro prendeu a respiração.', ordem=2)), carregar_claims(con))
    assert r['ok'], r
    assert r['claims_usadas'] == ['CLM-E43-002']


def test_data_de_evento_real_sem_fonte_e_reprovada(con):
    na_fala = avaliar(rot('E43', 'Interpretação de autor ou corrente',
                          bloco('Em 1971, o governo tirou os programas do ar.')), carregar_claims(con))
    na_legenda = avaliar(rot('E43', 'Interpretação de autor ou corrente',
                             bloco('O governo tirou os programas do ar.', legenda='setembro de 1971')), carregar_claims(con))
    assert regras(na_fala) == ['R1'] and regras(na_legenda) == ['R1']


def test_cena_livre_sem_fonte_passa(con):
    r = avaliar(rot('E43', 'Interpretação de autor ou corrente',
                    bloco('A fumaça do charuto subiu devagar. Ninguém no estúdio teve coragem de olhar para o lado.')),
                carregar_claims(con))
    assert r['ok'], r


def test_bloco_sem_imagem_ou_sem_fala(con):
    r = avaliar(rot('E43', 'Interpretação de autor ou corrente', bloco('Silêncio.', imagem='')), carregar_claims(con))
    assert regras(r) == ['R0']


def test_claim_inexistente_e_sem_apoio(con):
    claims = carregar_claims(con)
    r1 = avaliar(rot('E43', 'Interpretação de autor ou corrente', bloco('Tudo mudou.', ['CLM-E43-999'])), claims)
    r2 = avaliar(rot('E43', 'Interpretação de autor ou corrente',
                     bloco('Os programas foram suspensos por ato do governo.', ['CLM-E43-010'])), claims)
    assert regras(r1) == ['R1'] and regras(r2) == ['R3']


def test_versao_de_uma_casa_exige_jeito_oral(con):
    claims = carregar_claims(con)
    sem = avaliar(rot('E25', 'Interpretação de autor ou corrente',
                      bloco('As cores de Maria Padilha são vermelho e preto.', ['CLM-E25-011'])), claims)
    com = avaliar(rot('E25', 'Interpretação de autor ou corrente',
                      bloco('Em algumas casas, se diz que as cores de Maria Padilha são vermelho e preto.', ['CLM-E25-011'])), claims)
    assert regras(sem) == ['R5'] and com['ok'], com


def test_contestada_exige_versoes(con):
    claims = carregar_claims(con)
    seca = avaliar(rot('E26', 'Ficção com entidade',
                       bloco('Maria Mulambo usa panos simples e rosas.', ['CLM-E26-012'])), claims)
    oral = avaliar(rot('E26', 'Ficção com entidade',
                       bloco('Há quem diga que ela aparece de panos simples e rosas; outros contam de outro jeito.', ['CLM-E26-012'])), claims)
    assert regras(seca) == ['R3'] and oral['ok'], oral


def test_suicidio_sem_detalhe_grafico(con):
    claims = carregar_claims(con)
    grafico = avaliar(rot('I05', 'Itã documentado',
                          bloco('Contam que Xangô subiu na árvore e se enforcou com uma corda.', ['CLM-I05-003'])), claims)
    sobrio = avaliar(rot('I05', 'Itã documentado',
                         bloco('Contam que, abandonado pelos seus, o rei pôs fim à própria vida em Koso.', ['CLM-I05-003'])), claims)
    assert 'R7' in regras(grafico) and sobrio['ok'], sobrio


def test_ficcao_nao_atribui_a_tradicao(con):
    r = avaliar(rot('E26', 'Ficção com entidade', bloco('Os terreiros contam que ela vivia num palácio.')), carregar_claims(con))
    assert regras(r) == ['R8']


def test_obra_autoral_so_mencao_curta(con):
    claims = carregar_claims(con)
    claims['CLM-E26-900'] = {'pauta_id': 'E26', 'status': 'attested', 'narrative_use': 'atribuir', 'sensitivity': None,
                             'protected_narrative': 1, 'narrative_origin': 'obra_autoral'}
    longa = ' '.join(['Contam que Rosa Maria fugiu de Alagoas com o amado'] * 4)
    curta = 'Há quem conte a vida dela de outro jeito, num livro de Umbanda.'
    r1 = avaliar(rot('E26', 'Ficção com entidade', bloco(longa, ['CLM-E26-900'])), claims)
    r2 = avaliar(rot('E26', 'Ficção com entidade', bloco(curta, ['CLM-E26-900'])), claims)
    assert 'R6' in regras(r1) and r2['ok'], r2


@pytest.mark.parametrize('texto', [
    'Os estudos acadêmicos relatam pressão do governo sobre os programas.',
    'Segundo o livro, Ogum voltou a Irê.',
    'Um pesquisador encontrou os documentos da época.',
])
def test_fala_de_aula_e_proibida(con, texto):
    r = avaliar(rot('E43', 'Interpretação de autor ou corrente', bloco(texto)), carregar_claims(con))
    assert 'R11' in regras(r)


@pytest.mark.parametrize('texto', ['Fica comigo até o fim.', 'Se inscreva para ouvir a próxima.'])
def test_narrador_nao_conversa_com_o_ouvinte(con, texto):
    r = avaliar(rot('E43', 'Interpretação de autor ou corrente', bloco(texto)), carregar_claims(con))
    assert regras(r) == ['R12']


def test_mito_recolhido_pode_ser_recontado_sem_dizer_quem_recolheu(con):
    claims = carregar_claims(con)
    assert claims['CLM-I04-001']['narrative_origin'] == 'tradicao_recolhida'
    recontado = ('Contam que Ogum voltou a Irê depois da guerra e encontrou a cidade em silêncio. Era dia de resguardo. '
                 'Ele não sabia. Tomou o silêncio por desprezo, e a espada falou antes dele.')
    r = avaliar(rot('I04', 'Itã documentado', bloco(recontado, ['CLM-I04-001'])), claims)
    assert r['ok'], r


def test_fonte_de_outra_pauta_reprova(con):
    # auditoria S03-03: a afirmação de outra história não sustenta esta (antes era só aviso)
    r = avaliar(rot('E25', 'Interpretação de autor ou corrente',
                    bloco('Cacilda de Assis entrou no palco do Chacrinha.', ['CLM-E43-002'])), carregar_claims(con))
    assert not r['ok'] and r['erros'][0]['regra'] == 'R2'


def test_descricao_do_video_lista_as_fontes(con):
    d = descricao_fontes(con, ['CLM-E43-002'])
    assert d.startswith('Fontes desta história:') and 'https://' in d
    assert descricao_fontes(con, []) == ''


def test_nome_de_autor_na_fala_e_citar_a_fonte(con):
    importar_lote(con, LOTES / 'lote03_aceito.zip', '03')
    autores = autores_da_pauta(con, 'I05')
    assert 'Johnson' in autores
    r = avaliar(rot('I05', 'Itã documentado', bloco('Na versão de Johnson, o rei perdeu os seus.')), carregar_claims(con), autores)
    assert regras(r) == ['R13']
    assert 'R11' in regras(avaliar(rot('I05', 'Itã documentado', bloco('Assim foi registrado, nas palavras de quem viu.')),
                                   carregar_claims(con), autores))


def test_sobrenome_de_autor_que_e_personagem_real_fica_liberado(con):
    # "Castro" é autor do artigo e também José de Almeida Castro, executivo real da história
    assert 'Castro' not in autores_da_pauta(con, 'E43')


@pytest.mark.parametrize('antes,depois', [
    ('Samuel Johnson registra um preparado com o qual Xangô teria atraído raio.', 'Um preparado com o qual Xangô teria atraído raio.'),
    ('Na versão registrada por Johnson, Xangô perdeu o apoio dos seguidores.', 'Xangô perdeu o apoio dos seguidores.'),
    ('O estudo descreve apresentações por volta das 19h.', 'Apresentações por volta das 19h.'),
    ('A fórmula Obá kò so aparece em Prandi e Vallado ligada à contestação.', 'A fórmula Obá kò so aparece ligada à contestação.'),
    ('Estudo identifica Walter Clark e José de Almeida Castro no acordo.', 'Walter Clark e José de Almeida Castro no acordo.'),
])
def test_dossie_tira_a_moldura_da_pesquisa(antes, depois):
    assert limpar_proposicao(antes, ['Johnson', 'Prandi', 'Vallado']) == depois


@pytest.mark.parametrize('texto', ['E é aí que contam que Xangô morreu por enforcamento.',
                                   'Obá kò so, gritou. O rei não se enforcou.'])
def test_metodo_de_suicidio_nunca_e_dito_mesmo_sem_fonte(con, texto):
    r = avaliar(rot('I05', 'Itã documentado', bloco(texto)), carregar_claims(con))
    assert 'R14' in regras(r)


def test_suicidio_sem_metodo_passa(con):
    r = avaliar(rot('I05', 'Itã documentado', bloco('Contam que ali o rei pôs fim à própria vida. Obá kò so: o rei não morreu.')),
                carregar_claims(con))
    assert r['ok'], r


def test_copia_de_livro_em_site_de_terceiros_nao_vira_link():
    from tronqueira.portao_fontes import _sem_link
    assert _sem_link('https://es.scribd.com/document/426472094/candomble-da-bahia')
    assert not _sem_link('https://www.scielo.br/j/ides/a/x')


@pytest.mark.parametrize('texto', ['Xangô perdeu a força que tinha.', 'O raio veio com toda a força do céu.'])
def test_forca_com_cedilha_nao_e_metodo(con, texto):
    r = avaliar(rot('I05', 'Itã documentado', bloco(texto)), carregar_claims(con))
    assert 'R14' not in regras(r)


def test_forca_instrumento_e_metodo(con):
    r = avaliar(rot('I05', 'Itã documentado', bloco('Levaram o rei até a forca.')), carregar_claims(con))
    assert 'R14' in regras(r)


def test_teto_ajustado_no_modulo_vale_na_hora(tmp_path, monkeypatch):
    from tronqueira import livro_caixa
    from tronqueira.db import conectar
    con = conectar(str(tmp_path / 't.db'))
    with pytest.raises(livro_caixa.TetoAtingido):
        livro_caixa.checar_teto(con, 1300, episodio='EP-1')   # R$ 13 passa do teto de R$ 12 por vídeo
    monkeypatch.setattr(livro_caixa, 'TETO_VIDEO_CENTAVOS', 1400)
    livro_caixa.checar_teto(con, 1300, episodio='EP-1')        # com o teto ajustado no módulo, passa



def test_teto_por_video_separa_episodios(tmp_path):
    from tronqueira import livro_caixa
    from tronqueira.db import conectar
    con = conectar(str(tmp_path / 't.db'))
    with livro_caixa.operacao(con, 'EP-0091:img:b01', 'gemini', 600) as op:
        op.concluir(600)
    with pytest.raises(livro_caixa.TetoAtingido, match='por vídeo'):
        with livro_caixa.operacao(con, 'EP-0091:img:b02', 'gemini', 700):
            pass
    with livro_caixa.operacao(con, 'EP-0010:img:b01', 'gemini', 500) as op:   # outro vídeo, outro teto
        op.concluir(500)


def test_banco_de_producao_reimporta_sem_perder_episodios(tmp_path):
    from tronqueira.estado import abrir_producao, resumo_de_gastos
    from tronqueira import livro_caixa
    caminho = tmp_path / 'prod.db'
    con = abrir_producao(caminho)
    con.execute("INSERT INTO episodes (episode_id, pauta_id, state, created_at, updated_at) VALUES ('EP-0001','E43','PAUTA','t','t')")
    con.commit()
    with livro_caixa.operacao(con, 'EP-0001:img:b01', 'gemini', 20) as op:
        op.concluir(20)
    con.close()
    con = abrir_producao(caminho)                      # segunda execução: reimporta pautas e lotes
    assert con.execute('SELECT COUNT(*) FROM episodes').fetchone()[0] == 1
    assert con.execute("SELECT COUNT(*) FROM topics WHERE pauta_id='E33'").fetchone()[0] == 1
    r = resumo_de_gastos(con)
    assert r['mes_centavos'] == 20 and r['por_episodio_centavos'] == {'EP-0001': 20}


def test_volta_de_validado_para_midia():
    from tronqueira.estados import permitida
    assert permitida('VALIDADO', 'MIDIA') and not permitida('VALIDADO', 'ROTEIRO')


def test_excecao_de_teto_por_video():
    from tronqueira import livro_caixa
    assert livro_caixa.TETO_VIDEO_EXCECOES.get('EP-0004') == 1550 and 'EP-0005' not in livro_caixa.TETO_VIDEO_EXCECOES


def test_capa_de_chuva_nao_e_texto_na_imagem():
    from tronqueira.execucao import TEXTO_NA_IMAGEM
    assert not TEXTO_NA_IMAGEM.search('um guarda noturno de capa de chuva')
    assert TEXTO_NA_IMAGEM.search('a capa de revista na banca')
