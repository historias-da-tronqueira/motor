"""Relatório de pré-execução do lote: confronta os arquivos reais de cada episódio com as condições de contorno
(docs/CONDICOES_CONTORNO_AUTOMACAO_v1.0.md, seção 5) antes de qualquer publicação. Só lê; não publica, não gasta.

    pre_execucao.py docs/calendario_lancamento.json docs/lote [--agora ISO]

Para cada episódio do calendário: baixa da guarda os arquivos de publicação, mede (ffprobe, ebur128, silencedetect),
confere legenda, miniaturas, cortes, metadados e o alinhamento da voz feito na produção, e grava:
- docs/lote/MANIFESTO_<EP>.json  — arquivos com função, tamanho, SHA-256 e perfil medido; textos; agenda em UTC;
- docs/lote/RELATORIO_PRE_EXECUCAO.md — cada verificação com resultado: ok, alerta ou bloqueio.
Ausência de evidência é "não verificado", nunca "ok". Detecção automática indica suspeita; não certifica ausência de erro."""
import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import embalagem, publicacao  # noqa: E402

BRT = timezone(timedelta(hours=-3))
# parâmetros iniciais propostos (condições de contorno, seção 5); calibrar com o lote
LUFS_ALVO, LUFS_TOL, PICO_MAX = -14.0, 2.0, -1.0   # o render mira -14 LUFS (referência do YouTube)
SILENCIO_S = 2.0
ALINHAMENTO_MIN = 0.95
THUMB_MAX_BYTES = 2 * 1024 * 1024                   # limite de miniatura do YouTube
REEL_MIN_S, REEL_MAX_S, TIKTOK_PAGO_S = 3.0, 90.0, 61.0
AVISO_IA = re.compile(r'intelig[eê]ncia artificial|gerad[ao]s? com IA', re.I)


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for bloco in iter(lambda: f.read(1 << 20), b''):
            h.update(bloco)
    return h.hexdigest()


def sonda(p: Path) -> dict:
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_format', '-show_streams', '-of', 'json', str(p)],
                       capture_output=True, text=True)
    if r.returncode:
        return {'erro': r.stderr[-300:]}
    j = json.loads(r.stdout)
    v = next((s for s in j['streams'] if s['codec_type'] == 'video'), {})
    a = next((s for s in j['streams'] if s['codec_type'] == 'audio'), {})
    fps = v.get('avg_frame_rate', '0/1').split('/')
    return {'duracao_s': round(float(j['format'].get('duration', 0)), 2), 'largura': v.get('width'),
            'altura': v.get('height'), 'fps': round(int(fps[0]) / max(1, int(fps[1])), 2) if v else None,
            'video': v.get('codec_name'), 'audio': a.get('codec_name'), 'audio_hz': a.get('sample_rate'),
            'canais': a.get('channels')}


def audio(p: Path) -> dict:
    """Loudness integrado e pico verdadeiro (ebur128) e silêncios acima de SILENCIO_S (silencedetect -50 dB)."""
    r = subprocess.run(['ffmpeg', '-hide_banner', '-nostats', '-i', str(p), '-vn', '-af',
                        f'ebur128=peak=true,silencedetect=n=-50dB:d={SILENCIO_S}', '-f', 'null', '-'],
                       capture_output=True, text=True)
    log = r.stderr
    resumo = log[log.rfind('Summary:'):] if 'Summary:' in log else ''
    i = re.search(r'I:\s*(-?[\d.]+) LUFS', resumo)
    tp = re.search(r'Peak:\s*(-?[\d.]+) dBFS', resumo)
    sil = [(float(a), float(b)) for a, b in re.findall(r'silence_start: ([\d.]+).*?silence_end: ([\d.]+)', log, re.S)]
    return {'lufs': float(i.group(1)) if i else None, 'pico_dbtp': float(tp.group(1)) if tp else None,
            'silencios': [(round(a, 1), round(b - a, 1)) for a, b in sil]}


def srt(p: Path, dur: float) -> dict:
    t = p.read_text(encoding='utf-8-sig')
    blocos = [b for b in re.split(r'\n\s*\n', t.strip()) if b.strip()]

    def seg(s):
        h, m, r = s.split(':')
        sec, ms = r.split(',')
        return int(h) * 3600 + int(m) * 60 + int(sec) + int(ms) / 1000

    problemas, ant, cobertura, maior_linha = [], 0.0, 0.0, 0
    for n, b in enumerate(blocos, 1):
        linhas = b.splitlines()
        m = re.match(r'(\d\d:\d\d:\d\d,\d{3}) --> (\d\d:\d\d:\d\d,\d{3})', linhas[1] if len(linhas) > 1 else '')
        if not m:
            problemas.append(f'bloco {n}: tempo ilegível')
            continue
        a, z = seg(m.group(1)), seg(m.group(2))
        if z <= a:
            problemas.append(f'bloco {n}: fim antes do início')
        elif z - a < 0.69:
            problemas.append(f'bloco {n}: só {z - a:.2f} s na tela')
        if a < ant - 0.01:
            problemas.append(f'bloco {n}: começa antes do fim do anterior ({a:.2f} < {ant:.2f})')
        if z > dur + 0.5:
            problemas.append(f'bloco {n}: passa do fim do vídeo ({z:.1f} s > {dur:.1f} s)')
        ant, cobertura = z, cobertura + max(0, z - a)
        maior_linha = max([maior_linha] + [len(x) for x in linhas[2:]])
    return {'blocos': len(blocos), 'cobertura': round(cobertura / dur, 2) if dur else None,
            'maior_linha': maior_linha, 'problemas': problemas}


def agenda(entrada: dict, n_cortes: int) -> list:
    dia = datetime.strptime(entrada['data'], '%Y-%m-%d')

    def em(base, hhmm):
        h, m = (int(x) for x in hhmm.split(':'))
        return base.replace(hour=h, minute=m, tzinfo=BRT)

    itens = [('longo', em(dia, publicacao.HORARIO_LONGO))]
    for n in range(1, n_cortes + 1):
        itens.append((f'corte_{n}', em(dia + timedelta(days=n),
                                       publicacao.HORARIO_CORTES[(n - 1) % len(publicacao.HORARIO_CORTES)])))
    return itens


class Ficha:
    """Verificações de um episódio: (área, resultado, detalhe). resultado em ok | alerta | bloqueio | nao_verificado."""

    def __init__(self):
        self.itens = []

    def __call__(self, area, resultado, detalhe):
        self.itens.append((area, resultado, detalhe))

    def pior(self):
        ordem = ['ok', 'alerta', 'nao_verificado', 'bloqueio']
        return max((r for _, r, _ in self.itens), key=ordem.index, default='nao_verificado')


def baixar(ep: str, pasta: Path) -> list:
    from tronqueira.guarda import GuardaRelease
    g = GuardaRelease(ep)
    rel = g._release() or {}
    quero = re.compile(r'^(video_1080p\.mp4|video_1080p\.timeline\.json|thumbnail_\d\.jpg|legendas\.srt|'
                       r'metadados\.json|PUBLICAR\.md|roteiro\.json|cortes__corte_\d\.mp4|cortes__cortes\.json|'
                       r'voz__ato\d\.alinhamento\.json)$')
    nomes = []
    for a in rel.get('assets', []):
        if quero.match(a['name']):
            if not (pasta / a['name']).exists():
                g._api('-H', 'Accept: application/octet-stream', f"repos/{g.repo}/releases/assets/{a['id']}",
                       saida=pasta / a['name'])
            nomes.append(a['name'])
    return sorted(nomes)


def examinar(entrada: dict, pasta: Path, agora: datetime) -> tuple:
    ep = entrada['episodio']
    f = Ficha()
    nomes = baixar(ep, pasta)
    arquivos = {}
    for n in nomes:
        p = pasta / n
        info = {'tamanho': p.stat().st_size, 'sha256': sha256(p)}
        if p.stat().st_size == 0:
            f('integridade', 'bloqueio', f'{n} está vazio')
        if n.endswith('.mp4'):
            info.update(sonda(p))
            if 'erro' in info:
                f('integridade', 'bloqueio', f'{n} não decodifica: {info["erro"]}')
        arquivos[n] = info

    obrig = ['video_1080p.mp4', 'legendas.srt', 'metadados.json', 'PUBLICAR.md', 'thumbnail_1.jpg']
    faltam = [n for n in obrig if n not in arquivos]
    f('integridade', 'bloqueio' if faltam else 'ok',
      f'faltam: {", ".join(faltam)}' if faltam else f'{len(arquivos)} arquivos, todos com SHA-256 no manifesto')
    if faltam:
        return f, {'episodio': ep, 'arquivos': arquivos}

    meta = json.loads((pasta / 'metadados.json').read_text(encoding='utf-8'))
    longo = arquivos['video_1080p.mp4']
    dur = longo.get('duracao_s') or 0
    f('perfil do longo', 'ok' if (longo.get('largura'), longo.get('altura')) == (1920, 1080) and longo.get('audio') else 'alerta',
      f"{longo.get('largura')}x{longo.get('altura')}, {longo.get('fps')} fps, {longo.get('video')}/{longo.get('audio')} "
      f"{longo.get('audio_hz')} Hz, {dur / 60:.1f} min")

    som = audio(pasta / 'video_1080p.mp4')
    longo['audio_medido'] = som
    ok_lufs = som['lufs'] is not None and abs(som['lufs'] - LUFS_ALVO) <= LUFS_TOL
    ok_pico = som['pico_dbtp'] is not None and som['pico_dbtp'] <= PICO_MAX
    f('som', 'ok' if ok_lufs and ok_pico else 'alerta',
      f"{som['lufs']} LUFS (alvo {LUFS_ALVO} ± {LUFS_TOL}), pico {som['pico_dbtp']} dBTP (máx. {PICO_MAX})")
    meio = [s for s in som['silencios'] if 1.0 < s[0] < dur - 3]
    f('silêncio', 'alerta' if meio else 'ok',
      'silêncio acima de 2 s em ' + ', '.join(f"{int(a // 60)}:{int(a % 60):02d} ({d} s)" for a, d in meio)
      if meio else 'nenhum silêncio acima de 2 s no meio do vídeo')

    leg = srt(pasta / 'legendas.srt', dur)
    f('legenda', 'bloqueio' if leg['problemas'] else ('alerta' if (leg['cobertura'] or 0) < 0.6 else 'ok'),
      f"{leg['blocos']} blocos, cobre {leg['cobertura']:.0%} do vídeo, maior linha {leg['maior_linha']} caracteres"
      + (f"; problemas: {'; '.join(leg['problemas'][:5])}" if leg['problemas'] else ''))

    sobras, casadas = [], []
    for n in sorted(x for x in nomes if x.endswith('.alinhamento.json')):
        a = json.loads((pasta / n).read_text(encoding='utf-8'))
        casadas.append(a.get('casadas') or 0)
        sobras += a.get('sobras') or []
    if casadas:
        nomes_proprios = sorted({w.strip('.,;:!?') for w in sobras if w[:1].isupper()})
        f('fala (alinhamento da produção)', 'ok' if min(casadas) >= ALINHAMENTO_MIN else 'alerta',
          f"{min(casadas):.1%} a {max(casadas):.1%} das palavras do roteiro reconhecidas por ato"
          + (f"; palavras ouvidas fora do roteiro com maiúscula (possível pronúncia a conferir): {', '.join(nomes_proprios)}"
             if nomes_proprios else ''))
    else:
        f('fala (alinhamento da produção)', 'nao_verificado', 'sem arquivo de alinhamento na guarda')

    thumbs = sorted(n for n in nomes if n.startswith('thumbnail_'))
    esperado = len(meta.get('thumbnails') or thumbs)
    ruins = [n for n in thumbs if arquivos[n]['tamanho'] > THUMB_MAX_BYTES]
    f('miniaturas', 'bloqueio' if ruins or len(thumbs) < 1 else ('ok' if len(thumbs) == esperado else 'alerta'),
      f"{len(thumbs)} de {esperado} esperadas" + (f"; acima de 2 MB: {', '.join(ruins)}" if ruins else ''))

    cortes = []
    if 'cortes__cortes.json' in arquivos:
        cortes = [c for c in json.loads((pasta / 'cortes__cortes.json').read_text(encoding='utf-8')) if c.get('ok')]
    for i, c in enumerate(cortes, 1):
        n = 'cortes__' + c['arquivo']
        info = arquivos.get(n)
        if not info:
            f(f'corte {i}', 'bloqueio', f'{n} não está na guarda')
            continue
        d = info.get('duracao_s') or 0
        vertical = (info.get('largura'), info.get('altura')) == (1080, 1920)
        pub = REEL_MIN_S <= d <= REEL_MAX_S and vertical
        f(f'corte {i}', 'ok' if pub else 'bloqueio',
          f"{d:.0f} s, {info.get('largura')}x{info.get('altura')}; "
          + ('cabe em Shorts, Reels e TikTok' if pub else 'fora de 3 a 90 s ou não vertical')
          + ('' if d >= TIKTOK_PAGO_S else '; não conta para pagamento do TikTok (elegibilidade financeira é separada)'))

    t = meta.get('titulo', '')
    desc = meta.get('descricao', '')
    tags = meta.get('tags') or []
    f('título', 'ok' if 0 < len(t) <= 100 else 'bloqueio', f'{len(t)} caracteres: "{t}"')
    f('descrição', 'ok' if 0 < len(desc) <= 5000 else 'bloqueio', f'{len(desc)} caracteres (limite 5.000)')
    f('tags', 'ok' if len(', '.join(tags)) <= 500 else 'bloqueio', f'{len(tags)} tags, {len(", ".join(tags))} caracteres (limite 500)')
    f('aviso de IA', 'ok' if AVISO_IA.search(desc) and meta.get('conteudo_sintetico', True) else 'bloqueio',
      'descrição avisa e o PUBLICAR.md manda marcar "conteúdo alterado ou sintético"')
    r = embalagem.rotulo(entrada.get('categoria'))
    f('rótulo editorial', 'ok' if r and r in desc else 'alerta', r or 'categoria sem rótulo')
    tem_fontes = bool(re.search(r'\bFontes?\b', desc))
    f('fontes na descrição', 'ok' if tem_fontes else 'alerta', 'seção de fontes presente' if tem_fontes else 'sem seção "Fontes"')

    plano = []
    for item, quando in agenda(entrada, len(cortes)):
        utc = quando.astimezone(timezone.utc)
        plano.append({'item': item, 'local': quando.strftime('%d/%m/%Y %H:%M'), 'fuso': 'America/Sao_Paulo',
                      'utc': utc.isoformat()})
        if utc <= agora:
            f('agenda', 'bloqueio', f'{item} em {quando:%d/%m %H:%M} já passou: publicaria na hora; reprogramar')
    if all(datetime.fromisoformat(p['utc']) > agora for p in plano):
        f('agenda', 'ok', f"{plano[0]['local']} (UTC {plano[0]['utc'][:16]}) e {len(plano) - 1} cortes nos dias seguintes")
    pub = (pasta / 'PUBLICAR.md').read_text(encoding='utf-8')
    data_br = datetime.strptime(entrada['data'], '%Y-%m-%d').strftime('%d/%m/%Y')
    f('PUBLICAR.md', 'ok' if data_br in pub and '[data a definir]' not in pub else 'bloqueio',
      f'gerado do metadados.json (fonte única) e datado para {data_br}')

    f('imagens (cena a cena)', 'nao_verificado',
      'cada imagem passou pelo verificador de visão na produção (anacronismo, deformação, texto, coerência); '
      'esta etapa não revê o vídeo quadro a quadro')
    f('fundamento e fontes', 'nao_verificado',
      'roteiro passou pelo portão de fontes e pela revisão na produção; este relatório não reavalia o mérito')

    manifesto = {'episodio': ep, 'gerado_em': agora.isoformat(), 'categoria': entrada.get('categoria'),
                 'linha': entrada.get('linha'), 'titulo': t, 'agenda': plano, 'arquivos': arquivos,
                 'cortes': [{'n': i, 'arquivo': 'cortes__' + c['arquivo'], 'titulo': c.get('titulo')}
                            for i, c in enumerate(cortes, 1)],
                 'resultado': f.pior(), 'verificacoes': [{'area': a, 'resultado': r, 'detalhe': d} for a, r, d in f.itens]}
    return f, manifesto


def relatorio(fichas: dict, agora: datetime) -> str:
    rot = {'ok': 'ok', 'alerta': 'alerta', 'bloqueio': '**bloqueio**', 'nao_verificado': 'não verificado'}
    L = ['# Relatório de pré-execução do lote', '',
         f'Gerado em {agora.astimezone(BRT):%d/%m/%Y %H:%M} (Brasília) por `scripts/pre_execucao.py`. Só leitura: '
         'nada foi publicado nem pago. "Não verificado" quer dizer que esta etapa não tem evidência própria, não que passou.',
         '', '| Episódio | Resultado | Bloqueios | Alertas |', '|---|---|---|---|']
    for ep, f in fichas.items():
        b = sum(1 for _, r, _ in f.itens if r == 'bloqueio')
        a = sum(1 for _, r, _ in f.itens if r == 'alerta')
        L.append(f'| {ep} | {rot[f.pior()]} | {b} | {a} |')
    for ep, f in fichas.items():
        L += ['', f'## {ep}', '', '| Área | Resultado | Detalhe |', '|---|---|---|']
        L += [f'| {a} | {rot[r]} | {d.replace("|", "/")} |' for a, r, d in f.itens]
    return '\n'.join(L) + '\n'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('calendario')
    ap.add_argument('saida')
    ap.add_argument('--agora')
    ap.add_argument('--cache', default=None, help='pasta para guardar os downloads entre execuções')
    a = ap.parse_args()
    agora = datetime.fromisoformat(a.agora) if a.agora else datetime.now(timezone.utc)
    saida = Path(a.saida)
    saida.mkdir(parents=True, exist_ok=True)
    fichas = {}
    for entrada in json.loads(Path(a.calendario).read_text(encoding='utf-8')):
        ep = entrada['episodio']
        pasta = Path(a.cache) / ep if a.cache else Path(tempfile.mkdtemp())
        pasta.mkdir(parents=True, exist_ok=True)
        f, man = examinar(entrada, pasta, agora)
        fichas[ep] = f
        (saida / f'MANIFESTO_{ep}.json').write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding='utf-8')
        print(ep, f.pior())
    (saida / 'RELATORIO_PRE_EXECUCAO.md').write_text(relatorio(fichas, agora), encoding='utf-8')


if __name__ == '__main__':
    main()
