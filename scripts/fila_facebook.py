"""Mostra o que agendar na Página do Facebook, sem repetir. Só lê; quem agenda é a sessão, pelo Windsor.

    fila_facebook.py --inicio AAAA-MM-DD [--dias 14] [--legendas]
    fila_facebook.py --gravar EP-XXXX N AAAA-MM-DDTHH:MM:SSZ ID      registra o que foi agendado

Por que: o que o aplicativo próprio publica na Página só aparece para quem tem função nele (data/facebook_invisiveis.json)
e o motor não tem a chave do Windsor. A ação create_video_post do Windsor agenda até 29 dias à frente, então a Página
fica abastecida sem execução diária. data/facebook_agenda.json guarda o que o público já viu e o que está agendado; é a
única guarda contra repetição, por isso o --gravar vem logo depois de cada agendamento.
Vagas: 12h07 e 18h07 de Brasília. Em cada uma entra o corte do plano dos Shorts; se a Página já tem, entra um do acervo,
entidades primeiro e sem o mesmo episódio nas duas vagas vizinhas."""
import argparse
import json
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / 'scripts'))
AGENDA = RAIZ / 'data' / 'facebook_agenda.json'
VAGAS = ('12:00', '18:00')
DIAS_MAX = 28
ENTIDADES = ('EP-0003', 'EP-0004', 'EP-0005', 'EP-0008', 'EP-0009', 'EP-0013', 'EP-0015', 'EP-0026', 'EP-0031',
             'EP-0033', 'EP-0034', 'EP-0036')      # pombagiras, exus e malandragem: o que mais rende na Página
FORA = ('EP-0018',)      # imagem de Tiriri fora do respeito pedido: não volta sem refazer


def cortes_conhecidos(*listas) -> dict:
    """{(ep, n): item}, na ordem em que as listas vêm (a primeira vale)."""
    saida = {}
    for i in (x for l in listas for x in l):
        if i.get('arquivo') and i.get('titulo'):
            saida.setdefault((i['episodio'], int(i['n'])), i)
    return saida


def montar(plano: list, manual: list, agenda: dict, inicio: date, dias: int, agora: datetime) -> list:
    from publicar_reels import quando
    usados = {(e, int(n)) for e, n in agenda.get('ja_visiveis', [])}
    usados |= {(a['episodio'], int(a['n'])) for a in agenda.get('agendados', [])}
    ocupadas = {a['quando'] for a in agenda.get('agendados', [])}
    conhecidos = cortes_conhecidos(plano, manual)
    do_plano = {(i.get('dia'), i.get('hora')): (i['episodio'], int(i['n'])) for i in reversed(plano)}
    reservados = {k for v, k in do_plano.items() if v[0] and v[0] >= inicio.isoformat()}
    livres = [k for k in conhecidos if k not in usados and k[0] not in FORA]
    acervo = sorted((k for k in livres if k not in reservados), key=lambda k: (k[0] not in ENTIDADES, k[1], k[0]))
    fila, recentes = [], []
    for d in range(min(dias, DIAS_MAX)):
        dia = (inicio + timedelta(days=d)).isoformat()
        for hora in VAGAS:
            q = quando({'dia': dia, 'hora': hora})
            iso = q.strftime('%Y-%m-%dT%H:%M:%SZ')
            if iso in ocupadas or q < agora + timedelta(minutes=20) or q > agora + timedelta(days=DIAS_MAX):
                continue
            k = do_plano.get((dia, hora))
            if k not in livres or k in usados:
                k = next((c for c in acervo if c not in usados and c[0] not in recentes[-2:]), None)
            if k is None:
                continue
            usados.add(k)
            recentes.append(k[0])
            i = conhecidos[k]
            fila.append({'episodio': k[0], 'n': k[1], 'arquivo': i['arquivo'], 'titulo': i['titulo'], 'quando': iso})
    return fila


def gravar(ep: str, n: int, quando_utc: str, ident: str, caminho: Path = AGENDA) -> None:
    d = json.loads(caminho.read_text(encoding='utf-8'))
    if any(a['episodio'] == ep and int(a['n']) == n for a in d['agendados']):
        raise SystemExit(f'{ep} corte {n} já está na agenda da Página')
    d['agendados'].append({'episodio': ep, 'n': n, 'quando': quando_utc, 'id': ident})
    d['agendados'].sort(key=lambda a: a['quando'])
    caminho.write_text(json.dumps(d, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


def main() -> int:
    a = argparse.ArgumentParser()
    a.add_argument('--inicio')
    a.add_argument('--dias', type=int, default=14)
    a.add_argument('--legendas', action='store_true')
    a.add_argument('--gravar', nargs=4, metavar=('EP', 'N', 'QUANDO', 'ID'))
    args = a.parse_args()
    if args.gravar:
        gravar(args.gravar[0], int(args.gravar[1]), args.gravar[2], args.gravar[3])
        return 0
    ler = lambda p: json.loads((RAIZ / 'data' / p).read_text(encoding='utf-8'))   # noqa: E731
    fila = montar(ler('plano_shorts.json')['cortes'], ler('agenda_shorts_manual.json'), ler('facebook_agenda.json'),
                  date.fromisoformat(args.inicio), args.dias, datetime.now(timezone.utc))
    if args.legendas:
        from publicar_reels import hashtags_do_longo, legenda
        tags = {}
        for i in fila:
            tags.setdefault(i['episodio'], None)
            tags[i['episodio']] = tags[i['episodio']] or hashtags_do_longo(i['episodio'])
            i['legenda'] = legenda(i, tags[i['episodio']])
    print(json.dumps(fila, ensure_ascii=False, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
