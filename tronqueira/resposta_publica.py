"""Checagem determinística de todo texto que o canal publica como comentário ou resposta (auditoria S13-03).

A política (docs/COMENTARIOS.md) é aplicada pelo juízo da rotina; isto é a trava de código que vem antes do envio,
para o que nunca pode sair, mesmo se o juízo falhar ou se um comentário tentar induzir a resposta:
- vazio ou acima do limite (300 caracteres na resposta, 500 no comentário-pergunta);
- link, e-mail, telefone, @ de perfil, pedido de contato fora do canal ou de dinheiro (pix, whatsapp, privado);
- instrução de prática: ritual, oferenda, banho, simpatia, trabalho, "como fazer", "passo a passo";
- oferta de consulta, jogo ou previsão;
- falar da religião da pessoa (o orixá, a entidade, o guia ou o terreiro dela) — a pergunta aprovada sobre
  "na sua casa essa história é contada assim?" é sobre a versão da história e continua permitida;
- prometer data de episódio.
"""
from __future__ import annotations

import re
import unicodedata

LIMITE_RESPOSTA, LIMITE_PERGUNTA = 300, 500


def _n(t: str) -> str:
    t = unicodedata.normalize('NFKD', t or '').encode('ascii', 'ignore').decode().lower()
    return re.sub(r'\s+', ' ', t)


REGRAS = [
    ('link', re.compile(r'https?://|www\.|\b[a-z0-9-]+\.(com|br|net|org|io|me|ly|gl|site|link)\b')),
    ('contato', re.compile(r'[\w.+-]+@[\w-]+\.\w+|(?<!\w)@[a-z0-9_.]{3,}|\(?\b\d{2}\)?\s?9?\d{4}[-\s]?\d{4}\b|'
                           r'\b(whats ?app|zap|telegram|direct|dm|privado|inbox|pix|chave pix|me chama|chama no)\b')),
    ('instrucao de pratica', re.compile(
        r'\b(como fazer|passo a passo|receita|simpatia|amarracao|despacho|ebo|trabalho (para|pra|de amor)|'
        r'banho de (descarrego|ervas|sal)|acenda|ofereca|oferte|despache|coloque (uma|um|a|o) (vela|oferenda|copo|prato)|'
        r'faca (um|uma) (oferenda|trabalho|banho|despacho|firmeza)|firme (sua|seu|a|o)|risque|tome (um|o) banho)\b')),
    ('consulta', re.compile(r'\b(jogo|jogar|jogo de buzios|consulta|consultar|previsao|leitura de cartas|'
                            r'posso (te )?ajudar com|faco (consulta|jogo|trabalho))\b(?!.{0,40}\b(sua casa|quem cuida)\b)')),
    ('religiao da pessoa', re.compile(
        r'\b(seu|teu) (orixa|guia|exu|santo|pai de santo|terreiro|caboclo|preto velho)\b|'
        r'\b(sua|tua) (entidade|religiao|pombagira|pomba gira|mae de santo|fe)\b|'
        r'\bvoce (e|eh) (da|de|do) (umbanda|candomble|quimbanda|macumba|religiao|terreiro)\b|\bfilh[oa] de (qual|que) (orixa|santo)\b')),
    ('promessa de data', re.compile(
        r'\b(sai|vem|lanca|lancamos|publicamos|chega)\w* (amanha|semana que vem|no proximo (sabado|domingo|mes)|dia \d)')),
]


def checar(texto: str, limite: int = LIMITE_RESPOSTA) -> list[str]:
    t = (texto or '').strip()
    if not t:
        return ['texto vazio']
    erros = []
    if len(t) > limite:
        erros.append(f'{len(t)} caracteres (máximo {limite})')
    n = _n(t)
    for nome, rx in REGRAS:
        m = rx.search(n)
        if m:
            erros.append(f'{nome}: "{m.group(0)}"')
    return erros
