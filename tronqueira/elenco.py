"""Elenco do episódio: um retrato de referência por personagem, mandado junto em cada cena (auditoria S05-01, S18-05).

Cada imagem é desenhada sozinha, sem ver as anteriores: o mesmo personagem mudava de rosto, de idade e de roupa de uma
cena para a outra (relato do episódio de Exu). O modelo de imagem do Gemini aceita imagens de referência junto do
texto. Então:
- a escaleta lista os personagens com a aparência em uma frase (idade, pele, rosto, cabelo, roupa, um traço marcante);
- cada bloco diz quem aparece na imagem (tela.personagens);
- antes das cenas, sai um retrato de cada personagem, no estilo e no tom do canal (uma imagem paga por personagem,
  cerca de R$ 0,30 por episódio);
- cada cena leva os retratos de quem aparece nela (até 3), com a instrução de manter rosto, cabelo e roupa.

Desligado (ATIVO = False) até a primeira prova com imagem real, depois da recarga do Gemini e com o ok do titular. A
conferência da troca de rosto pela visão (S05-02) vem depois: a chamada de visão hoje manda uma imagem só.
"""
import base64
import re
import unicodedata
from pathlib import Path

ATIVO = False
MAX_POR_CENA = 3
MAX_PERSONAGENS = 6


def chave(nome: str) -> str:
    t = unicodedata.normalize('NFKD', nome or '').encode('ascii', 'ignore').decode().lower()
    return re.sub(r'[^a-z0-9]+', '-', t).strip('-')


def elenco(rot: dict) -> list:
    """Personagens da escaleta com nome e aparência válidos, sem repetir, até MAX_PERSONAGENS."""
    vistos, saida = set(), []
    for p in ((rot.get('escaleta') or {}).get('personagens') or []):
        if not isinstance(p, dict):
            continue
        nome, aparencia = (p.get('nome') or '').strip(), (p.get('aparencia') or '').strip()
        k = chave(nome)
        if k and aparencia and k not in vistos:
            vistos.add(k)
            saida.append({'nome': nome, 'chave': k, 'aparencia': aparencia[:300]})
    return saida[:MAX_PERSONAGENS]


def prompt_retrato(p: dict, tradicao: str = None, tom: str = 'terror') -> str:
    from .montagem import PESSOAS_PADRAO, base_do_tom, cenario
    cena = (f'character reference portrait of {p["nome"]}: {p["aparencia"]}. Head and shoulders, facing the viewer, '
            'plain dark background, even light on the face, nothing else in the frame')
    return (base_do_tom(tom).replace('[CENARIO]', cenario(tradicao)).replace('[CENA]', cena)
            .replace('[PESSOAS]', PESSOAS_PADRAO))


def gerar_retratos(con, ep: str, rot: dict, tradicao: str, pasta: Path, post=None) -> dict:
    """{chave: arquivo} dos retratos. Retrato já pago e guardado não é pedido de novo."""
    from . import midia
    from .direcao_arte import tom_dominante
    from .livro_caixa import operacao
    pasta = Path(pasta)
    pasta.mkdir(parents=True, exist_ok=True)
    post = post or midia._post
    tom = tom_dominante(rot.get('blocos') or [])
    saida = {}
    for p in elenco(rot):
        arq = pasta / f"{p['chave']}.png"
        if arq.exists():
            saida[p['chave']] = arq
            continue
        with operacao(con, f"{ep}:retrato:{p['chave']}", midia.IMG_MODELO, midia._brl(midia.IMG_USD_AVULSA) + 1) as op:
            if op.resultado_existente and arq.exists():
                saida[p['chave']] = arq
                continue
            resp = post(f'models/{midia.IMG_MODELO}:generateContent',
                        {'contents': [{'parts': [{'text': prompt_retrato(p, tradicao, tom)}]}],
                         'generationConfig': {'responseModalities': ['IMAGE'], 'imageConfig': {'aspectRatio': '1:1'}}})
            dados = midia._procura(resp, 'inlineData')
            op.concluir(midia._brl(midia.IMG_USD_AVULSA), resultado=p['chave'])
            if dados:
                arq.write_bytes(base64.b64decode(dados['data']))
                saida[p['chave']] = arq
    return saida


def referencias(bloco: dict, retratos: dict | None) -> tuple:
    """(partes de imagem, instrução de texto) para os personagens da cena que têm retrato."""
    if not retratos:
        return [], ''
    nomes = [n for n in ((bloco.get('tela') or {}).get('personagens') or []) if isinstance(n, str)]
    usados = [(n, retratos[chave(n)]) for n in nomes if chave(n) in retratos][:MAX_POR_CENA]
    if not usados:
        return [], ''
    partes = [{'inlineData': {'mimeType': 'image/png', 'data': base64.b64encode(Path(a).read_bytes()).decode()}}
              for _, a in usados]
    quem = '; '.join(f'reference image {i} is {n}' for i, (n, _) in enumerate(usados, 1))
    return partes, (f' Character references: {quem}. Keep exactly the same face, age, skin tone, hair and clothing as '
                    'in the reference images; the references only fix who they are, not the pose, framing or light.')
