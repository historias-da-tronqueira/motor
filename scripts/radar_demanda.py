"""Radar de demanda: para cada pauta do banco, mede no YouTube quanta procura existe pelo tema e quanto dela os
canais pequenos conseguem pegar. Não é aprendizado de máquina: são contas simples sobre dados públicos, explicáveis.

    radar_demanda.py tronqueira.db docs/pesquisas/radar [limite_de_buscas]

Uma busca por pauta (assunto deduplicado), filtrada para o Brasil e o português, com os 25 primeiros vídeos. Cada
busca custa 100 unidades da cota diária de 10.000. Por isso o radar anda em parcelas: guarda o que já mediu em
radar.json e, na execução seguinte, continua de onde parou. Para quando a cota acaba (quotaExceeded) e salva.

Métricas por assunto, só com vídeos longos (3 min ou mais; o nosso produto é o vídeo longo):
- procura: soma das visualizações por dia dos vídeos achados (velocidade atual do tema, não o acumulado), fora
  pontos cantados e música;
- espaço: fração dessa procura que vai para canais com menos de 100 mil inscritos (dá para um canal pequeno pegar);
- idade: idade mediana, em anos, dos 10 primeiros vídeos (tema servido por vídeo velho é lacuna para vídeo novo);
- nota = log10(1 + procura) x (0,5 + espaço) x (1 + min(idade, 5) / 5).

v3 (05/12, auditoria S02-02, S02-04 e S02-06):
- vídeos das categorias Filmes e animação, Música, Filmes e Trailers ficam fora (filme alheio não é procura pelo
  tema; F12 "Dois irmãos" liderava com 17.812 views/dia de filmes e resumos de livro);
- ficção original nunca é medida, mesmo com protagonista (o nome é inventado e só acha homônimos);
- sinal "concentrado": um único vídeo com mais de 60% da procura. Aparece marcado e vai para o fim do ranking;
- canal com inscritos ocultos é "desconhecido": entra na procura, mas não conta como pequeno nem grande no espaço;
- busca sem resultado é gravada com a data e só é refeita depois de 30 dias.
O número continua sendo uma proxy histórica (views acumuladas por dia de vida), não volume de busca.
"""
import json
import math
import re
import sqlite3
import statistics
import time
import sys
import urllib.error
from datetime import datetime, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import youtube  # noqa: E402

PEQUENO = 100_000
MIN_DURACAO_S = 180
MUSICA = re.compile(r'\b(ponto|pontos|cantad[oa]s?|cantigas?|m[uú]sicas?|clipe|letra|lyrics?|playlist|louvor|hino|samba|'
                    r'vevo|dvd|ao vivo|feat|remix|[aá]udio oficial|videoclipe|afro house)\b', re.I)
VERSAO = 3   # v3 (05/12): categorias alheias fora, ficção original fora, sinal concentrado, inscritos ocultos
# v2 (16/11): título precisa conter o nome buscado; filtro de música mais largo; guarda todos os vídeos
CATEGORIAS_FORA = {'1': 'Filmes e animação', '10': 'Música', '30': 'Filmes', '44': 'Trailers'}
CONCENTRACAO_MAX = 0.6
REFAZER_SEM_RESULTADO_DIAS = 30
REFAZER_DIAS = 21   # 21/12/2026: a procura muda; sem isto o radar media o banco uma vez e parava de pesquisar


def nucleo(q: str) -> list:
    """Palavras que o título do vídeo precisa conter para contar como resposta ao tema (sem acento, minúsculas)."""
    import unicodedata
    base = re.sub(r'^história de ', '', q, flags=re.I)
    base = re.sub(r'^(exu|pombagira|cigana|caboclo|preto velho|baiano)\s+', '', base, flags=re.I)
    tira = lambda t: unicodedata.normalize('NFKD', t).encode('ascii', 'ignore').decode().lower()
    vazias = {'de', 'da', 'do', 'das', 'dos', 'e', 'o', 'a', 'os', 'as', 'um', 'uma', 'que', 'no', 'na'}
    return [w for w in re.findall(r'\w+', tira(base)) if w not in vazias and len(w) > 2][:2]


def _sem_acento(t: str) -> str:
    import unicodedata
    return unicodedata.normalize('NFKD', t).encode('ascii', 'ignore').decode().lower()


class CotaAcabou(Exception):
    pass


def consulta(protagonista: str, titulo: str, categoria: str = '') -> str | None:
    """Entidade ou orixá: "história de <nome>", que é como o público procura uma história (e foi o título que mais
    rendeu no nicho, BENCHMARK_NICHO.md). Personagem de parábola ("O taxista..."),
    tronos e temas: busca pelo título da pauta, sem o subtítulo depois de ':' e sem número de série.
    Ficção original não é medida (None): o título inventado não tem procura própria; o que puxa é a entidade."""
    if categoria == 'Ficção original':   # antes do protagonista: "Dois irmãos" é nome inventado (S02-02)
        return None
    p = (protagonista or '').strip()
    if p and not re.match(r'^(O|Os|A|As|Trono)\b', p):
        # "história de X": mede a procura pelo nosso formato; só o nome traz pontos cantados e música
        return 'história de ' + p.split('/')[0].strip()
    return re.sub(r'\s+\d+$', '', re.split(r'[:—]', titulo)[0].strip())


def _get(rota, params, tk, tentativas=4):
    """429 (muitas chamadas seguidas): espera e tenta de novo; se persistir, para como se fosse a cota."""
    import time
    for t in range(tentativas):
        try:
            return youtube.get(f'{youtube.API}/{rota}', params, tk)
        except urllib.error.HTTPError as e:
            corpo = e.read().decode(errors='replace')
            if e.code == 403 and 'quota' in corpo.lower():
                raise CotaAcabou(corpo[:200])
            if e.code == 429 and t < tentativas - 1:
                time.sleep(20 * (t + 1))
                continue
            if e.code == 429:
                raise CotaAcabou('429 repetido: ' + corpo[:200])
            raise


def _segundos(iso: str) -> int:
    m = re.match(r'P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?', iso or '')
    if not m:
        return 0
    d, h, mi, s = (int(x or 0) for x in m.groups())
    return d * 86400 + h * 3600 + mi * 60 + s


def filtrar(vids: list, ordem: dict, chave: list, inscritos: dict, agora: datetime) -> tuple:
    """Separa o que é resposta ao tema. Devolve (linhas, descartados por motivo)."""
    linhas, fora = [], {}
    for v in sorted(vids, key=lambda v: ordem.get(v['id'], 99)):
        sn = v['snippet']
        dur = _segundos(v['contentDetails'].get('duration'))
        titulo = sn['title']
        if sn.get('categoryId') in CATEGORIAS_FORA:
            motivo = CATEGORIAS_FORA[sn['categoryId']]
        elif dur < MIN_DURACAO_S:
            motivo = 'curto'
        elif MUSICA.search(titulo) or sn['channelTitle'].endswith(' - Topic'):
            motivo = 'música no título'
        elif chave and not all(k[:5] in _sem_acento(titulo) for k in chave):   # radical de 5 letras: Ibeji/Ibejis
            motivo = 'fora do tema'
        else:
            motivo = None
        if motivo:
            fora[motivo] = fora.get(motivo, 0) + 1
            continue
        pub = datetime.fromisoformat(sn['publishedAt'].replace('Z', '+00:00'))
        dias = max(30, (agora - pub).days)
        views = int(v['statistics'].get('viewCount') or 0)
        linhas.append({'titulo': titulo, 'canal': sn['channelTitle'], 'categoria': sn.get('categoryId', ''),
                       'inscritos': inscritos.get(sn['channelId']), 'views': views,
                       'views_dia': views / dias, 'anos': dias / 365, 'min': round(dur / 60)})
    return linhas, fora


def metricas(linhas: list) -> dict:
    """Contas do radar sobre os vídeos que sobraram. inscritos None = oculto (desconhecido)."""
    procura = sum(x['views_dia'] for x in linhas)
    conhecidos = [x for x in linhas if x['inscritos'] is not None]
    base = sum(x['views_dia'] for x in conhecidos)
    pequena = sum(x['views_dia'] for x in conhecidos if x['inscritos'] < PEQUENO)
    espaco = pequena / base if base else 0
    idade = statistics.median([x['anos'] for x in linhas[:10]]) if linhas else 0
    nota = math.log10(1 + procura) * (0.5 + espaco) * (1 + min(idade, 5) / 5)
    maior = max((x['views_dia'] for x in linhas), default=0)
    concentracao = maior / procura if procura else 0
    return {'procura': round(procura, 1), 'espaco': round(espaco, 2), 'idade': round(idade, 1), 'nota': round(nota, 2),
            'concentracao': round(concentracao, 2),
            'sinal': 'concentrado' if concentracao > CONCENTRACAO_MAX else 'ok',
            'desconhecidos': len(linhas) - len(conhecidos)}


def precisa_medir(m: dict | None, agora: datetime) -> bool:
    """Mede de novo quando falta, quando é de versão antiga, quando a medida passou de REFAZER_DIAS ou quando não
    achou nada há mais de 30 dias."""
    if not m or m.get('versao') != VERSAO:
        return True
    try:
        quando = datetime.fromisoformat(m['medido_em'])
    except (KeyError, ValueError):
        return True
    return (agora - quando).days >= (REFAZER_DIAS if m.get('videos') else REFAZER_SEM_RESULTADO_DIAS)


def _inscritos(c: dict):
    st = c.get('statistics', {})
    if st.get('hiddenSubscriberCount') or st.get('subscriberCount') is None:
        return None
    return int(st['subscriberCount'])


def medir(q: str, tk: str, agora: datetime) -> dict:
    vazio = {'versao': VERSAO, 'consulta': q, 'medido_em': agora.isoformat(), 'videos': 0, 'procura': 0,
             'espaco': 0, 'idade': 0, 'nota': 0, 'concentracao': 0, 'sinal': 'sem resultado', 'top': [], 'todos': []}
    busca = _get('search', {'part': 'snippet', 'q': q, 'type': 'video', 'regionCode': 'BR',
                            'relevanceLanguage': 'pt', 'maxResults': 25, 'order': 'relevance'}, tk)
    ids = [i['id'].get('videoId') for i in busca.get('items', []) if i.get('id', {}).get('videoId')]
    if not ids:
        return vazio
    vids = _get('videos', {'part': 'snippet,statistics,contentDetails', 'id': ','.join(ids)}, tk).get('items', [])
    canais_ids = sorted({v['snippet']['channelId'] for v in vids})
    canais = _get('channels', {'part': 'statistics', 'id': ','.join(canais_ids)}, tk).get('items', [])
    inscritos = {c['id']: _inscritos(c) for c in canais}
    ordem = {vid: i for i, vid in enumerate(ids)}
    linhas, fora = filtrar(vids, ordem, nucleo(q), inscritos, agora)
    if not linhas:
        return {**vazio, 'descartados': fora}
    m = metricas(linhas)
    top = sorted(linhas, key=lambda x: -x['views_dia'])[:3]
    arred = lambda x, n: {k: (round(v, n) if isinstance(v, float) else v) for k, v in x.items()}
    return {'versao': VERSAO, 'consulta': q, 'medido_em': agora.isoformat(), 'videos': len(linhas), **m,
            'descartados': fora,
            'top': [arred({k: x[k] for k in ('titulo', 'canal', 'inscritos', 'views', 'views_dia', 'min')}, 1)
                    for x in top],
            'todos': [arred(x, 2) for x in linhas]}


def ordem_relatorio(t):
    """Sinal ok primeiro, concentrado depois; dentro de cada grupo, maior nota primeiro."""
    nota, _, m = t
    return (m.get('sinal') == 'concentrado', -nota)


def relatorio(pautas, medidas) -> str:
    L = ['# Radar de demanda', '',
         f"Atualizado em {datetime.now(timezone.utc):%d/%m/%Y}. "
         f"{sum(1 for q in {p['consulta'] for p in pautas if p['consulta']} if (medidas.get(q) or {}).get('versao') == VERSAO)}"
         f" de {len({p['consulta'] for p in pautas if p['consulta']})} assuntos medidos na versão {VERSAO} "
         '(ficção original não é medida; os que faltam entram nas próximas parcelas). Método no topo de '
         '`scripts/radar_demanda.py`.', '',
         'Procura é proxy histórica (views acumuladas por dia de vida dos vídeos achados), não volume de busca. '
         'Ficam fora filmes, música e trailers. "Concentrado" = um só vídeo tem mais de 60% da procura: o número '
         'pode ser um vídeo viral, não o tema; essas linhas vão para o fim.', '',
         '| # | Pauta | Linha | Busca | Nota | Sinal | Procura (views/dia) | Espaço p/ canal pequeno | Idade (anos) | Vídeo que mais puxa |',
         '|---|---|---|---|---|---|---|---|---|---|']
    linhas = []
    for p in pautas:
        m = medidas.get(p['consulta'])
        if m and m.get('versao') == VERSAO and m.get('videos'):
            linhas.append((m['nota'], p, m))
    for i, (nota, p, m) in enumerate(sorted(linhas, key=ordem_relatorio), 1):
        t = m['top'][0] if m['top'] else None
        topo = f"{t['titulo'][:60]} ({t['canal']}, {t['views_dia']:.0f}/dia)" if t else '—'
        sinal = f"concentrado ({m['concentracao']:.0%})" if m.get('sinal') == 'concentrado' else 'ok'
        L.append(f"| {i} | {p['pauta_id']} {p['titulo'][:55]} | {p['linha']} | {m['consulta']} | {nota:.2f} | {sinal} | "
                 f"{m['procura']:.0f} | {m['espaco']:.0%} | {m['idade']:.1f} | {topo.replace('|', '/')} |")
    sem = sorted({p['consulta'] for p in pautas if (medidas.get(p['consulta']) or {}).get('versao') == VERSAO
                  and not medidas[p['consulta']].get('videos')})
    if sem:
        L += ['', f"Sem resultado útil ({len(sem)}; nova busca após {REFAZER_SEM_RESULTADO_DIAS} dias): "
              + '; '.join(sem) + '.']
    return '\n'.join(L) + '\n'


def main():
    banco, saida = Path(sys.argv[1]), Path(sys.argv[2])
    limite = int(sys.argv[3]) if len(sys.argv) > 3 else 30
    saida.mkdir(parents=True, exist_ok=True)
    arq = saida / 'radar.json'
    medidas = json.loads(arq.read_text(encoding='utf-8')) if arq.exists() else {}
    con = sqlite3.connect(banco)
    con.row_factory = sqlite3.Row
    pautas = [dict(r) for r in con.execute('SELECT pauta_id, linha, protagonista, titulo, category FROM topics '
                                           'ORDER BY pauta_id')]
    for p in pautas:
        p['consulta'] = consulta(p['protagonista'], p['titulo'], p['category'])
    agora = datetime.now(timezone.utc)
    faltam = [q for q in dict.fromkeys(p['consulta'] for p in pautas) if q and precisa_medir(medidas.get(q), agora)]
    # o que nunca foi medido vem antes; depois, da medida mais velha para a mais nova
    faltam.sort(key=lambda q: (medidas.get(q) or {}).get('medido_em') or '')
    print(f'{len(medidas)} medidos, {len(faltam)} faltando; limite desta execução {limite}')
    if not faltam:
        (saida / 'RADAR.md').write_text(relatorio(pautas, medidas), encoding='utf-8')
        return
    tk = youtube.token()
    feitos = 0
    try:
        for q in faltam[:limite]:
            antes = medidas.get(q) or {}
            medidas[q] = medir(q, tk, agora)
            if antes.get('versao') == VERSAO and antes.get('videos'):      # a tendência do tema fica registrada
                medidas[q]['anterior'] = {k: antes.get(k) for k in ('medido_em', 'procura', 'nota')}
            feitos += 1
            time.sleep(2)   # sem rajada: o 429 veio com chamadas seguidas
            print(f"{q}: nota {medidas[q]['nota']} procura {medidas[q]['procura']} espaço {medidas[q]['espaco']}")
    except CotaAcabou as e:
        print('cota do dia acabou:', e)
    finally:
        arq.write_text(json.dumps(medidas, ensure_ascii=False, indent=1), encoding='utf-8')
        (saida / 'RADAR.md').write_text(relatorio(pautas, medidas), encoding='utf-8')
    print(f'{feitos} medidos nesta execução; total {len(medidas)}')


if __name__ == '__main__':
    main()
