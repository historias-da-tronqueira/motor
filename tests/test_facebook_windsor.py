"""Facebook pelo Windsor e recuperação do que o aplicativo em modo de desenvolvimento publicou sem ninguém ver."""
import importlib.util
import json
from datetime import timedelta
from pathlib import Path

_s = importlib.util.spec_from_file_location('tpr', Path(__file__).with_name('test_publicar_reels.py'))
t = importlib.util.module_from_spec(_s)
_s.loader.exec_module(t)
pr, Envio, Http, CFG, ITEM, AGORA = t.pr, t.Envio, t.Http, t.CFG, t.ITEM, t.AS_18H10
CORTE = {'episodio': 'EP-0004', 'arquivo': 'corte_2.mp4'}


def _pub(envio, **k):
    return pr.publicar(t._con(), [ITEM], AGORA, CFG, Http(), envio=envio, hashtags=lambda ep: ['#A'],
                       baixar=lambda i, p: p / 'c.mp4', **k)


def test_facebook_sai_pela_via_propria_e_instagram_pela_meta():
    meta, win = Envio(), Envio()
    _pub(meta, por_rede={'fb': win})
    assert [c[0] for c in meta.chamadas] == ['ig'] and [c[0] for c in win.chamadas] == ['fb']


def test_erro_na_via_do_facebook_nao_cai_na_reserva():
    reserva = Envio()
    f = _pub(Envio(), por_rede={'fb': Envio('fb')}, reserva=reserva)
    assert reserva.chamadas == [] and f[1][2].startswith('erro')


def test_invisivel_nao_conta_como_publicado(monkeypatch, tmp_path):
    a = tmp_path / 'i.json'
    a.write_text(json.dumps({'ids': ['0']}), encoding='utf-8')
    monkeypatch.setattr(pr, 'INVISIVEIS', a)
    assert pr.ja_publicados(CFG, Http([], ['um', 'dois']))['fb'] == ['dois']


def test_recuperacao_respeita_folga_limite_do_dia_e_nao_repete(monkeypatch):
    monkeypatch.setattr(pr, 'url_do_corte', lambda it: 'https://x')
    relogio = type('R', (pr.datetime,), {'now': classmethod(lambda c, tz=None: c.fixo.astimezone(tz))})
    monkeypatch.setattr(pr, 'datetime', relogio)
    enviados = []
    via = type('V', (), {'reel_facebook': lambda s, url, texto: enviados.append(texto) or f'F{len(enviados)}'})()
    con, lista = t._con(), [{**CORTE, 'n': n, 'titulo': f'Título {n} fim'} for n in (1, 2, 3, 4)]
    lista[0]['republicado'] = '9'
    cedo = AGORA - timedelta(hours=8)          # 10h10 de Brasília

    def ir(horas, pub=('outro',)):
        relogio.fixo = cedo + timedelta(hours=horas)
        return [f[1:] for f in pr.recuperar_facebook(con, lista, relogio.fixo, via, list(pub), lambda ep: ['#A'])]
    assert ir(0, ()) == []                              # conta ilegível: nada às cegas
    assert ir(0) == [('fb_recup_2', 'ok F1')]
    assert ir(1) == []                                  # folga
    assert ir(3) == [('fb_recup_3', 'ok F2')]
    assert ir(7) == [] and ir(14) == []                 # dois no dia; depois, fora do horário
    assert ir(25, ('titulo 4 fim a historia',)) == []   # já está visível na conta
    assert len(enviados) == 2


def test_registro_diz_a_via_do_facebook(tmp_path):
    r = tmp_path / 'd.md'
    pr.anotar(r, AGORA, [('EP-0004', 'fb_recup_2', 'ok 7'), ('EP-0004', 'ig_reel_2', 'ok 8')], 'Meta direto', 'Windsor API')
    s = r.read_text(encoding='utf-8')
    assert 'corte_2 | facebook (Windsor API, 7)' in s and 'instagram (Meta direto, 8)' in s
