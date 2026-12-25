"""Alinhamento da voz ao roteiro pelo tempo de cada palavra (Whisper).

Por que existe: a voz de um ato inteiro vem num arquivo só e precisa ser cortada bloco a bloco, cada
pedaço sob a sua imagem. Cortar nos silêncios falhou no piloto (14/11/2026): as pausas entre parágrafos
têm o mesmo tamanho das pausas dentro da frase. E a transcrição revelou um segundo defeito, a voz lendo
a instrução de direção em voz alta. Com o tempo de cada palavra, o corte cai exatamente entre a última
palavra de um bloco e a primeira do seguinte, e tudo o que não é do roteiro (instrução lida, etiqueta
de pausa falada) fica de fora e é relatado.
"""
import difflib
import re
import subprocess
import unicodedata
from pathlib import Path

MODELO_WHISPER = 'small'          # int8 na CPU: ~25 s por minuto de áudio no runner do GitHub
MIN_CASADAS = 0.80                # abaixo disso o alinhamento não é confiável: volta ao corte por silêncio
FOLGA_INICIO_S = 0.15             # respiro antes da primeira palavra de um ato
_modelo = None


def normalizar(palavra: str) -> str:
    p = unicodedata.normalize('NFKD', palavra.lower())
    p = ''.join(c for c in p if not unicodedata.combining(c))
    return re.sub(r'[^a-z0-9]', '', p)


def transcrever(wav: Path) -> list:
    """[(palavra, início_s, fim_s), ...] com faster-whisper. O áudio vai como amostras (ffmpeg),
    sem depender do decodificador interno da biblioteca."""
    global _modelo
    import numpy as np
    from faster_whisper import WhisperModel
    if _modelo is None:
        _modelo = WhisperModel(MODELO_WHISPER, device='cpu', compute_type='int8')
    pcm = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(wav), '-f', 's16le', '-ac', '1', '-ar', '16000', '-'],
                         capture_output=True, check=True).stdout
    audio = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768
    segmentos, _ = _modelo.transcribe(audio, language='pt', word_timestamps=True, beam_size=5)
    return [(w.word.strip(), float(w.start), float(w.end)) for s in segmentos for w in s.words]


def alinhar(textos_blocos: list, transcricao: list, total_s: float) -> dict:
    """Devolve {'cortes': [início do bloco 1, fronteira 1|2, ..., fim], 'casadas': fração das palavras do roteiro
    achadas no áudio, 'sobras_inicio': palavras faladas antes do bloco 1 (instrução lida, por exemplo),
    'sobras': todas as palavras faladas que não são do roteiro}.

    Fronteira entre os blocos i e i+1: o meio do intervalo entre a palavra falada que antecede a primeira
    palavra do bloco i+1 e essa primeira palavra."""
    roteiro, dono, original = [], [], []
    for i, t in enumerate(textos_blocos):
        for p in t.split():
            n = normalizar(p)
            if n:
                roteiro.append(n)
                dono.append(i)
                original.append(p)
    falado = [normalizar(w[0]) for w in transcricao]
    sm = difflib.SequenceMatcher(None, roteiro, falado, autojunk=False)
    par = {}                                  # índice no roteiro -> índice no falado
    for a, b, n in sm.get_matching_blocks():
        for k in range(n):
            par[a + k] = b + k
    casadas = len(par) / max(1, len(roteiro))
    usados = set(par.values())

    nblocos = len(textos_blocos)
    primeira = []                             # índice falado da 1ª palavra de cada bloco (recuado sobre palavras mal ouvidas)
    for i in range(nblocos):
        idx = [k for k in range(len(roteiro)) if dono[k] == i]
        achadas = [k for k in idx if k in par]
        if not achadas:
            primeira.append(None)
            continue
        k0 = achadas[0]
        recuo = k0 - idx[0]                   # palavras do começo do bloco que o Whisper ouviu diferente
        j = par[k0]
        while recuo > 0 and j - 1 >= 0 and (j - 1) not in usados:
            j -= 1
            recuo -= 1
        primeira.append(j)

    def fronteira(j):
        if j is None:
            return None
        if j == 0:
            return max(0.0, transcricao[0][1] - FOLGA_INICIO_S)
        return (transcricao[j - 1][2] + transcricao[j][1]) / 2

    cortes = [fronteira(j) for j in primeira]
    # bloco 1: começa no áudio inteiro, a menos que haja fala estranha antes dele
    sobras_inicio = primeira[0] if primeira[0] is not None else 0
    if sobras_inicio == 0:
        cortes[0] = 0.0
    else:
        cortes[0] = max(cortes[0], transcricao[primeira[0]][1] - FOLGA_INICIO_S)
    # blocos sem nenhuma palavra achada: interpola pela proporção de palavras
    for i in range(1, nblocos):
        if cortes[i] is None:
            cortes[i] = cortes[i - 1] + 0.01
    cortes.append(total_s)
    for i in range(1, len(cortes)):           # cortes sempre crescentes
        cortes[i] = max(cortes[i], cortes[i - 1] + 0.01)
    sobras = [transcricao[j][0] for j in range(len(transcricao)) if j not in usados]
    # tempo de cada palavra do roteiro (para a legenda): a achada usa o tempo falado; a não achada é interpolada
    # entre as vizinhas achadas (ou ocupa o intervalo do seu bloco, se o bloco não tem nenhuma achada)
    tempos = [None] * len(roteiro)
    for k, j in par.items():
        tempos[k] = (transcricao[j][1], transcricao[j][2])
    k = 0
    while k < len(roteiro):
        if tempos[k] is not None:
            k += 1
            continue
        fim_buraco = k
        while fim_buraco < len(roteiro) and tempos[fim_buraco] is None:
            fim_buraco += 1
        ini_t = tempos[k - 1][1] if k > 0 else cortes[dono[k]]
        fim_t = tempos[fim_buraco][0] if fim_buraco < len(roteiro) else cortes[-1]
        passo = max(0.0, fim_t - ini_t) / (fim_buraco - k)
        for m in range(k, fim_buraco):
            tempos[m] = (ini_t + passo * (m - k), ini_t + passo * (m - k + 1))
        k = fim_buraco
    palavras_por_bloco = [[] for _ in textos_blocos]
    for k, (ini_t, fim_t) in enumerate(tempos):
        palavras_por_bloco[dono[k]].append((original[k], round(ini_t, 3), round(fim_t, 3)))
    por_bloco = [round(sum(1 for k in par if dono[k] == i) / max(1, dono.count(i)), 2) for i in range(nblocos)]
    return {'por_bloco': por_bloco, 'palavras': palavras_por_bloco, 'cortes': cortes, 'casadas': round(casadas, 3), 'sobras_inicio': sobras_inicio,
            'texto_sobras_inicio': ' '.join(w[0] for w in transcricao[:sobras_inicio]), 'sobras': sobras}
