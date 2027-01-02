"""Livro-caixa das chamadas pagas: controle de repetição e limites de gasto.

Regras do plano:
- cada operação tem um identificador único (episódio, cena, etapa e versão);
- a tentativa é gravada ANTES da chamada externa;
- resultado desconhecido (rede caiu depois de enviar) bloqueia nova tentativa até a reconciliação;
- teto padrão de R$ 12 por episódio, com exceções nominais, e R$ 160 por mês;
- sem teto diário; projetos em TETOS_PROJETO têm limite próprio, fora do teto mensal do canal.

O teto mensal de R$ 160 foi aprovado em 28/11/2026, às 21h30 (docs/DECISOES.md).
As constantes abaixo são a fonte dos limites aplicados. A estimativa que ultrapassa
um teto bloqueia a operação.

Uso típico, dentro de uma etapa:

    with operacao(con, 'EP-0001:S03:tts:v1', 'google_tts', estimativa_centavos=2) as op:
        if op.resultado_existente:
            return op.resultado_existente        # já foi feito e pago: reaproveita
        audio = chamar_tts(...)                   # chamada externa
        op.concluir(custo_centavos=1, resultado='r2://...')

Se a chamada levantar ErroNaoCobrado, a operação fica 'failed_not_billed' e pode ser repetida.
Qualquer outra exceção deixa a operação 'unknown': não se repete até alguém reconciliar
com o painel do fornecedor (função reconciliar).
"""
import datetime
import json
from contextlib import contextmanager
from . import filmes
from .db import agora

TETO_DIA_CENTAVOS = None    # sem teto diário desde 14/11/2026: o vídeo custa mais que os R$ 5 de antes
TETO_VIDEO_CENTAVOS = 1200  # R$ 12 por vídeo (decisão de 15/11/2026; era R$ 10); o vídeo é o prefixo do op_id ("EP-0007:...")
# Exceções aprovadas uma a uma pelo titular (docs/DECISOES.md). O teto do mês continua valendo para todos.
TETO_VIDEO_EXCECOES = {'EP-0004': 1550,   # 15/11/2026: R$13,50 (defeitos de roteiro) e depois R$15,50 (refazer a parte ibérica)
                       'EP-0008': 1250,   # 24/11/2026 (titular): R$12,20 p/ terminar o enquadramento dos cortes; 28/11 (titular): +R$0,30 p/ os cortes extras
                       'EP-0009': 1350}   # 24/11/2026 (titular): terminar a Maria Mulambo, parada no teto nas imagens
TETO_MES_CENTAVOS = 28000   # R$ 280 por mês (titular, 13/12/2026, para 2 longos produzidos por dia até 31/12; era R$ 160 desde 28/11, e R$ 100 desde 13/11). Reavaliar em 01/01/2027.
# Projetos com limite à parte, fora do teto mensal do canal: o prefixo do op_id antes do primeiro "-".
# LIVRO: livros do canal (antologia e teste de colorir), R$ 30 no total (titular, 28/11/2026: "Aceito o limite").
TETOS_PROJETO = {'LIVRO': 3000}


def projeto_do_op(op_id: str):
    prefixo = op_id.split(':')[0].split('-')[0]
    return prefixo if prefixo in TETOS_PROJETO else None


class TetoAtingido(RuntimeError):
    pass


class OperacaoIncerta(RuntimeError):
    """Já existe tentativa com resultado desconhecido para este op_id."""


class ErroNaoCobrado(RuntimeError):
    """O fornecedor recusou antes de processar (ex.: HTTP 4xx). Pode repetir."""


class SaldoFornecedorEsgotado(ErroNaoCobrado):
    """O fornecedor recusou por falta de crédito pré-pago. Não foi cobrado, mas repetir não adianta: parar e avisar."""


def credito_esgotado(status: int, corpo: str) -> bool:
    """Recusa do Gemini por crédito pré-pago esgotado. Já chegou como HTTP 402 e como 429, então vale a mensagem."""
    return status in (402, 429) and 'prepayment credits are depleted' in (corpo or '').lower()


_SOMA = """SELECT COALESCE(SUM(CASE WHEN status = 'ok' THEN cost_cents
                                  WHEN status IN ('pending','unknown') THEN estimate_cents
                                  ELSE 0 END), 0) AS total FROM operations"""


def gasto_centavos(con, desde: str) -> int:
    """Gasto do CANAL desde a data: soma o conhecido e reserva o estimado das operações pendentes ou incertas.
    Os projetos com limite à parte (TETOS_PROJETO) não entram."""
    fora = ' '.join(f"AND op_id NOT LIKE '{p}-%'" for p in TETOS_PROJETO)
    return int(con.execute(f'{_SOMA} WHERE created_at >= ? {fora}', (desde,)).fetchone()['total'])


def gasto_do_projeto(con, projeto: str) -> int:
    return int(con.execute(f'{_SOMA} WHERE op_id LIKE ?', (projeto + '-%',)).fetchone()['total'])


def _inicio_do_dia_e_mes(agora_iso: str):
    t = datetime.datetime.fromisoformat(agora_iso)
    dia = t.replace(hour=0, minute=0, second=0, microsecond=0)
    mes = dia.replace(day=1)
    return dia.isoformat(timespec='seconds'), mes.isoformat(timespec='seconds')


def gasto_do_video(con, episodio: str) -> int:
    row = con.execute(
        """SELECT COALESCE(SUM(CASE WHEN status = 'ok' THEN cost_cents
                                    WHEN status IN ('pending','unknown') THEN estimate_cents
                                    ELSE 0 END), 0) AS total
           FROM operations WHERE op_id LIKE ?""", (episodio + ':%',)).fetchone()
    return int(row['total'])


def checar_teto(con, estimativa: int, teto_dia=None, teto_mes=None, episodio=None, teto_video=None):
    # lê os tetos na hora da chamada, para que um ajuste no módulo (ex.: o teto do piloto) valha de fato
    teto_dia = TETO_DIA_CENTAVOS if teto_dia is None else teto_dia
    teto_mes = TETO_MES_CENTAVOS if teto_mes is None else teto_mes
    if teto_video is None:
        teto_video = TETO_VIDEO_EXCECOES.get(episodio) or (episodio and filmes.teto(con, episodio)) or TETO_VIDEO_CENTAVOS
    projeto = projeto_do_op(episodio or '')
    if projeto:
        if gasto_do_projeto(con, projeto) + estimativa > TETOS_PROJETO[projeto]:
            raise TetoAtingido(f'limite de R$ {TETOS_PROJETO[projeto] / 100:.2f} do projeto {projeto} seria ultrapassado')
        return
    dia, mes = _inicio_do_dia_e_mes(agora())
    if teto_dia is not None and gasto_centavos(con, dia) + estimativa > teto_dia:
        raise TetoAtingido(f'teto diário de R$ {teto_dia / 100:.2f} seria ultrapassado')
    if episodio and teto_video is not None and gasto_do_video(con, episodio) + estimativa > teto_video:
        raise TetoAtingido(f'teto de R$ {teto_video / 100:.2f} por vídeo seria ultrapassado em {episodio}')
    if gasto_centavos(con, mes) + estimativa > teto_mes:
        raise TetoAtingido(f'teto mensal de R$ {teto_mes / 100:.2f} seria ultrapassado')


class _Op:
    def __init__(self, con, op_id, provider, resultado_existente=None, retomada=None):
        self.con, self.op_id, self.provider = con, op_id, provider
        self.resultado_existente = resultado_existente
        self.retomada = retomada      # referência de um lote já enviado numa execução anterior (ver `retomavel`)
        self.concluida = False

    def anotar(self, referencia: str):
        """Grava a referência de um lote assim que ele é criado, antes de esperar o resultado. Se a espera estourar,
        a operação fica incerta COM a referência, e a próxima execução retoma o mesmo lote em vez de pagar outro."""
        self.con.execute('UPDATE operations SET result_ref=?, updated_at=? WHERE op_id=?', (referencia, agora(), self.op_id))
        self.con.commit()

    def concluir(self, custo_centavos: int, resultado: str = None, unidades: dict = None):
        t = agora()
        self.con.execute("UPDATE operations SET status='ok', cost_cents=?, result_ref=?, updated_at=? WHERE op_id=?",
                         (custo_centavos, resultado, t, self.op_id))
        self.con.execute('INSERT INTO cost_events (op_id, provider, units, cost_cents, at) VALUES (?,?,?,?,?)',
                         (self.op_id, self.provider, json.dumps(unidades or {}), custo_centavos, t))
        self.con.commit()
        self.concluida = True


@contextmanager
def operacao(con, op_id: str, provider: str, estimativa_centavos: int, retomavel: bool = False, **tetos):
    """`retomavel`: a operação é um lote assíncrono. Se uma execução anterior ficou incerta mas deixou anotada a
    referência do lote (`_Op.anotar`), a operação é reaberta com `op.retomada` = essa referência, para buscar o
    resultado do mesmo lote. Sem referência anotada, continua incerta como qualquer outra."""
    row = con.execute('SELECT * FROM operations WHERE op_id = ?', (op_id,)).fetchone()
    retomada = None
    if row is not None:
        if row['status'] == 'ok':
            yield _Op(con, op_id, provider, resultado_existente=row['result_ref'] or True)
            return
        if row['status'] in ('unknown', 'pending'):
            if not (retomavel and row['result_ref']):
                raise OperacaoIncerta(f'{op_id} tem tentativa com resultado desconhecido; reconciliar antes de repetir')
            retomada = row['result_ref']   # o lote já foi pago na criação do pedido: não passa pelo teto de novo
            con.execute("UPDATE operations SET status='pending', updated_at=? WHERE op_id=?", (agora(), op_id))
        else:
            # failed_not_billed: pode tentar de novo
            checar_teto(con, estimativa_centavos, episodio=op_id.split(':')[0], **tetos)
            con.execute("UPDATE operations SET status='pending', attempts=attempts+1, estimate_cents=?, updated_at=? WHERE op_id=?",
                        (estimativa_centavos, agora(), op_id))
    else:
        checar_teto(con, estimativa_centavos, episodio=op_id.split(':')[0], **tetos)
        t = agora()
        con.execute("INSERT INTO operations (op_id, provider, status, estimate_cents, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                    (op_id, provider, 'pending', estimativa_centavos, t, t))
    con.commit()  # a tentativa fica gravada ANTES da chamada externa
    op = _Op(con, op_id, provider, retomada=retomada)
    try:
        yield op
    except ErroNaoCobrado:
        con.execute("UPDATE operations SET status='failed_not_billed', updated_at=? WHERE op_id=?", (agora(), op_id))
        con.commit()
        raise
    except BaseException:
        con.execute("UPDATE operations SET status='unknown', updated_at=? WHERE op_id=?", (agora(), op_id))
        con.commit()
        raise
    else:
        if not op.concluida:  # saiu do bloco sem registrar custo: tratar como incerto
            con.execute("UPDATE operations SET status='unknown', updated_at=? WHERE op_id=?", (agora(), op_id))
            con.commit()


def reconciliar(con, op_id: str, cobrado: bool, custo_centavos: int = 0, resultado: str = None):
    """Fecha uma operação incerta depois de conferir o painel do fornecedor."""
    t = agora()
    if cobrado:
        con.execute("UPDATE operations SET status='ok', cost_cents=?, result_ref=?, updated_at=? WHERE op_id=?",
                    (custo_centavos, resultado, t, op_id))
        con.execute('INSERT INTO cost_events (op_id, provider, units, cost_cents, at) SELECT op_id, provider, ?, ?, ? FROM operations WHERE op_id=?',
                    (json.dumps({'reconciliado': True}), custo_centavos, t, op_id))
    else:
        con.execute("UPDATE operations SET status='failed_not_billed', updated_at=? WHERE op_id=?", (t, op_id))
    con.commit()
