"""Etapa de mídia: a voz de cada bloco (Gemini TTS) e as imagens do episódio (Nano Banana 2 Lite, modo em lote).

Toda chamada paga passa pelo livro-caixa:
- voz: uma operação por bloco ({ep}:voz:bNN), custo pelos tokens de áudio devolvidos;
- imagens: uma operação para o lote inteiro ({ep}:imagens:lote), custo de US$ 0,017 por imagem entregue.
"""
import base64
import json
import math
import os
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from .livro_caixa import (OperacaoIncerta, SaldoFornecedorEsgotado, TetoAtingido, credito_esgotado,
                          operacao)
from .montagem import prompt_imagem, tratar_imagem

API = 'https://generativelanguage.googleapis.com/v1beta'
VOZ_MODELO = 'gemini-3.8-flash-tts'
VOZ_NOME = 'Algenib'                    # escolhida pelo titular em 13/11/2026
# A direção vai separada do texto (anotação speech_metadata da API Interactions): o 3.8 lê o campo de texto
# como transcrição literal. No piloto de 14/11/2026 a direção foi junto do texto e a voz a leu em voz alta.
# Medido em 14/11/2026 (ato 1 do piloto, Whisper): "ritmo de conversa natural" = 141 ppm; "ritmo pausado" = 125 ppm
# e alongava palavras ("raio" saiu "ra-io"). Fica o natural, coerente com a escolha do titular em 13/11.
VOZ_ESTILO = ('narrador brasileiro contando um caso de mistério, voz grave e próxima, '
              'ritmo de conversa natural, suspense contido, sem exagero teatral')
VOZ_PAUSA_ENTRE_BLOCOS = ' <long pause> '
VOZ_USD_POR_M_SAIDA = 9.0               # até 31/12/2026; dobra em 2027
IMG_MODELO = 'gemini-3.1-flash-lite-image'
IMG_USD_LOTE = 0.017                    # metade do preço avulso (US$ 0,034)
IMG_USD_AVULSA = 0.034


def _brl(usd):
    return math.ceil(usd * float(os.environ.get('CAMBIO_USD_BRL', '5.60')) * 100)


ESPERA_MAXIMA_S = 300


class CotaEsgotada(RuntimeError):
    pass


def _espera_pedida(corpo_erro: str, tentativa: int) -> float:
    """Usa o retryDelay que o Google manda no 429; sem ele, espera crescente (15, 30, 60, 60... s)."""
    import re
    m = re.search(r'"retryDelay":\s*"(\d+(?:\.\d+)?)s"', corpo_erro or '')
    return float(m.group(1)) + 1 if m else min(60, 15 * 2 ** tentativa)


def _post(caminho, corpo, timeout=300, dormir=time.sleep, tentativas=6):
    req = urllib.request.Request(f'{API}/{caminho}', data=json.dumps(corpo).encode(), method='POST',
                                 headers={'Content-Type': 'application/json', 'x-goog-api-key': os.environ['GEMINI_API_KEY']})
    for t in range(tentativas):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            corpo_erro = e.read().decode(errors='replace')
            if credito_esgotado(e.code, corpo_erro):
                raise SaldoFornecedorEsgotado(f'HTTP {e.code} em {caminho}: crédito pré-pago do Gemini esgotado') from None
            if e.code in (429, 500, 502, 503, 504) and t < tentativas - 1:
                espera = _espera_pedida(corpo_erro, t)
                if espera > ESPERA_MAXIMA_S:      # cota do dia esgotada: não adianta esperar aqui
                    raise CotaEsgotada(f'{caminho}: o Google pediu {espera / 3600:.1f} h de espera ({corpo_erro[:200]})')
                print(f'HTTP {e.code} em {caminho}: esperando {espera:.0f} s ({corpo_erro[:160]})', flush=True)
                dormir(espera)
                continue
            if e.code in (400, 401, 403, 404, 413, 429):   # recusado antes de processar: não é cobrado
                from .livro_caixa import ErroNaoCobrado
                raise ErroNaoCobrado(f'HTTP {e.code} em {caminho}: {corpo_erro[:400]}') from None
            raise RuntimeError(f'HTTP {e.code} em {caminho}: {corpo_erro[:400]}') from None


def _get(caminho, timeout=120):
    req = urllib.request.Request(f'{API}/{caminho}', headers={'x-goog-api-key': os.environ['GEMINI_API_KEY']})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def _pedido_voz(texto: str) -> dict:
    return {'model': VOZ_MODELO,
            'input': [{'type': 'user_input',
                       'content': [{'type': 'text', 'text': texto,
                                    'annotations': [{'type': 'speech_metadata', 'style': VOZ_ESTILO}]}]}],
            'response_format': {'type': 'audio'},
            'generation_config': {'speech_config': [{'voice': VOZ_NOME}]}}


def _audio_da_resposta(resp: dict):
    """(bytes, mime) da resposta: API Interactions (steps[].content[] type audio) ou generateContent (candidates)."""
    for passo in reversed(resp.get('steps') or []):
        for c in reversed(passo.get('content') or []):
            if c.get('type') == 'audio' and c.get('data'):
                return base64.b64decode(c['data']), (c.get('mime_type') or c.get('mimeType') or 'audio/wav').lower()
    parte = resp['candidates'][0]['content']['parts'][0]['inlineData']
    return base64.b64decode(parte['data']), (parte.get('mimeType') or '').lower()


def _tokens_audio(resp: dict, segundos: float) -> int:
    for chave in ('candidatesTokenCount', 'total_output_tokens', 'output_tokens'):
        v = _procura(resp, chave)
        if isinstance(v, int) and v > 0:
            return v
    return int(segundos * 25)


def _gravar_wav(dados: bytes, mime: str, destino: Path):
    bruto = destino.with_suffix('.bruto')
    bruto.write_bytes(dados)
    if 'wav' in mime or dados[:4] == b'RIFF':          # o 3.8 devolve WAV pronto
        entrada = ['-i', str(bruto)]
    else:                                               # PCM cru (audio/L16;rate=...)
        taxa = int(mime.split('rate=')[1].split(';')[0]) if 'rate=' in mime else 24000
        entrada = ['-f', 's16le', '-ar', str(taxa), '-ac', '1', '-i', str(bruto)]
    subprocess.run(['ffmpeg', '-y', '-v', 'error', *entrada, '-ar', '24000', '-ac', '1', str(destino)], check=True)
    bruto.unlink()


# ---------------- voz ----------------

def gerar_voz(con, episode_id, ordem, texto, destino: Path, post=_post) -> dict:
    """Narração de um bloco em WAV 24 kHz. Devolve segundos e custo."""
    seg_estimado = len(texto.split()) / (92 / 60) * 1.3
    estimativa = _brl(seg_estimado * 25 * VOZ_USD_POR_M_SAIDA / 1e6) + 1
    with operacao(con, f'{episode_id}:voz:b{ordem:02d}', VOZ_MODELO, estimativa) as op:
        if op.resultado_existente and destino.exists():
            return {'reaproveitado': True}
        resp = post('interactions', _pedido_voz(texto))
        _gravar_wav(*_audio_da_resposta(resp), destino)
        segundos = float(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                                                  '-of', 'csv=p=0', str(destino)]))
        tokens = _tokens_audio(resp, segundos)
        custo = _brl(tokens * VOZ_USD_POR_M_SAIDA / 1e6)
        op.concluir(custo, resultado=str(destino), unidades={'tokens_audio': tokens, 'segundos': round(segundos, 1)})
        return {'segundos': segundos, 'custo_centavos': custo}


def _silencios(wav: Path, limiar_db=-38, minimo_s=0.30) -> list:
    out = subprocess.run(['ffmpeg', '-hide_banner', '-i', str(wav), '-af', f'silencedetect=n={limiar_db}dB:d={minimo_s}',
                          '-f', 'null', '-'], capture_output=True, text=True).stderr
    inicios = [float(l.split('silence_start: ')[1].split()[0]) for l in out.splitlines() if 'silence_start: ' in l]
    fins = [float(l.split('silence_end: ')[1].split()[0]) for l in out.splitlines() if 'silence_end: ' in l]
    return list(zip(inicios, fins))


def _duracao(wav: Path) -> float:
    return float(subprocess.check_output(['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                                          '-of', 'csv=p=0', str(wav)]))


ALCANCE_SILENCIO_S = 1.5


def encostar_no_silencio(cortes: list, silencios: list) -> tuple:
    """(cortes, mudanças). O corte que caiu dentro da fala vai para o meio do silêncio mais próximo, até 1,5 s.
    26/12/2026: o Whisper erra o tempo de uma palavra de vez em quando, e a pausa entre blocos entrava no meio dela
    ("O... batalá" no EP-0035). O primeiro e o último corte são as pontas do áudio e não mudam."""
    out, mudou = list(cortes), []
    for i in range(1, len(cortes) - 1):
        c = cortes[i]
        if any(a <= c <= b for a, b in silencios):
            continue
        perto = [(max(a - c, c - b), (a + b) / 2) for a, b in silencios
                 if max(a - c, c - b) <= ALCANCE_SILENCIO_S and out[i - 1] + 0.5 < (a + b) / 2 < cortes[i + 1] - 0.5]
        if perto:
            out[i] = min(perto)[1]
            mudou.append([round(c, 3), round(out[i], 3)])
    return out, mudou


def pontos_de_corte(silencios, total_s, palavras) -> list:
    """Escolhe, para cada fronteira entre blocos, o silêncio mais próximo da posição esperada pela
    proporção de palavras. Sem silêncio por perto (mais de 25% de um bloco), corta na proporção."""
    soma, acum, cortes, anterior = sum(palavras), 0, [], 0.0
    livres = sorted(silencios)
    for n in palavras[:-1]:
        acum += n
        esperado = total_s * acum / soma
        tolerancia = 0.25 * total_s * n / soma + 1.0
        candidatos = [(abs((a + b) / 2 - esperado), (a + b) / 2) for a, b in livres
                      if (a + b) / 2 > anterior + 1.0 and abs((a + b) / 2 - esperado) <= tolerancia]
        corte = min(candidatos)[1] if candidatos else esperado
        cortes.append(corte)
        anterior = corte
    return cortes


def gerar_voz_ato(con, episode_id, ato, blocos, pasta: Path, post=_post, transcrever=None) -> dict:
    """Um pedido de voz por ato (em vez de um por bloco), cortado nos silêncios entre os blocos.
    Devolve {ordem: wav do bloco}."""
    pasta.mkdir(parents=True, exist_ok=True)
    wav_ato = pasta / f'ato{ato}.wav'
    texto = VOZ_PAUSA_ENTRE_BLOCOS.join(b['narracao'] for b in blocos)
    palavras = [len(b['narracao'].split()) for b in blocos]
    seg_estimado = sum(palavras) / (140 / 60) * 1.5
    estimativa = _brl(seg_estimado * 25 * VOZ_USD_POR_M_SAIDA / 1e6) + 1
    op_id = f'{episode_id}:voz:ato{ato}'
    n = 1
    while True:                                          # voz paga e perdida: a nova chamada ganha outro registro
        row = con.execute('SELECT status FROM operations WHERE op_id = ?', (op_id,)).fetchone()
        if row and row['status'] == 'ok' and not wav_ato.exists():
            n += 1
            op_id = f'{episode_id}:voz:ato{ato}:r{n}'
            continue
        break
    with operacao(con, op_id, VOZ_MODELO, estimativa) as op:
        if not (op.resultado_existente and wav_ato.exists()):
            resp = post('interactions', _pedido_voz(texto))
            _gravar_wav(*_audio_da_resposta(resp), wav_ato)
            segundos = _duracao(wav_ato)
            tokens = _tokens_audio(resp, segundos)
            op.concluir(_brl(tokens * VOZ_USD_POR_M_SAIDA / 1e6), resultado=str(wav_ato),
                        unidades={'tokens_audio': tokens, 'segundos': round(segundos, 1)})
    saida = dividir_ato(wav_ato, blocos, pasta, transcrever=transcrever)
    ruins = _blocos_mal_ditos(wav_ato, blocos)
    refeito = con.execute("SELECT 1 FROM operations WHERE op_id LIKE ?", (f'{episode_id}:voz:ato{ato}:r%',)).fetchone()
    if ruins and not refeito:
        # um bloco quase irreconhecível some na média do ato (S06-04, S06-05): regrava o ato uma vez, e só uma
        print(f'voz: ato {ato} regravado, blocos com menos da metade das palavras reconhecida: {ruins}', flush=True)
        wav_ato.unlink()
        return gerar_voz_ato(con, episode_id, ato, blocos, pasta, post=post, transcrever=transcrever)
    return saida


def _blocos_mal_ditos(wav_ato: Path, blocos) -> list:
    try:
        d = json.loads(wav_ato.with_suffix('.alinhamento.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    return [b['ordem'] for b, f in zip(blocos, d.get('por_bloco') or [])
            if d.get('metodo') == 'whisper' and len(b['narracao'].split()) >= 8 and f < 0.5]



def dividir_ato(wav_ato: Path, blocos, pasta: Path, transcrever=None) -> dict:
    """Corta a voz do ato bloco a bloco. Primeiro pelo tempo de cada palavra (Whisper); se o Whisper não
    estiver instalado ou casar menos de 80% das palavras, cai no corte por silêncio. O diagnóstico vai para
    ato<n>.alinhamento.json ao lado do áudio (o relatório do episódio lê de lá)."""
    from tronqueira import alinhamento
    total = _duracao(wav_ato)
    palavras = [len(b['narracao'].split()) for b in blocos]
    diag = {'metodo': 'silencio'}
    palavras_blocos = None
    try:
        transcricao = (transcrever or alinhamento.transcrever)(wav_ato)
        r = alinhamento.alinhar([b['narracao'] for b in blocos], transcricao, total)
        diag = {'metodo': 'whisper', **{k: r[k] for k in ('casadas', 'por_bloco', 'sobras_inicio', 'texto_sobras_inicio', 'sobras')}}
        if r['casadas'] >= alinhamento.MIN_CASADAS:
            cortes, mexidos = encostar_no_silencio(r['cortes'], _silencios(wav_ato))
            if mexidos:
                diag['cortes_levados_ao_silencio'] = mexidos
            palavras_blocos = r['palavras']
        else:
            diag['metodo'] = 'silencio (whisper casou pouco)'
    except ImportError as e:
        diag['motivo'] = f'whisper indisponível: {e}'
    if not diag['metodo'] == 'whisper':
        cortes = [0.0] + pontos_de_corte(_silencios(wav_ato), total, palavras) + [total]
    diag['cortes'] = [round(c, 3) for c in cortes]
    wav_ato.with_suffix('.alinhamento.json').write_text(json.dumps(diag, ensure_ascii=False, indent=1), encoding='utf-8')
    saida = {}
    for i, b in enumerate(blocos):
        destino = pasta / f"b{b['ordem']:02d}.wav"
        # o corte cai no meio da pausa entre os blocos: cada um leva meia pausa antes e depois, o que mantém o ritmo da fala
        subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', str(wav_ato), '-ss', f'{cortes[i]:.3f}', '-to', f'{cortes[i + 1]:.3f}',
                        str(destino)], check=True)
        # tempos das palavras, contados do começo do trecho do bloco (a legenda do vídeo usa)
        rel = destino.with_suffix('.palavras.json')
        if palavras_blocos:
            rel.write_text(json.dumps([[p, round(a - cortes[i], 3), round(f - cortes[i], 3)] for p, a, f in palavras_blocos[i]],
                                      ensure_ascii=False), encoding='utf-8')
        elif rel.exists():
            rel.unlink()
        saida[b['ordem']] = destino
    return saida


# ---------------- imagens em lote ----------------

def _procura(obj, chave):
    """Acha a primeira ocorrência de uma chave num JSON aninhado (o formato do lote varia entre versões da API)."""
    if isinstance(obj, dict):
        if chave in obj:
            return obj[chave]
        for v in obj.values():
            r = _procura(v, chave)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = _procura(v, chave)
            if r is not None:
                return r
    return None


def _estado(job):
    texto = json.dumps(job)
    for fim in ('SUCCEEDED', 'FAILED', 'CANCELLED', 'EXPIRED'):
        if f'_STATE_{fim}' in texto:
            return fim
    return 'RODANDO'


def gerar_imagens_lote(con, episode_id, blocos, tradicao, pasta: Path, espera_max_s=3600,
                       post=_post, get=_get, dormir=time.sleep, lote_existente: str = None, retratos=None) -> dict:
    """Pede todas as imagens do episódio num lote só e espera o resultado. Devolve {ordem: caminho_1080p}.
    Com retratos do elenco, cada cena leva os de quem aparece nela, reduzidos (elenco.referencias compacto)."""
    from tronqueira.elenco import referencias
    pasta.mkdir(parents=True, exist_ok=True)

    def partes(b):
        refs, instrucao = referencias(b, retratos, compacto=True)
        return refs + [{'text': prompt_imagem(b, tradicao) + instrucao}]
    pedidos = [{'request': {'contents': [{'parts': partes(b)}],
                            'generationConfig': {'responseModalities': ['IMAGE'], 'imageConfig': {'aspectRatio': '16:9'}}},
                'metadata': {'key': f"b{b['ordem']:02d}"}} for b in blocos]
    estimativa = _brl(len(pedidos) * IMG_USD_LOTE) + 1
    with operacao(con, f'{episode_id}:imagens:lote', IMG_MODELO, estimativa, retomavel=True) as op:
        if op.resultado_existente:      # lote já pago e coletado: nunca criar outro (as faltas vão pelo avulso)
            return _resgatar_lote(con, episode_id, op.resultado_existente, blocos, pasta, get)
        lote_existente = lote_existente or op.retomada
        if lote_existente:              # retoma um lote criado numa execução anterior
            job = get(lote_existente)
        else:
            # criar lote não é idempotente (ai.google.dev/gemini-api/docs/batch-api): sem repetição automática. Um 5xx
            # aqui deixa a operação incerta e o lote é conferido com scripts/listar_lotes.py antes de qualquer reenvio.
            criar = post if post is not _post else (lambda c, corpo: _post(c, corpo, tentativas=1))
            job = criar(f'models/{IMG_MODELO}:batchGenerateContent',
                       {'batch': {'display_name': f'{episode_id}-imagens',
                                  'input_config': {'requests': {'requests': pedidos}}}})
        nome = job.get('name') or _procura(job, 'name')
        # registra o lote antes de esperar: se a espera estourar, ele é coletado depois (scripts/coletar_lote.py)
        (pasta / 'lote.json').write_text(json.dumps({'lote': nome, 'episodio': episode_id,
                                                     'blocos': [b['ordem'] for b in blocos]}), encoding='utf-8')
        op.anotar(nome)
        print(f'lote de imagens criado: {nome}', flush=True)
        inicio = time.time()
        while _estado(job) == 'RODANDO':
            if time.time() - inicio > espera_max_s:
                from .modelos import LotePendente
                raise LotePendente(nome)     # a referência já está anotada: a próxima execução retoma este lote
            dormir(30)
            job = get(nome)
        if _estado(job) != 'SUCCEEDED':
            op.concluir(0, resultado=f'lote {nome}: {_estado(job)}')
            raise RuntimeError(f'lote de imagens terminou em {_estado(job)}')
        saida, falhas = extrair_imagens(job, blocos, pasta)
        entregues = len(saida) + sum(1 for f in falhas if 'faixas' in f['motivo'] or f.get('cobrada'))
        op.concluir(_brl(entregues * IMG_USD_LOTE), resultado=nome,
                    unidades={'imagens': entregues, 'falhas': len(falhas), 'segundos_de_espera': round(time.time() - inicio)})
        return {'imagens': saida, 'falhas': falhas, 'lote': nome}


def _resgatar_lote(con, episode_id, nome, blocos, pasta: Path, get=_get) -> dict:
    """As imagens de um lote já pago: as da pasta, as guardadas em lote/ e, por último, as buscadas de novo no
    fornecedor (a consulta é de graça). Sem isto a retomada comprava tudo outra vez pelo avulso, ao dobro do preço
    (EP-0038, 26/12/2026: o saldo acabou na conferência, logo depois do lote pago).
    Do fornecedor só vêm as cenas que nunca foram conferidas: a que já tem parecer e não está na pasta foi reprovada
    ou apagada por uma pessoa, e não pode voltar."""
    pasta.mkdir(parents=True, exist_ok=True)
    for b in blocos:
        arq = f"b{b['ordem']:02d}.png"
        if not (pasta / arq).exists() and (pasta.parent / 'lote' / arq).exists():
            shutil.copy(pasta.parent / 'lote' / arq, pasta / arq)
    vistas = {r[0] for r in con.execute("SELECT op_id FROM operations WHERE op_id LIKE ? AND status = 'ok'",
                                        (f'{episode_id}:visao:b%:r0',))}
    faltam = [b for b in blocos if not (pasta / f"b{b['ordem']:02d}.png").exists()
              and f"{episode_id}:visao:b{b['ordem']:02d}:r0" not in vistas]
    falhas = []
    if faltam and str(nome).startswith('batches/'):
        try:
            _, falhas = extrair_imagens(get(nome), faltam, pasta, so_estas=True)
        except Exception as e:   # noqa: BLE001  (lote já expirado no fornecedor: o avulso cobre o que falta)
            falhas = [{'bloco': None, 'motivo': f'lote pago não pôde ser buscado de novo: {e}'[:200]}]
    saida = {b['ordem']: pasta / f"b{b['ordem']:02d}.png" for b in blocos if (pasta / f"b{b['ordem']:02d}.png").exists()}
    return {'imagens': saida, 'falhas': falhas, 'lote': nome}


def extrair_imagens(job, blocos, pasta: Path, so_estas=False):
    """Salva as imagens de um lote concluído, já tratadas em 1080p. Devolve ({ordem: caminho}, falhas)."""
    respostas = _procura(job, 'inlinedResponses')
    if isinstance(respostas, dict):
        respostas = respostas.get('inlinedResponses', [])
    saida, falhas = {}, []
    esperadas = {f"b{b['ordem']:02d}" for b in blocos}
    for r in respostas or []:
        # só a chave identifica a cena: a ordem das respostas inline não é garantida, então resposta sem chave
        # conhecida é descartada em vez de ir para o bloco da mesma posição (PROD-OPT-01)
        chave = (r.get('metadata') or {}).get('key')
        dados = _procura(r, 'inlineData')
        if chave not in esperadas and so_estas and re.fullmatch(r'b\d\d', str(chave)):
            continue                     # resgate parcial: as outras cenas do lote já estão na pasta
        if chave not in esperadas:
            falhas.append({'bloco': None, 'motivo': f'resposta sem chave de bloco conhecida ({chave!r}): descartada',
                           'cobrada': bool(dados)})
            continue
        ordem = int(chave[1:])
        if not dados:
            falhas.append({'bloco': ordem, 'motivo': json.dumps(r)[:300]})
            continue
        bruta = pasta / f'{chave}_bruta.png'
        bruta.write_bytes(base64.b64decode(dados['data']))
        final = pasta / f'{chave}.png'
        t = tratar_imagem(bruta, final)
        if t['ok']:
            saida[ordem] = final
        else:
            falhas.append({'bloco': ordem, 'motivo': t['motivo']})
    return saida, falhas


def cancelar_lote(nome, post=_post) -> dict:
    """Cancela um lote parado. Pedidos não processados não são cobrados."""
    return post(f'{nome}:cancel', {})


def _correcao_anacronismo(parecer):
    if not isinstance(parecer, dict) or parecer.get('ok') is not False:
        return ''
    motivo = parecer.get('motivo')
    motivos = parecer.get('motivos')
    if isinstance(motivos, list) and 'personagem_trocado' in motivos and 'anacronismo' not in motivos:
        return ' The previous attempt drew a different person: match the reference faces, age, skin tone and clothing exactly.'
    if not isinstance(motivos, list) or 'anacronismo' not in motivos:
        return ''
    if not isinstance(motivo, str) or not motivo.strip():
        return ''
    return ' Remova os anacronismos: ' + motivo.strip()


def _correcao_guardada(con, episode_id, ordem):
    prefixo = f"{episode_id}:visao:b{ordem:02d}:r"
    row = con.execute(
        "SELECT result_ref FROM operations WHERE op_id LIKE ? AND status='ok' "
        "ORDER BY CAST(substr(op_id, ?) AS INTEGER) DESC LIMIT 1",
        (prefixo + '%', len(prefixo) + 1),
    ).fetchone()
    if row:
        try:
            return _correcao_anacronismo(json.loads(row[0]))
        except (ValueError, TypeError):
            pass  # parecer antigo sem JSON utilizável
    return ''


def gerar_imagens_avulsas(con, episode_id, blocos, tradicao, pasta: Path, post=_post, conferir=None, retratos=None) -> dict:
    """Todas as imagens pelo modo normal (preço cheio, segundos por imagem). Duas tentativas por imagem."""
    pasta.mkdir(parents=True, exist_ok=True)
    saida, falhas = {}, []
    for b in blocos:
        p = pasta / f"b{b['ordem']:02d}.png"
        if p.exists():                                   # restaurada da guarda: não gera de novo
            saida[b['ordem']] = p
            continue
        p = None
        # as tentativas já pagas em execuções anteriores são só consultadas (de graça); depois, até 3 novas
        ja = con.execute('SELECT COUNT(*) FROM operations WHERE op_id LIKE ?',
                         (f"{episode_id}:imagem:b{b['ordem']:02d}:r%",)).fetchone()[0]
        correcao = _correcao_guardada(con, episode_id, b['ordem']) if ja else ''
        for tentativa in range(1, ja + 4):
            try:
                p = gerar_imagem_avulsa(con, episode_id, b, tradicao, pasta, tentativa, post=post, conferir=conferir,
                                        correcao=correcao, retratos=retratos)
            except (TetoAtingido, CotaEsgotada, SaldoFornecedorEsgotado, OperacaoIncerta):
                raise                                    # teto, cota, saldo e operação incerta param tudo
            except Exception as e:                       # erro de uma imagem não derruba o episódio
                # Se a chamada paga ficou com resultado desconhecido (ex.: rede caiu depois do envio), não abrir
                # outra tentativa com ID novo: seria pagar de novo sem saber se a primeira foi cobrada.
                for tipo in ('imagem', 'visao'):
                    r = con.execute('SELECT status FROM operations WHERE op_id = ?',
                                    (f"{episode_id}:{tipo}:b{b['ordem']:02d}:r{tentativa}",)).fetchone()
                    if r is not None and r[0] in ('pending', 'unknown'):
                        raise OperacaoIncerta(f"{episode_id}:{tipo}:b{b['ordem']:02d}:r{tentativa}: "
                                              'resultado desconhecido; reconciliar antes de refazer') from e
                if isinstance(e, ImagemReprovada):
                    correcao = e.correcao
                falhas.append({'bloco': b['ordem'], 'tentativa': tentativa, 'motivo': str(e)[:200]})
                continue
            if p:
                break
        if p:
            saida[b['ordem']] = p
    return {'imagens': saida, 'falhas': falhas, 'lote': None}


class ImagemReprovada(RuntimeError):
    def __init__(self, parecer):
        super().__init__(f"visão reprovou: {parecer.get('motivos')} ({parecer.get('motivo')})")
        self.correcao = _correcao_anacronismo(parecer)


def gerar_imagem_avulsa(con, episode_id, bloco, tradicao, pasta: Path, tentativa=1, post=_post, conferir=None, correcao='',
                        retratos=None) -> Path:
    """Uma imagem pelo modo normal (preço cheio). Depois de tratada (faixas pretas), passa pela conferência por visão
    (`conferir(con, op_id, arquivo, bloco)`); reprovada, o arquivo é apagado e a falha diz o motivo."""
    final = pasta / f"b{bloco['ordem']:02d}.png"
    with operacao(con, f"{episode_id}:imagem:b{bloco['ordem']:02d}:r{tentativa}", IMG_MODELO, _brl(IMG_USD_AVULSA) + 1) as op:
        if op.resultado_existente:
            # já paga numa execução anterior: usa o arquivo guardado; se ele se perdeu, a próxima tentativa gera outra
            return final if final.exists() else None
        from tronqueira.elenco import referencias   # S05-01: retratos de quem aparece na cena, quando ligado
        refs, instrucao = referencias(bloco, retratos)
        resp = post(f'models/{IMG_MODELO}:generateContent',
                    {'contents': [{'parts': refs + [{'text': prompt_imagem(bloco, tradicao) + instrucao + correcao}]}],
                     'generationConfig': {'responseModalities': ['IMAGE'], 'imageConfig': {'aspectRatio': '16:9'}}})
        dados = _procura(resp, 'inlineData')
        op.concluir(_brl(IMG_USD_AVULSA), resultado=f"b{bloco['ordem']:02d}")
        if not dados:
            return None
        bruta = pasta / f"b{bloco['ordem']:02d}_r{tentativa}_bruta.png"
        bruta.write_bytes(base64.b64decode(dados['data']))
    if not tratar_imagem(bruta, final)['ok']:
        return None
    if conferir:
        j = conferir(con, f"{episode_id}:visao:b{bloco['ordem']:02d}:r{tentativa}", final, bloco)
        if not j.get('ok'):
            final.unlink()
            raise ImagemReprovada(j)
    return final
