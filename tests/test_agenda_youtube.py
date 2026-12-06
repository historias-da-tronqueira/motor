import io
import json
import unittest
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from scripts import verificar_contas
from tronqueira import agenda_youtube as agenda, contas

CANAL = contas.CANAL_ID
VID = 'a1234567890'
VID2 = 'b1234567890'
TITULO = 'Zé Pelintra apostou a palavra contra a Morte'
PAUTA = {'episodio': 'EP-0003', 'titulos': [TITULO], 'previsto_utc': '2026-11-27T22:00:00+00:00'}
CANAIS = {'items': [{'id': CANAL, 'contentDetails': {'relatedPlaylists': {'uploads': 'UPLOADS'}}}]}
YT = {nome: 'teste' for nome in ('YT_CLIENT_ID', 'YT_CLIENT_SECRET', 'YT_REFRESH_TOKEN')}


def video(vid=VID, titulo=TITULO, canal=CANAL, **status):
    return {'id': vid, 'snippet': {'channelId': canal, 'title': titulo}, 'status': status}


def pagina(*ids, proxima=None):
    r = {'items': [{'contentDetails': {'videoId': vid}} for vid in ids]}
    if proxima:
        r['nextPageToken'] = proxima
    return r


class Agenda(unittest.TestCase):
    def test_visibilidade_e_datas_equivalentes(self):
        for estado, status in [
            ('privado', {'privacyStatus': 'private'}),
            ('publico', {'privacyStatus': 'public'}),
            ('nao_listado', {'privacyStatus': 'unlisted'}),
            ('agendado', {'privacyStatus': 'private', 'publishAt': '2026-11-27T19:00:00-03:00'}),
            ('data_divergente', {'privacyStatus': 'private', 'publishAt': '2026-11-24T22:00:00Z'}),
            ('inconclusivo', {'privacyStatus': 'private', 'publishAt': 'sem fuso'}),
            ('envio_indisponivel', {'privacyStatus': 'private', 'uploadStatus': 'rejected'}),
        ]:
            with self.subTest(estado=estado):
                consultar = Mock(return_value={'items': [video(titulo='Renomeado', **status)]})
                r = agenda.conferir({**PAUTA, 'video_id': VID}, CANAL, consultar)
                self.assertEqual((r['estado'], r['video_id']), (estado, VID))
                self.assertEqual([c.args[0] for c in consultar.call_args_list], ['videos'])

    def test_id_de_outro_canal_nao_vira_prova(self):
        for retorno in ([], [video(canal='outro')], [video(VID2)], None):
            consultar = Mock(return_value={'items': retorno})
            r = agenda.conferir({**PAUTA, 'video_id': VID}, CANAL, consultar)
            self.assertEqual(r['estado'], 'inconclusivo')
        consultar = Mock()
        r = agenda.conferir({**PAUTA, 'video_id': '../../outro'}, CANAL, consultar)
        self.assertEqual(r['estado'], 'inconclusivo')
        consultar.assert_not_called()

    def test_paginacao_e_titulo_alternativo_no_canal(self):
        consultar = Mock(side_effect=[CANAIS, pagina(VID, proxima='segunda'), {'items': [video(titulo='Outra')]},
                                      pagina(VID2), {'items': [video(VID2, 'Título alternativo', privacyStatus='private')]}])
        r = agenda.conferir({**PAUTA, 'titulos': [TITULO, 'Título alternativo']}, CANAL, consultar)
        self.assertEqual((r['estado'], r['video_id']), ('privado', VID2))
        self.assertEqual(consultar.call_args_list[3].args[1]['pageToken'], 'segunda')

    def test_sem_envios_e_resposta_incompleta(self):
        for respostas, estado in [([CANAIS, pagina()], 'nao_localizado'),
                                   ([CANAIS, {'pageInfo': {'totalResults': 0}}], 'nao_localizado'),
                                   ([CANAIS, {}], 'inconclusivo'),
                                   ([CANAIS, pagina(VID), {'items': []}], 'inconclusivo'),
                                   ([CANAIS, pagina(proxima='x'), pagina(proxima='x')], 'inconclusivo')]:
            with self.subTest(estado=estado):
                self.assertEqual(agenda.conferir(PAUTA, CANAL, Mock(side_effect=respostas))['estado'], estado)

    def test_homonimos_preservam_ambiguidade(self):
        consultar = Mock(side_effect=[CANAIS, pagina(VID, VID2), {'items': [video(), video(VID2)]}])
        r = agenda.conferir(PAUTA, CANAL, consultar)
        self.assertEqual(r['estado'], 'homonimos')
        self.assertNotIn('video_id', r)

    def test_youtube_procura_na_conta_se_a_playlist_nao_existe(self):
        corpo = {'error': {'errors': [{'reason': 'playlistNotFound'}]}}
        nao_encontrada = HTTPError('https://exemplo', 404, '', {}, io.BytesIO(json.dumps(corpo).encode()))
        analytics = {'columnHeaders': [{'name': 'views'}, {'name': 'estimatedMinutesWatched'}]}
        with (patch.object(contas.youtube, 'token', return_value='teste'),
              patch.object(contas.youtube, 'meu_canal', return_value={'id': CANAL}),
              patch.object(contas.youtube, 'get', side_effect=[analytics, CANAIS, nao_encontrada, {'items': []}]) as get):
            r = contas.verificar_youtube(YT, PAUTA)
        self.assertEqual(r['canal']['estado'], 'ok')
        self.assertEqual(r['analytics']['estado'], 'ok')
        self.assertEqual(r['agenda_youtube']['estado'], 'nao_localizado')
        self.assertEqual(get.call_args.args[1]['forMine'], 'true')
        self.assertEqual(r['agenda_youtube']['consulta'], 'busca do titular')

    def test_erro_na_agenda_nao_afeta_identidade_ou_analytics(self):
        corpo = {'error': {'errors': [{'reason': 'quotaExceeded'}]}}
        quota = HTTPError('https://exemplo', 403, '', {}, io.BytesIO(json.dumps(corpo).encode()))
        analytics = {'columnHeaders': [{'name': 'views'}, {'name': 'estimatedMinutesWatched'}]}
        with (patch.object(contas.youtube, 'token', return_value='teste'),
              patch.object(contas.youtube, 'meu_canal', return_value={'id': CANAL}),
              patch.object(contas.youtube, 'get', side_effect=[analytics, CANAIS, quota])):
            r = contas.verificar_youtube(YT, PAUTA)
        self.assertEqual([r[k]['estado'] for k in ('canal', 'analytics', 'agenda_youtube')], ['ok', 'ok', 'transitorio'])

    def test_canal_errado_impede_busca_por_titulo(self):
        with (patch.object(contas.youtube, 'token', return_value='teste'),
              patch.object(contas.youtube, 'meu_canal', return_value={'id': 'outro'}),
              patch.object(contas.youtube, 'get') as get):
            r = contas.verificar_youtube(YT, PAUTA)
        self.assertEqual(r['agenda_youtube']['estado'], 'depende')
        get.assert_not_called()

    def test_horario_local_selecao_e_manifesto_antigo(self):
        with TemporaryDirectory() as pasta, patch.object(verificar_contas, 'RAIZ', Path(pasta)):
            docs = Path(pasta) / 'docs'
            (docs / 'lote').mkdir(parents=True)
            (docs / 'calendario_lancamento.json').write_text(json.dumps([{'episodio': 'EP-0003', 'data': '2026-11-27'}]))
            (docs / 'lote/MANIFESTO_EP-0003.json').write_text(json.dumps({'episodio': 'EP-0003', 'titulo': TITULO,
                 'agenda': [{'item': 'longo', 'utc': '2026-11-24T22:00:00Z'}]}))
            antes = verificar_contas.proxima_pauta(datetime(2026, 11, 27, 21, 59, tzinfo=timezone.utc))
            depois = verificar_contas.proxima_pauta(datetime(2026, 11, 27, 22, 1, tzinfo=timezone.utc))
        self.assertEqual(antes['previsto_utc'], PAUTA['previsto_utc'])
        self.assertTrue(antes['manifesto_diverge'])
        self.assertIsNone(depois)

    def test_reutiliza_id_so_no_mesmo_episodio(self):
        antiga = {'proximo_no_calendario': {'episodio': 'EP-0003', 'leitura_youtube': {'video_id': VID}}}
        mockmeta = {k: contas.resultado('depende', '') for k in ('pagina', 'vinculo', 'perfil', 'app')}
        mockyt = {k: contas.resultado('depende', '') for k in ('canal', 'analytics', 'agenda_youtube')}
        for ep, esperado in [('EP-0003', VID), ('EP-0004', None)]:
            with (patch.object(verificar_contas, 'proxima_pauta', return_value={**PAUTA, 'episodio': ep}),
                  patch.object(verificar_contas, 'verificar_meta', return_value=mockmeta),
                  patch.object(verificar_contas, 'verificar_youtube', return_value=mockyt) as yt):
                verificar_contas.relatorio(datetime.now(timezone.utc), antiga)
            self.assertEqual(yt.call_args.args[1].get('video_id'), esperado)


if __name__ == '__main__':
    unittest.main()
