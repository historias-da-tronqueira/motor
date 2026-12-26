"""Agenda dos Shorts enquanto o GitHub Actions está sem cota (desde 05/12/2026; deve voltar em 01/01/2027).

Sem Actions, publicar_shorts.yml não roda: não há envio pelo YouTube nem a simulação que montava a agenda. A ponte:
- data/agenda_shorts_manual.json é a fila. Começou da última simulação oficial (05/12, 10h29) e recebe os cortes
  novos feitos na sessão;
- os Shorts que já estão agendados no YouTube têm youtube = "no_canal";
- os demais têm youtube = "metricool": a distribuição diária agenda o YouTube pelo Metricool (tipo short, rótulo
  de IA ligado) e anota o id aqui, para nunca duplicar;
- a URL do vídeo é a URL assinada do release (vale poucos minutos), tirada direto pela API do GitHub, como fazia
  url_windsor.yml, sem gastar minuto de Actions. Corte feito na sessão fica na branch cortes-extras: a URL é a
  download_url com token temporário.

    agenda_manual.py janela --hoje AAAA-MM-DD [--dias 3]   itens da janela, em JSON
    agenda_manual.py url EP-0011 corte_4.mp4               URL assinada do corte (cortes__corte_4.mp4)
    agenda_manual.py marcar EP-0011 4 --youtube-id 123     registra o post do YouTube criado no Metricool
    agenda_manual.py proximas-vagas 3                      próximas 3 vagas livres (12h e 18h) depois do último item
    agenda_manual.py adicionar EP-0012 4 corte_4.mp4 "Título do corte"   corte novo na próxima vaga
"""
import argparse
import json
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
AGENDA = RAIZ / 'data' / 'agenda_shorts_manual.json'
sys.path.insert(0, str(RAIZ))
from tronqueira.config import repo_dados  # noqa: E402
HORAS = ('12:00', '18:00')
YOUTUBE_NO_MOTOR = '2026-12-12'      # deste dia em diante o YouTube é do motor: pelo Metricool sairia em dobro


def carregar(arq: Path = AGENDA) -> list:
    return json.loads(arq.read_text(encoding='utf-8'))


def salvar(itens: list, arq: Path = AGENDA) -> None:
    itens.sort(key=lambda i: (i['dia'], i['hora']))
    arq.write_text(json.dumps(itens, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')


def _mais5(hora: str) -> str:
    h, m = map(int, hora.split(':'))
    t = datetime(2000, 1, 1, h, m) + timedelta(minutes=5)
    return f'{t:%H:%M}'


def janela(itens: list, hoje: date, dias: int = 3) -> list:
    fim = hoje + timedelta(days=dias - 1)
    saida = []
    for i in itens:
        d = date.fromisoformat(i['dia'])
        if hoje <= d <= fim:
            saida.append({**i, 'hora_redes': _mais5(i['hora']),
                          'titulo_sem_shorts': i['titulo'].replace(' #shorts', '').strip(),
                          'precisa_youtube': i['dia'] < YOUTUBE_NO_MOTOR and i.get('youtube') == 'metricool'
                                             and not i.get('youtube_metricool_id')})
    return saida


def marcar(itens: list, ep: str, n: int, youtube_id: str) -> dict:
    for i in itens:
        if i['episodio'] == ep and int(i['n']) == int(n):
            if i.get('youtube') != 'metricool':
                raise SystemExit(f'{ep} corte {n} já está no canal pelo envio antigo: não agende de novo')
            if i.get('youtube_metricool_id') and str(i['youtube_metricool_id']) != str(youtube_id):
                raise SystemExit(f"{ep} corte {n} já tem post do YouTube no Metricool ({i['youtube_metricool_id']})")
            i['youtube_metricool_id'] = str(youtube_id)
            return i
    raise SystemExit(f'{ep} corte {n} não está na agenda')


def proximas_vagas(itens: list, quantas: int) -> list:
    ocupadas = {(i['dia'], i['hora']) for i in itens}
    ultimo = max((date.fromisoformat(i['dia']) for i in itens), default=date.today())
    d, vagas = ultimo, []
    while len(vagas) < quantas:
        for h in HORAS:
            if (d.isoformat(), h) not in ocupadas and len(vagas) < quantas:
                vagas.append((d.isoformat(), h))
        d += timedelta(days=1)
    return vagas


def item_novo(itens: list, ep: str, n: int, arquivo: str, titulo_corte: str, titulo_longo: str, video_pai,
              vaga=None) -> dict:
    """Monta o item de um corte novo com a mesma chave, título e descrição que o publicar_shorts daria."""
    sys.path.insert(0, str(RAIZ))
    from tronqueira import shorts
    chave = shorts.chave_short(ep, n)
    if any(i.get('chave') == chave for i in itens):
        raise SystemExit(f'{chave} já está na agenda')
    dia, hora = vaga or proximas_vagas(itens, 1)[0]
    return {'episodio': ep, 'n': n, 'chave': chave, 'arquivo': arquivo, 'titulo': shorts.titulo_short(titulo_corte),
            'descricao': shorts.descricao_short(titulo_longo, video_pai), 'video_pai': video_pai,
            'dia': dia, 'hora': hora, 'youtube': 'metricool', 'youtube_metricool_id': None}


def _longo(ep: str) -> tuple:
    cal = json.loads((RAIZ / 'docs' / 'calendario_lancamento.json').read_text(encoding='utf-8'))
    video = next((e.get('youtube_video_id') for e in cal if e['episodio'] == ep), None)
    rel = json.loads(subprocess.run(['gh', 'api', f'repos/{repo_dados()}/releases/tags/midia-{ep}'], check=True,
                                    capture_output=True, text=True).stdout)
    aid = next(x['id'] for x in rel['assets'] if x['name'] == 'metadados.json')
    meta = json.loads(subprocess.run(['gh', 'api', '-H', 'Accept: application/octet-stream',
                                      f'repos/{repo_dados()}/releases/assets/{aid}'], check=True, capture_output=True, text=True).stdout)
    return meta['titulo'], video


def url_assinada(ep: str, arquivo: str, exato: bool = False) -> str:
    """URL temporária do asset do release. Corte: arquivo sem o prefixo cortes__; exato=True usa o nome como está."""
    nome = arquivo if exato or arquivo.startswith('cortes__') else f'cortes__{arquivo}'
    rel = json.loads(subprocess.run(['gh', 'api', f'repos/{repo_dados()}/releases/tags/midia-{ep}'], check=True,
                                    capture_output=True, text=True).stdout)
    ids = [a['id'] for a in rel['assets'] if a['name'] == nome]
    if not ids:
        return url_do_ramo(ep, nome.replace('cortes__', ''))
    token = subprocess.run(['gh', 'auth', 'token'], check=True, capture_output=True, text=True).stdout.strip()
    r = subprocess.run(['curl', '-s', '-o', '/dev/null', '-w', '%{redirect_url}', '-H', f'Authorization: Bearer {token}',
                        '-H', 'Accept: application/octet-stream', f'https://api.github.com/repos/{repo_dados()}/releases/assets/{ids[0]}'],
                       check=True, capture_output=True, text=True).stdout.strip()
    if not r.startswith('https://'):
        raise SystemExit('o GitHub não devolveu a URL assinada')
    return r


def url_do_ramo(ep: str, arquivo: str, ramo: str = 'cortes-extras') -> str:
    """Corte novo feito na sessão (branch cortes-extras): a download_url com token temporário do GitHub."""
    r = subprocess.run(['gh', 'api', f'repos/{repo_dados()}/contents/{ep}/{arquivo}?ref={ramo}', '--jq', '.download_url'],
                       capture_output=True, text=True)
    u = r.stdout.strip()
    if r.returncode != 0 or not u.startswith('https://'):
        raise SystemExit(f'{arquivo} não está no release midia-{ep} nem na branch {ramo}')
    return u


def main():
    a = argparse.ArgumentParser()
    sub = a.add_subparsers(dest='cmd', required=True)
    j = sub.add_parser('janela'); j.add_argument('--hoje', required=True); j.add_argument('--dias', type=int, default=3)
    u = sub.add_parser('url'); u.add_argument('episodio'); u.add_argument('arquivo')
    m = sub.add_parser('marcar'); m.add_argument('episodio'); m.add_argument('n', type=int); m.add_argument('--youtube-id', required=True)
    v = sub.add_parser('proximas-vagas'); v.add_argument('quantas', type=int)
    n = sub.add_parser('adicionar'); n.add_argument('episodio'); n.add_argument('n', type=int); n.add_argument('arquivo')
    n.add_argument('titulo')
    args = a.parse_args()
    if args.cmd == 'janela':
        print(json.dumps(janela(carregar(), date.fromisoformat(args.hoje), args.dias), ensure_ascii=False, indent=1))
    elif args.cmd == 'url':
        print(url_assinada(args.episodio, args.arquivo))
    elif args.cmd == 'marcar':
        itens = carregar()
        item = marcar(itens, args.episodio, args.n, args.youtube_id)
        salvar(itens)
        print(f"marcado: {item['episodio']} corte {item['n']} -> {args.youtube_id}")
    elif args.cmd == 'adicionar':
        itens = carregar()
        titulo_longo, video = _longo(args.episodio)
        item = item_novo(itens, args.episodio, args.n, args.arquivo, args.titulo, titulo_longo, video)
        salvar(itens + [item])
        print(f"adicionado: {item['dia']} {item['hora']} {item['episodio']} corte {item['n']} — {item['titulo']}")
    elif args.cmd == 'proximas-vagas':
        print(json.dumps(proximas_vagas(carregar(), args.quantas)))


if __name__ == '__main__':
    sys.exit(main())
