from datetime import date, datetime, timezone

from tronqueira import shorts


def longo(ep, d, vid='v' + 'x' * 10, n=3):
    return {'episodio': ep, 'data': d, 'video_id': vid, 'titulo': f'Longo {ep}',
            'cortes': [{'n': i, 'arquivo': f'corte_{i}.mp4', 'titulo': f'{ep} corte {i}'} for i in range(1, n + 1)]}


AGORA = datetime(2026, 11, 27, 23, 0, tzinfo=timezone.utc)   # 20h em Brasília


def vagas(plano):
    return [(p['episodio'], p['n'], p['dia'], p['hora']) for p in plano]


def test_um_por_dia_ate_28_11_e_dois_por_dia_depois():
    plano = shorts.planejar([longo('EP-0001', date(2026, 11, 27)), longo('EP-0003', date(2026, 11, 28))], {}, AGORA)
    assert vagas(plano) == [
        ('EP-0001', 1, date(2026, 11, 28), '12:00'), ('EP-0001', 2, date(2026, 11, 29), '12:00'),
        ('EP-0001', 3, date(2026, 11, 29), '18:00'), ('EP-0003', 1, date(2026, 11, 30), '12:00'),
        ('EP-0003', 2, date(2026, 11, 30), '18:00'), ('EP-0003', 3, date(2026, 12, 1), '12:00')]
    assert all(p['titulo'].endswith(' #shorts') and not p['enviado'] for p in plano)
    assert plano[4]['instante'] == datetime(2026, 11, 30, 21, 0, tzinfo=timezone.utc)


def test_short_movido_para_as_18h_de_29_11_fica_na_vaga_das_18h():
    ja = {'A #shorts': datetime(2026, 11, 29, 15, 0, tzinfo=timezone.utc), 'B #shorts': datetime(2026, 11, 29, 21, 0, tzinfo=timezone.utc)}
    assert {shorts._vaga(q)[1] for q in ja.values()} == {shorts.HORA, shorts.SEGUNDA_HORA}


def test_nunca_antes_do_pai_mesmo_com_dias_livres():
    plano = shorts.planejar([longo('EP-0009', date(2026, 12, 3), n=1)], {}, AGORA)
    assert (plano[0]['dia'], plano[0]['hora']) == (date(2026, 12, 4), '12:00')


def test_o_que_ja_esta_no_canal_fica_e_ocupa_a_vaga():
    ja = {'EP-0001 corte 1 #shorts': datetime(2026, 11, 28, 15, 0, tzinfo=timezone.utc)}
    plano = shorts.planejar([longo('EP-0001', date(2026, 11, 27))], ja, AGORA)
    assert plano[0]['enviado'] and (plano[0]['dia'], plano[0]['hora']) == (date(2026, 11, 28), '12:00')
    assert [(p['dia'], p['hora']) for p in plano[1:]] == [(date(2026, 11, 29), '12:00'), (date(2026, 11, 29), '18:00')]


def test_vaga_das_18h_ja_ocupada_e_respeitada():
    ja = {'X #shorts': datetime(2026, 12, 1, 21, 0, tzinfo=timezone.utc),      # 1/12 18h
          'Y #shorts': datetime(2026, 12, 1, 15, 0, tzinfo=timezone.utc)}      # 1/12 12h
    plano = shorts.planejar([longo('EP-0003', date(2026, 11, 30), n=2)], ja, AGORA)
    assert vagas(plano) == [('EP-0003', 1, date(2026, 12, 2), '12:00'), ('EP-0003', 2, date(2026, 12, 2), '18:00')]


def test_dia_perdido_vai_para_a_proxima_vaga():
    tarde = datetime(2026, 11, 28, 14, 0, tzinfo=timezone.utc)   # 11h: faltam menos de 3 h para o meio-dia
    plano = shorts.planejar([longo('EP-0001', date(2026, 11, 27), n=1)], {}, tarde)
    assert plano[0]['dia'] == date(2026, 11, 29)


def test_data_sem_hora_vale_como_meio_dia():
    plano = shorts.planejar([longo('EP-0001', date(2026, 11, 27), n=2)], {'EP-0001 corte 1 #shorts': date(2026, 11, 28)}, AGORA)
    assert plano[0]['hora'] == '12:00' and plano[1]['dia'] == date(2026, 11, 29)


def test_fila_respeita_horizonte_limite_e_pai_sem_id():
    lg = [longo('EP-0001', date(2026, 11, 27)), longo('EP-0003', date(2026, 11, 28)), longo('EP-0004', date(2026, 11, 29)),
          longo('EP-0010', date(2026, 11, 30), vid=None)]
    fila = shorts.a_enviar(shorts.planejar(lg, {}, AGORA), AGORA)
    assert len(fila) == shorts.MAX_POR_EXECUCAO and all(p['video_pai'] for p in fila)
    assert max(p['dia'] for p in fila) <= date(2026, 12, 5)


def test_titulo_cabe_em_100_e_descricao_liga_ao_longo():
    assert len(shorts.titulo_short('x' * 150)) == 100
    assert 'https://youtu.be/abc' in shorts.descricao_short('Longo', 'abc')


def test_chave_identifica_o_corte_mesmo_com_titulo_mudado():
    assert shorts.chave_short('EP-0012', 2) == 'tronqueira-ep-0012-c2'
    assert shorts.da_chave('tronqueira-ep-0012-c2') == ('EP-0012', 2)
    assert shorts.chave_de_tags(['xangô', 'shorts', 'tronqueira-ep-0012-c2']) == 'tronqueira-ep-0012-c2'
    por_chave = {'tronqueira-ep-0001-c1': datetime(2026, 11, 28, 15, 0, tzinfo=timezone.utc)}
    plano = shorts.planejar([longo('EP-0001', date(2026, 11, 27))], {}, AGORA, por_chave)   # título no canal é outro
    assert plano[0]['enviado'] and plano[0]['chave'] == 'tronqueira-ep-0001-c1'
    assert not plano[1]['enviado'] and (plano[1]['dia'], plano[1]['hora']) == (date(2026, 11, 29), '12:00')


def test_titulo_repetido_sem_chave_vai_para_quarentena_e_nao_e_reenviado():
    lg = [longo('EP-0001', date(2026, 11, 27), n=1), longo('EP-0003', date(2026, 11, 27), n=1)]
    for x in lg:
        x['cortes'][0]['titulo'] = 'O preço do raio'
    ja = {'O preço do raio #shorts': datetime(2026, 11, 28, 15, 0, tzinfo=timezone.utc)}
    plano = shorts.planejar(lg, ja, AGORA)
    assert all(p.get('quarentena') and not p['enviado'] for p in plano)
    assert shorts.a_enviar(plano, AGORA) == []


def test_recusado_pelo_youtube_fica_em_quarentena():
    plano = shorts.planejar([longo('EP-0001', date(2026, 11, 27), n=2)], {}, AGORA,
                            recusados={'tronqueira-ep-0001-c1'})
    assert 'recusou' in plano[0]['quarentena'] and plano[1]['dia'] == date(2026, 11, 28)
    assert [p['n'] for p in shorts.a_enviar(plano, AGORA)] == [2]


def test_separar_envios_e_etiquetar_preserva_o_snippet():
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts import publicar_shorts as P
    sn = {'title': 'EP-0001 corte 1 #shorts', 'description': 'A história completa...', 'tags': ['xangô', 'shorts'],
          'categoryId': '22', 'defaultLanguage': 'pt-BR', 'defaultAudioLanguage': 'pt-BR', 'publishedAt': 'x',
          'thumbnails': {}}
    vids = [{'id': 'A', 'snippet': sn, 'status': {'uploadStatus': 'processed', 'publishAt': '2026-11-28T15:00:00Z'}},
            {'id': 'B', 'snippet': {'title': 'Novo #shorts', 'tags': ['tronqueira-ep-0001-c2']},
             'status': {'uploadStatus': 'processed', 'publishAt': '2026-11-29T15:00:00Z'}},
            {'id': 'C', 'snippet': {'title': 'Recusado #shorts', 'tags': ['tronqueira-ep-0001-c3']},
             'status': {'uploadStatus': 'rejected'}}]
    ocupados, por_chave, recusados = P.separar_envios(vids)
    assert list(ocupados) == ['EP-0001 corte 1 #shorts'] and list(por_chave) == ['tronqueira-ep-0001-c2']
    assert recusados == {'tronqueira-ep-0001-c3'}
    plano = shorts.planejar([longo('EP-0001', date(2026, 11, 27))], ocupados, AGORA, por_chave, recusados)
    assert [p['enviado'] for p in plano] == [True, True, False] and plano[2].get('quarentena')

    enviados = []

    class Http:
        def put(self, url, params, timeout, headers, data):
            import json
            corpo = json.loads(data)
            enviados.append(corpo)

            class R:
                def raise_for_status(self):
                    pass

                def json(self):
                    return {'snippet': corpo['snippet']}
            return R()

    feitos = P.etiquetar('tk', vids, plano, simular=False, http=Http())
    assert feitos == [{'video_id': 'A', 'chave': 'tronqueira-ep-0001-c1', 'titulo': 'EP-0001 corte 1 #shorts'}]
    novo = enviados[0]['snippet']
    assert novo['description'] == sn['description'] and novo['title'] == sn['title'] and novo['categoryId'] == '22'
    assert novo['tags'] == ['xangô', 'shorts', 'tronqueira-ep-0001-c1'] and 'publishedAt' not in novo
    assert P.etiquetar('tk', vids, plano, simular=True, http=None) and len(enviados) == 1   # simular não grava


def test_estoque_conta_dias_a_dois_por_dia_e_rendimento():
    lg = [longo('EP-0001', date(2026, 11, 27), n=3), longo('EP-0002', date(2026, 11, 29), n=2)]
    por_chave = {'tronqueira-ep-0001-c1': datetime(2026, 11, 28, 15, 0, tzinfo=timezone.utc)}   # já no canal, futuro
    plano = shorts.planejar(lg, {}, AGORA, por_chave)
    est = shorts.estoque(plano, lg, AGORA)
    # AGORA é 27/11: o dia seguinte ainda é de 1 Short por dia (2 por dia desde 29/11)
    assert est['enviados'] == 1 and est['prontos'] == 4 and est['por_dia'] == 1
    assert est['dias_total'] == 5.0 and not est['abaixo_do_minimo'] and est['rendimento'] == 2.5
    poucos = shorts.estoque(plano[:2], lg, AGORA)
    assert poucos['dias_total'] == 2.0 and poucos['abaixo_do_minimo']


def test_alerta_de_estoque_abre_uma_vez_e_fecha_quando_recupera():
    import json as _j
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from scripts import publicar_shorts as P
    chamadas, abertas = [], []

    def gh(*a, **k):
        chamadas.append(a)
        if a[0].endswith('issues?state=open&per_page=50'):
            return _j.dumps(abertas)
        return '{}'
    baixo = {'dias_total': 2.0, 'enviados': 2, 'prontos': 2, 'por_dia': 2, 'rendimento': 3.0, 'abaixo_do_minimo': True}
    assert P.alertar_estoque(baixo, gh) == 'aberta'
    abertas.append({'number': 9, 'title': P.TITULO_ALERTA})
    assert P.alertar_estoque(baixo, gh) is None                       # já aberta: não duplica
    assert P.alertar_estoque({**baixo, 'dias_total': 5.0, 'abaixo_do_minimo': False}, gh) == 'fechada'
    assert any('state=closed' in x for c in chamadas for x in c)
