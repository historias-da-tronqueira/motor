"""Chamada aos modelos de linguagem (Gemini e Claude) só com a biblioteca padrão.

Cada função devolve (resposta_json, uso), onde `uso` é o consumo informado pelo fornecedor.
Erros seguem as três classes do livro-caixa:
- ErroNaoCobrado: o fornecedor recusou antes de processar (HTTP 400/401/403/404/413/429);
- RespostaInvalida: houve cobrança (o uso veio), mas a resposta não é um JSON utilizável;
- qualquer outra exceção: resultado desconhecido → a operação fica 'unknown' e não se repete.

Preços em dólar por milhão de tokens, conferidos em 12 e 13/11/2026. O câmbio vem da variável
CAMBIO_USD_BRL (padrão 5,60, conservador); o custo em centavos é sempre arredondado para cima.
"""
import base64
import json
import math
import os
import random
import re
import ssl
import time
import urllib.error
import urllib.request

from .livro_caixa import ErroNaoCobrado, SaldoFornecedorEsgotado, credito_esgotado

PRECOS = {
    # modelo: (entrada US$/M, saída US$/M, fornecedor)
    'gemini-3.5-flash-lite': (0.30, 2.50, 'gemini'),  # recomendado pelo Google para projetos novos
    'gemini-2.5-flash-lite': (0.10, 0.40, 'gemini'),  # só atende contas que já o usavam (404 em conta nova)
    'claude-haiku-5-5': (0.10, 0.50, 'anthropic'),   # prompts até 100 mil tokens
    'claude-sonnet-5-5': (2.00, 10.00, 'anthropic'),
}
CHAVE = {'gemini': 'GEMINI_API_KEY', 'anthropic': 'ANTHROPIC_API_KEY'}
# Claude 5.x raciocina por padrão, e o raciocínio consome o teto de saída (cortava roteiros no teste
# de 13/11/2026). Haiku 5.5 aceita "disabled"; Sonnet 5.5 recusa "disabled" (400) e usa "between_tools",
# que desliga o raciocínio prévio. Fonte: platform.claude.com/docs/en/build-with-claude/thinking
# Cache de prompt da Anthropic (platform.claude.com/docs/en/build-with-claude/prompt-caching, conferido em
# 04/12/2026): escrita no cache de 5 min custa 1,25x a entrada; leitura custa 0,05x no Sonnet 5.5 e 0,1x no
# Haiku 5.5; mínimo de 512 tokens (abaixo disso o pedido segue sem cache e sem erro). `input_tokens` não inclui
# os tokens lidos nem os escritos no cache: os três são cobrados separadamente.
ESCRITA_CACHE = 1.25
LEITURA_CACHE = {'claude-sonnet-5-5': 0.05, 'claude-haiku-5-5': 0.10}
RACIOCINIO_CLAUDE = {'claude-haiku-5-5': {'type': 'disabled'}, 'claude-sonnet-5-5': {'type': 'between_tools'}}
RECUSAS_NAO_COBRADAS = (400, 401, 403, 404, 413, 429)


class TextoComCache(str):
    """Texto do pedido cujo começo (até `fixo_ate`) se repete entre chamadas seguidas — o dossiê, a escaleta e os
    catálogos nos atos do roteiro. Para os outros fornecedores e para os testes é um texto comum; na Anthropic o
    começo vai num bloco com cache_control, e o sistema também."""
    fixo_ate = 0


def json_com_trecho_fixo(fixo: dict, variavel: dict) -> TextoComCache:
    """Um objeto JSON com as chaves fixas primeiro. O texto é idêntico ao json.dumps do dicionário unido nessa ordem;
    o corte fica logo depois da última chave fixa, para o trecho cacheado ser byte a byte o mesmo em todos os atos."""
    if not fixo or not variavel:
        return TextoComCache(json.dumps({**fixo, **variavel}, ensure_ascii=False))
    a = json.dumps(fixo, ensure_ascii=False)[:-1] + ', '
    b = json.dumps(variavel, ensure_ascii=False)[1:]
    t = TextoComCache(a + b)
    t.fixo_ate = len(a)
    return t


class RespostaInvalida(RuntimeError):
    def __init__(self, msg, uso, texto=None):
        super().__init__(msg)
        self.uso = uso
        self.texto = texto


def fornecedor(modelo: str) -> str:
    if modelo not in PRECOS:
        raise ValueError(f'modelo não aprovado: {modelo}')
    return PRECOS[modelo][2]


def tokens_de(uso: dict) -> tuple:
    """Normaliza o uso dos dois fornecedores para (entrada, saída). Na Anthropic a entrada soma os tokens fora do
    cache, os escritos e os lidos."""
    if 'input_tokens' in uso:                                   # Anthropic
        entrada = (uso['input_tokens'] + (uso.get('cache_creation_input_tokens') or 0)
                   + (uso.get('cache_read_input_tokens') or 0))
        return entrada, uso['output_tokens']
    entrada = uso.get('promptTokenCount', 0)                    # Gemini (raciocínio conta como saída)
    saida = (uso.get('candidatesTokenCount') or 0) + (uso.get('thoughtsTokenCount') or 0)
    return entrada, saida


# Lote da Anthropic (Message Batches) e do Gemini (Batch API): metade do preço na entrada e na saída, resultado em
# até 24 h (quase sempre bem antes). Os multiplicadores do cache se aplicam por cima do desconto.
# Fontes: platform.claude.com/docs/en/about-claude/pricing e ai.google.dev/gemini-api/docs/batch-mode (06/12/2026).
DESCONTO_LOTE = 0.5
ESPERA_LOTE_S = int(os.environ.get('TRONQUEIRA_ESPERA_LOTE_S', '2700'))   # 45 min por pedido


def lote_ativo() -> bool:
    """Chamadas da Anthropic e imagens vão por lote, salvo TRONQUEIRA_LOTE=0 (volta ao preço cheio, na hora)."""
    return os.environ.get('TRONQUEIRA_LOTE', '1') != '0'


class LotePendente(RuntimeError):
    """O lote não terminou dentro da espera. A referência fica anotada na operação para a próxima execução."""
    def __init__(self, referencia):
        super().__init__(f'lote {referencia} ainda processando; será retomado na próxima execução')
        self.referencia = referencia


def custo_centavos(modelo: str, uso: dict, lote: bool = False) -> int:
    p_in, p_out, _ = PRECOS[modelo]
    if lote:
        p_in, p_out = p_in * DESCONTO_LOTE, p_out * DESCONTO_LOTE
    if 'input_tokens' in uso:                                   # Anthropic: cada parte da entrada no seu preço
        ent = (uso['input_tokens'] + (uso.get('cache_creation_input_tokens') or 0) * ESCRITA_CACHE
               + (uso.get('cache_read_input_tokens') or 0) * LEITURA_CACHE.get(modelo, 0.10))
        sai = uso['output_tokens']
    else:
        ent, sai = tokens_de(uso)
    usd = (ent * p_in + sai * p_out) / 1e6
    return math.ceil(usd * float(os.environ.get('CAMBIO_USD_BRL', '5.60')) * 100)


def estimativa_centavos(modelo: str, sistema: str, usuario: str, max_saida: int, lote: bool = False) -> int:
    """Reserva antes da chamada: 1 token a cada 3 caracteres (folgado) + saída máxima."""
    entrada = (len(sistema) + len(usuario)) // 3
    return custo_centavos(modelo, {'input_tokens': entrada, 'output_tokens': max_saida}, lote=lote)


TRANSITORIOS = (429, 500, 502, 503, 504)   # o Google recomenda repetir com espera crescente
ESPERAS = (2, 4, 8, 16)                      # segundos (+ até 1 s aleatório)


def _post(url, corpo, cabecalhos, timeout=300, dormir=time.sleep, tentativas=None):
    """`tentativas=1` para pedidos que não podem ser repetidos (criar lote não é idempotente)."""
    req = urllib.request.Request(url, data=json.dumps(corpo, ensure_ascii=False).encode('utf-8'),
                                 headers=cabecalhos, method='POST')
    maximo = len(ESPERAS) + 1 if tentativas is None else tentativas
    for tentativa in range(maximo):
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            corpo_erro = e.read().decode(errors='replace')[:300]
            if credito_esgotado(e.code, corpo_erro):
                raise SaldoFornecedorEsgotado(f'HTTP {e.code}: crédito pré-pago esgotado') from None
            if e.code in TRANSITORIOS and tentativa < maximo - 1:
                dormir(ESPERAS[tentativa] + random.random())
                continue
            if e.code in RECUSAS_NAO_COBRADAS:
                raise ErroNaoCobrado(f'HTTP {e.code}: {corpo_erro}') from None
            raise RuntimeError(f'HTTP {e.code}: resultado desconhecido') from None


def _get(url, cabecalhos, timeout=120, texto=False):
    """Consulta de graça (estado e resultado de lote). Erro de rede sobe: quem chama decide se espera e tenta de novo."""
    req = urllib.request.Request(url, headers=cabecalhos, method='GET')
    with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()) as r:
        bruto = r.read().decode('utf-8')
    return bruto if texto else json.loads(bruto)


def _json_do_texto(texto: str):
    """JSON da resposta. Aceita cerca de código e texto antes ou depois do objeto (o Sonnet às vezes abre com
    uma frase): tenta o texto inteiro, depois o conteúdo da cerca, depois do primeiro '{' ao último '}'."""
    s = (texto or '').strip()
    candidatos = [s]
    m = re.search(r'```(?:json)?\s*(.*?)\s*```', s, flags=re.S)
    if m:
        candidatos.append(m.group(1))
    i, j = s.find('{'), s.rfind('}')
    if 0 <= i < j:
        candidatos.append(s[i:j + 1])
    for c in candidatos:
        try:
            return json.loads(c)
        except ValueError:
            continue
    # Vários objetos no texto (o modelo responde, se corrige e manda uma "resposta final"): vale o último objeto
    # completo. Em 14/12 a escolha de cortes extras do EP-0015 veio assim e caiu inteira como resposta inválida.
    objetos, dec, k = [], json.JSONDecoder(), s.find('{')
    while 0 <= k < len(s):
        try:
            obj, fim = dec.raw_decode(s, k)
        except ValueError:
            k = s.find('{', k + 1)
            continue
        if isinstance(obj, dict):
            objetos.append(obj)
        k = s.find('{', fim)
    if objetos:
        return objetos[-1]
    raise ValueError('sem JSON na resposta')


def raciocinio(modelo: str) -> dict:
    """Gemini 2.5 desliga o raciocínio com thinkingBudget=0; os 3.x usam thinkingLevel
    ('minimal' é o menor nível aceito pelos Flash-Lite). Raciocínio é cobrado como saída."""
    return {'thinkingBudget': 0} if modelo.startswith('gemini-2.5') else {'thinkingLevel': 'minimal'}


def chamar(modelo: str, sistema: str, usuario: str, max_saida: int, temperatura: float = 0.9, imagem=None):
    """imagem: bytes de um PNG ou lista de (mime, bytes), na ordem em que o pedido as cita."""
    imagens = [('image/png', imagem)] if isinstance(imagem, (bytes, bytearray)) else (imagem or [])
    forn = fornecedor(modelo)
    chave = os.environ.get(CHAVE[forn])
    if not chave:
        raise ErroNaoCobrado(f'falta a variável {CHAVE[forn]}')
    if forn == 'gemini':
        dados = _post(f'https://generativelanguage.googleapis.com/v1beta/models/{modelo}:generateContent',
                      {'systemInstruction': {'parts': [{'text': sistema}]},
                       'contents': [{'role': 'user', 'parts': [{'text': usuario}] + (
                           [{'inlineData': {'mimeType': m, 'data': base64.b64encode(d).decode()}} for m, d in imagens])}],
                       'generationConfig': {'responseMimeType': 'application/json', 'temperature': temperatura,
                                            'maxOutputTokens': max_saida, 'thinkingConfig': raciocinio(modelo)}},
                      {'Content-Type': 'application/json', 'x-goog-api-key': chave})
        uso = dados.get('usageMetadata') or {}
        cand = (dados.get('candidates') or [{}])[0]
        if cand.get('finishReason') == 'MAX_TOKENS':
            raise RespostaInvalida('resposta cortada no limite de tokens', uso)
        texto = ''.join(p.get('text', '') for p in cand.get('content', {}).get('parts', []))
    else:
        dados = _post('https://api.anthropic.com/v1/messages', corpo_anthropic(modelo, sistema, usuario, max_saida),
                      _cabecalhos_anthropic(chave))
        return resposta_anthropic(dados)
    try:
        return _json_do_texto(texto), uso
    except ValueError:
        raise RespostaInvalida('a resposta não é JSON', uso, texto) from None


def _cabecalhos_anthropic(chave):
    return {'Content-Type': 'application/json', 'x-api-key': chave, 'anthropic-version': '2023-06-01'}


def corpo_anthropic(modelo, sistema, usuario, max_saida) -> dict:
    sistema_final = sistema + '\nResponda somente com um objeto JSON.'
    corte = getattr(usuario, 'fixo_ate', 0)
    if corte:   # cache: o sistema e o trecho fixo do pedido; o texto enviado é o mesmo, só dividido em blocos
        cc = {'type': 'ephemeral'}
        corpo = {'model': modelo, 'max_tokens': max_saida,
                 'system': [{'type': 'text', 'text': sistema_final, 'cache_control': cc}],
                 'messages': [{'role': 'user', 'content': [
                     {'type': 'text', 'text': str(usuario[:corte]), 'cache_control': cc},
                     {'type': 'text', 'text': str(usuario[corte:])}]}]}
    else:
        corpo = {'model': modelo, 'max_tokens': max_saida, 'system': sistema_final,
                 'messages': [{'role': 'user', 'content': str(usuario)}]}
    if modelo in RACIOCINIO_CLAUDE:
        corpo['thinking'] = RACIOCINIO_CLAUDE[modelo]
    return corpo


def resposta_anthropic(dados: dict):
    """(JSON da resposta, uso) de uma mensagem da Anthropic, venha ela da chamada normal ou do resultado do lote."""
    uso = dados.get('usage') or {}
    texto = ''.join(b.get('text', '') for b in dados.get('content', []) if b.get('type') == 'text')
    if dados.get('stop_reason') == 'max_tokens':
        # o texto cortado vai junto para o log: em 07, 09 e 11/12 o ato 2 bateu o teto três vezes seguidas e o
        # registro não mostrava se era raciocínio, repetição em laço ou só um ato longo demais
        tipos = sorted({b.get('type') for b in dados.get('content', [])})
        raise RespostaInvalida(f'resposta cortada no limite de tokens (blocos: {",".join(tipos) or "nenhum"})', uso,
                               texto=texto)
    try:
        return _json_do_texto(texto), uso
    except ValueError:
        raise RespostaInvalida('a resposta não é JSON', uso, texto) from None


URL_LOTES = 'https://api.anthropic.com/v1/messages/batches'


def chamar_lote_claude(modelo: str, sistema: str, usuario: str, max_saida: int, lote_existente: str = None,
                       ao_criar=None, espera_max_s: int = None, post=_post, get=_get, dormir=time.sleep):
    """O mesmo pedido de `chamar`, enviado como lote de um item (metade do preço). Espera o fim e devolve
    (resposta_json, uso). `ao_criar(id)` é chamado logo depois da criação, para a referência ficar gravada antes da
    espera; `lote_existente` retoma um lote criado numa execução anterior. Estoura a espera → LotePendente.
    Resultado com erro, cancelado ou expirado não é cobrado (ErroNaoCobrado)."""
    chave = os.environ.get(CHAVE['anthropic'])
    if not chave:
        raise ErroNaoCobrado(f"falta a variável {CHAVE['anthropic']}")
    cab = _cabecalhos_anthropic(chave)
    if lote_existente:
        bid = lote_existente
    else:
        criado = post(URL_LOTES, {'requests': [{'custom_id': 'r1',
                                                'params': corpo_anthropic(modelo, sistema, usuario, max_saida)}]},
                      cab, tentativas=1)
        bid = criado['id']
        if ao_criar:
            ao_criar(bid)
    espera = ESPERA_LOTE_S if espera_max_s is None else espera_max_s
    inicio, falhas_rede = time.time(), 0
    while True:
        try:
            estado = get(f'{URL_LOTES}/{bid}', cab)
            falhas_rede = 0
        except (urllib.error.URLError, OSError):        # consulta é de graça: a rede pode falhar e tentamos de novo
            falhas_rede += 1
            if falhas_rede > 5:
                raise
            estado = {}
        if estado.get('processing_status') == 'ended':
            break
        if time.time() - inicio > espera:
            raise LotePendente(bid)
        dormir(20)
    linhas = [l for l in get(estado['results_url'], cab, texto=True).splitlines() if l.strip()]
    resultado = (json.loads(linhas[0]).get('result') or {}) if linhas else {}
    tipo = resultado.get('type')
    if tipo == 'succeeded':
        return resposta_anthropic(resultado.get('message') or {})
    if tipo in ('canceled', 'expired'):
        raise ErroNaoCobrado(f'lote {bid}: {tipo}')
    erro = (resultado.get('error') or {}).get('error') or resultado.get('error') or {}
    if tipo == 'errored' and erro.get('type') == 'invalid_request_error':
        raise ErroNaoCobrado(f"lote {bid}: {erro.get('message', '')[:200]}")
    raise RuntimeError(f'lote {bid}: resultado {tipo!r} ({json.dumps(erro)[:200]}): desconhecido')
