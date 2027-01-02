"""Longo diário sem ninguém apertar botão (11/12/2026: "tudo deve sempre publicar sozinho").

Roda no motor duas vezes por dia e faz no máximo uma coisa de cada tipo por execução:
1. Publicar: o episódio VALIDADO mais antigo que ainda não está no calendário vai para a próxima data livre às 19h
   (hoje, se ainda der tempo e hoje não tiver estreia). Dispara publicar_longo.yml, que sobe no YouTube, agenda o
   mesmo longo na Página do Facebook e grava o calendário.
2. Produzir: se o estoque à frente (estreias depois de hoje + validados ainda sem data) for menor que ESTOQUE, ou se
   estiver no RITMO_DUPLO (dois longos por dia, de 14 a 31/12/2026), até MAX_PRODUCOES_DIA por dia, dispara
   produzir.yml com a próxima pauta da fila (data/fila_longos.json) que nunca virou episódio. Pauta que já gerou um
   episódio, mesmo reprovado, não volta sozinha: a reprovação dupla do EP-0014 (07 e 09/12) mostra que repetir às cegas
   só gasta. Esgotada a fila, usa as pautas com parecer que nunca foram usadas, alternando a linha editorial.
3. Cortes extras (21/12/2026): numa execução que não dispara produção, manda um episódio VALIDADO que nunca passou
   pelos cortes extras para cortes_extras_lote.yml (decisão de 05/12: cerca de 3 cortes a mais por longo). Desde a
   mudança para o motor (13/12) nenhum episódio tinha recebido os extras, e o EP-0031 saiu com 1 corte só. O teto
   por vídeo e o do mês continuam valendo dentro do produzir.py.
4. Retomar (21/12/2026): episódio com roteiro pago que parou nas imagens ou no render volta antes de qualquer pauta
   nova. O EP-0032 parou porque o projeto do Gemini bateu o teto de gasto do fornecedor: sem a retomada, cada dia
   abriria outro episódio, pagaria o roteiro e pararia no mesmo lugar. Retomar não repete o que já foi pago.
Não produz se já houver tarefa do grupo "estado" rodando ou na fila (uma execução pendente nova cancelaria a anterior).
Teto, saldo e portões continuam no produzir.py: aqui só se decide o quê e quando.

    longo_diario.py --banco estado/tronqueira.db --calendario docs/calendario_lancamento.json
                    --fila data/fila_longos.json [--agora ISO] [--ocupada] --saida decisao.json
    longo_diario.py --executar decisao.json      (dispara; precisa de GH_TOKEN com actions: write no motor)
    longo_diario.py --ocupado-em DONO/REPO        (código de saída 0 se há tarefa do estado rodando ou na fila)
"""
import argparse
import json
import os
import sqlite3
import subprocess
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))     # rodado como script, só scripts/ está no caminho
from tronqueira import filmes   # noqa: E402

BRT = timezone(timedelta(hours=-3))
HORA_ESTREIA = time(19, 0)
LIMITE_PUBLICAR_HOJE = time(17, 30)      # o envio leva uns 10 min e o YouTube exige horário futuro
ESTOQUE = 2                              # longos prontos ou agendados à frente de hoje
MAX_PRODUCOES_DIA = 2                    # a agenda roda 4 vezes por dia (atraso do cron do GitHub); nunca mais de 2 por dia
# 13/12/2026 (titular, com recarga de US$ 15 na Anthropic): dois longos produzidos por dia até o fim de dezembro, mesmo
# com o estoque em dia. Publicar continua um por dia; o excedente vira cortes para os Reels e estoque para janeiro.
RITMO_DUPLO = (date(2026, 12, 14), date(2026, 12, 31))
# 02/01/2027: 11 min (era 7). 26 dos 29 episódios ficavam abaixo de 8 min, onde o YouTube não aceita anúncio no meio; os
# vizinhos publicam perto de 20 min e 46% do tempo do canal é na TV. O portão aceita de 80% a 125%: de 8min48 a 13min45.
MINUTOS = 11
GRUPO_ESTADO = ('Produzir episódio', 'Cortes extras em lote', 'Métricas do canal', 'Importar métricas das redes',
                'Traduzir títulos (es e en)', 'Livro - capítulo', 'Livro - ilustrações', 'Backup do banco de estado',
                'Conciliar entregas nas redes', 'Publicar nas redes (Facebook e Instagram)')


def datas_ocupadas(calendario: list) -> set:
    return {str(e.get('data'))[:10] for e in calendario if e.get('data')}


def coletaneas(caminho: Path) -> list:
    """Coletâneas marcadas para as 19h (22h UTC): ocupam o dia, como um episódio. A maratona das 21h não ocupa."""
    try:
        itens = json.loads(caminho.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    return [{'episodio': m['id'], 'data': m['publicar_em'][:10]} for m in itens if 'T22:00' in m.get('publicar_em', '')]


def validados_sem_data(con, calendario: list) -> list:
    no_cal = {e['episodio'] for e in calendario}
    return [r[0] for r in con.execute("SELECT episode_id FROM episodes WHERE state='VALIDADO' ORDER BY episode_id")
            if r[0] not in no_cal]


def proxima_data(ocupadas: set, agora: datetime) -> date:
    local = agora.astimezone(BRT)
    d = local.date()
    if local.time() > LIMITE_PUBLICAR_HOJE:
        d += timedelta(days=1)
    while d.isoformat() in ocupadas:
        d += timedelta(days=1)
    return d


def quando_utc(d: date) -> str:
    return datetime.combine(d, HORA_ESTREIA, BRT).astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def estoque(con, calendario: list, agora: datetime) -> int:
    hoje = agora.astimezone(BRT).date().isoformat()
    futuras = [d for d in datas_ocupadas(calendario) if d > hoje]
    return len(futuras) + len(validados_sem_data(con, calendario))


RADAR = Path(__file__).resolve().parents[1] / 'docs' / 'pesquisas' / 'radar' / 'radar.json'


def notas_do_radar(con, caminho=RADAR) -> dict:
    """{pauta: nota do radar de demanda}. Sinal "concentrado" (um vídeo só puxa a procura) vale metade."""
    try:
        radar = json.loads(Path(caminho).read_text(encoding='utf-8'))
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from radar_demanda import consulta
    except Exception:   # noqa: BLE001  (sem radar: a escolha segue só pela linha)
        return {}
    notas = {}
    try:
        linhas = con.execute('SELECT pauta_id, protagonista, titulo, category FROM topics').fetchall()
    except sqlite3.OperationalError:
        return {}
    for pauta, prot, titulo, cat in linhas:
        m = radar.get(consulta(prot or '', titulo or '', cat or '') or '')
        if isinstance(m, dict) and isinstance(m.get('nota'), (int, float)):
            notas[pauta] = m['nota'] * (0.5 if m.get('sinal') == 'concentrado' else 1)
    return notas


def linha_da_vez(con, linhas: list, semente: str) -> str | None:
    """Thompson sobre log(views D+7) dos longos, por linha editorial (tronqueira/aprendizado). Só entre as linhas que
    já têm longo medido; sem dado nenhum, None."""
    try:
        from tronqueira import aprendizado
        medidas = [l for l in linhas if l in aprendizado.observacoes(
            [x for x in aprendizado.dataset(con) if x.get('formato') == 'longo'], 'linha', aprendizado.log_views)]
        if not medidas:
            return None
        return aprendizado.escolher(con, 'linha', medidas, aprendizado.log_views, semente,
                                    minimo_por_braco=1).get('escolha')
    except Exception:   # noqa: BLE001  (banco sem as tabelas de métricas)
        return None


def pauta_por_dados(con, livres: list, existentes: dict, semente: str) -> tuple:
    """(pauta, motivo). 13/12/2026 (titular: "fila guiada por dados"): a linha sai do desempenho dos longos já
    publicados (Thompson, explora e aproveita) e, dentro dela, vai a pauta com maior procura no radar. Pauta que o
    radar não mede (ficção original) entra com a mediana das medidas da linha, nem na frente nem esquecida."""
    if not livres:
        return None, 'sem pauta livre'
    notas = notas_do_radar(con)
    linha = linha_da_vez(con, sorted({existentes[p] for p in livres}), semente)
    candidatas = [p for p in livres if existentes[p] == linha] or livres

    def nota(p):
        if p in notas:
            return notas[p]
        mesma = sorted(notas[q] for q in notas if existentes.get(q) == existentes[p])
        return mesma[len(mesma) // 2] if mesma else 0.0
    escolhida = max(candidatas, key=lambda p: (nota(p), p))
    return escolhida, f'linha {linha or "sem dado"}, radar {nota(escolhida):.2f}'


def proxima_pauta(con, fila: list, semente: str = '') -> str | None:
    usadas = {r[0] for r in con.execute('SELECT DISTINCT pauta_id FROM episodes')}
    com_parecer = {r[0] for r in con.execute('SELECT pauta_id FROM pauta_verdicts')}
    existentes = {r[0]: r[1] for r in con.execute('SELECT pauta_id, linha FROM topics')}
    from tronqueira import series
    usadas |= filmes.reservadas()      # só saem como filme
    for p in fila:          # prioridade manual do titular, se houver (data/fila_longos.json)
        if p in existentes and p in com_parecer and p not in usadas:
            return p
    estados = {r[0]: r[1] for r in con.execute('SELECT pauta_id, state FROM episodes ORDER BY episode_id')}
    continua = series.proxima_parte(estados)     # série começada: a parte seguinte vem antes de pauta nova
    if continua in existentes and continua in com_parecer:
        return continua
    fora = series.reservadas(estados)
    livres = sorted(p for p in existentes if p in com_parecer and p not in usadas and p not in fora
                    and existentes[p] != 'Umbanda Sagrada')   # linha sem longo publicado e fora da escolha automática
    if livres and semente:
        return pauta_por_dados(con, livres, existentes, semente)[0]
    # fila esgotada: pautas com parecer nunca usadas, alternando a linha do último longo
    ultima = con.execute("""SELECT t.linha FROM episodes e JOIN topics t ON t.pauta_id = e.pauta_id
                            ORDER BY e.episode_id DESC LIMIT 1""").fetchone()
    livres = sorted(p for p in existentes if p in com_parecer and p not in usadas and p not in fora)
    outras = [p for p in livres if not ultima or existentes[p] != ultima[0]]
    return (outras or livres or [None])[0]


def producoes_hoje(con, agora: datetime) -> int:
    """Episódios criados hoje (dia de Brasília), aprovados ou não: o que reprovou também gastou."""
    inicio = datetime.combine(agora.astimezone(BRT).date(), time(0, 0), BRT).astimezone(timezone.utc)
    try:
        return con.execute('SELECT COUNT(*) FROM episodes WHERE created_at >= ?',
                           (inicio.strftime('%Y-%m-%d %H:%M:%S'),)).fetchone()[0]
    except sqlite3.OperationalError:          # banco sem a coluna (testes antigos)
        return 0


def sem_cortes_extras(con) -> list:
    """Episódios VALIDADOS que nunca pediram os cortes extras, do mais novo ao mais antigo."""
    try:
        feitos = {r[0].split(':')[0] for r in con.execute("SELECT op_id FROM operations WHERE op_id LIKE '%:cortes:extras%'")}
    except sqlite3.OperationalError:          # banco sem a tabela de operações (testes antigos)
        return []
    return [r[0] for r in con.execute("SELECT episode_id FROM episodes WHERE state='VALIDADO' ORDER BY episode_id DESC")
            if r[0] not in feitos]


RETOMAR_DIAS = 12          # passa da virada do mês, quando o teto mensal do fornecedor zera
# 02/01/2027: a recarga do Gemini só vem com o salário, de 7 a 10/01. Com 12 dias, o EP-0038 (roteiro já pago, aberto em
# 24/12) sairia da janela em 05/01 e seria abandonado. Falta de crédito não é defeito: espera mais.
RETOMAR_DIAS_SEM_SALDO = 45
RETOMAR_FALHAS = 3         # episódio que falhou nas imagens mais vezes que isto espera decisão
SEM_SALDO = 'SaldoFornecedorEsgotado'
TENTA_SALDO = timedelta(hours=12)      # sem crédito, uma retomada de teste a cada 12 h: para na 1ª chamada e não custa nada


def sem_saldo(con, agora: datetime) -> bool:
    """A última parada por crédito esgotado foi há pouco e nada andou depois dela. Abrir pauta nova pagaria o roteiro a um
    fornecedor para parar no outro (EP-0038, 26/12/2026)."""
    try:
        r = con.execute("SELECT id, at FROM episode_events WHERE to_state = 'FALHA' AND reason LIKE ? ORDER BY id DESC LIMIT 1",
                        (SEM_SALDO + '%',)).fetchone()
        if not r or con.execute("SELECT 1 FROM episode_events WHERE id > ? AND to_state IN ('RENDER','VALIDADO') LIMIT 1",
                                (r[0],)).fetchone():
            return False
    except sqlite3.OperationalError:          # banco sem as tabelas ou sem as colunas (testes antigos)
        return False
    quando = datetime.fromisoformat(r[1])
    return agora - (quando if quando.tzinfo else quando.replace(tzinfo=timezone.utc)) < TENTA_SALDO


def _da_para_retomar(con, ep: str, motivo: str) -> bool:
    """Falta de imagem e texto de embalagem se resolvem retomando. Roteiro reprovado só volta se as regras de hoje já o
    aprovam sem pagar nada (25/12/2026: quatro roteiros pagos pararam por detalhe de forma)."""
    if motivo.startswith(('faltaram imagens', 'embalagem (texto)', SEM_SALDO)):
        return True
    if not motivo.startswith('roteiro reprovado'):
        return False
    try:
        from tronqueira.roteiro import reaproveitar_roteiro
        antes, con.row_factory = con.row_factory, sqlite3.Row   # o roteiro lê as linhas pelo nome da coluna
        try:
            return bool(reaproveitar_roteiro(con, ep, 7, gravar=False).get('ok'))
        finally:
            con.row_factory = antes
    except Exception as e:   # noqa: BLE001
        print(f'{ep}: não deu para reavaliar o roteiro ({type(e).__name__}: {e})')
        return False


def para_retomar(con, agora: datetime) -> str | None:
    """O episódio mais antigo que parou depois do roteiro pago: em MIDIA ou RENDER (a execução caiu), ou em FALHA por
    falta de imagem."""
    agora = agora.astimezone(timezone.utc)
    desde, desde_sem_saldo = ((agora - timedelta(days=d)).strftime('%Y-%m-%d %H:%M:%S')
                              for d in (RETOMAR_DIAS, RETOMAR_DIAS_SEM_SALDO))
    try:
        linhas = con.execute("SELECT episode_id, state, created_at FROM episodes WHERE state IN ('MIDIA','RENDER','FALHA') "
                             'AND created_at >= ? ORDER BY episode_id', (desde_sem_saldo,)).fetchall()
        for ep, estado, criado in linhas:
            falhas = [r[0] or '' for r in con.execute(
                "SELECT reason FROM episode_events WHERE episode_id = ? AND to_state = 'FALHA' ORDER BY id", (ep,))]
            if criado < desde and not (estado == 'FALHA' and falhas and falhas[-1].startswith(SEM_SALDO)):
                continue
            if estado == 'FALHA' and not (falhas and _da_para_retomar(con, ep, falhas[-1])):
                continue
            # saldo do fornecedor não é defeito do episódio: não gasta as tentativas dele
            if len([f for f in falhas if not f.startswith(SEM_SALDO)]) < RETOMAR_FALHAS:
                return ep
    except sqlite3.OperationalError:          # banco sem as tabelas (testes antigos)
        pass
    return None


def ritmo_duplo(agora: datetime) -> bool:
    return RITMO_DUPLO[0] <= agora.astimezone(BRT).date() <= RITMO_DUPLO[1]


def decidir(con, calendario: list, fila: list, agora: datetime, producao_ocupada: bool) -> dict:
    acoes, falta_saldo = [], False
    pendentes = validados_sem_data(con, calendario)
    a_frente = estoque(con, calendario, agora)
    if pendentes:
        d = proxima_data(datas_ocupadas(calendario), agora)
        acoes.append({'acao': 'publicar', 'episodio': pendentes[0], 'quando': quando_utc(d), 'data': d.isoformat()})
        if d == agora.astimezone(BRT).date():
            a_frente -= 1                      # estreia hoje: deixa de ser estoque à frente
    feitas = producoes_hoje(con, agora)
    if producao_ocupada:
        acoes.append({'acao': 'esperar', 'motivo': 'já há tarefa do estado rodando ou na fila'})
    elif falta_saldo := sem_saldo(con, agora):
        acoes.append({'acao': 'sem_saldo', 'motivo': 'crédito do fornecedor esgotado: nada novo até a próxima tentativa'})
    elif retomar := para_retomar(con, agora):
        acoes.append({'acao': 'retomar', 'episodio': retomar})
    elif feitas < MAX_PRODUCOES_DIA and (filme := filmes.da_vez(con, agora)):
        acoes.append({'acao': 'produzir', 'pauta': filme, 'filme': True})
    elif feitas >= MAX_PRODUCOES_DIA:
        acoes.append({'acao': 'nada', 'motivo': f'já houve {feitas} produções hoje (máximo {MAX_PRODUCOES_DIA})'})
    elif a_frente < ESTOQUE or ritmo_duplo(agora):
        p = proxima_pauta(con, fila, semente=f"{agora.astimezone(BRT).date().isoformat()}-{feitas}")
        acoes.append({'acao': 'produzir', 'pauta': p} if p else
                     {'acao': 'sem_pauta', 'motivo': 'nenhuma pauta com parecer sobrando'})
    else:
        acoes.append({'acao': 'nada', 'motivo': f'estoque em dia ({ESTOQUE} ou mais longos à frente)'})
    if not producao_ocupada and not falta_saldo and not any(a['acao'] in ('produzir', 'retomar') for a in acoes):
        faltam = sem_cortes_extras(con)
        if faltam:
            # gira a escolha a cada execução: um episódio que falhe não trava os outros
            vez = agora.toordinal() * 4 + agora.hour // 6
            acoes.append({'acao': 'cortes_extras', 'episodio': faltam[vez % len(faltam)]})
    return {'agora': agora.isoformat(), 'acoes': acoes}


def _gh(*args) -> str:
    return subprocess.run(['gh', 'api', *args], check=True, capture_output=True, text=True).stdout


def producao_ocupada(repo: str) -> bool:
    for st in ('in_progress', 'queued', 'waiting', 'pending'):
        runs = json.loads(_gh(f'repos/{repo}/actions/runs?status={st}&per_page=50')).get('workflow_runs', [])
        if any(r.get('name') in GRUPO_ESTADO for r in runs):
            return True
    return False


def executar(repo: str, acoes: list) -> None:
    for a in acoes:
        if a['acao'] == 'publicar':
            _gh('-X', 'POST', f'repos/{repo}/actions/workflows/publicar_longo.yml/dispatches', '-f', 'ref=main',
                '-f', f"inputs[episodio]={a['episodio']}", '-f', f"inputs[quando]={a['quando']}")
        elif a['acao'] == 'produzir':
            _gh('-X', 'POST', f'repos/{repo}/actions/workflows/produzir.yml/dispatches', '-f', 'ref=main',
                '-f', f"inputs[pauta]={a['pauta']}", '-f', f'inputs[minutos]={MINUTOS}')
        elif a['acao'] == 'retomar':
            _gh('-X', 'POST', f'repos/{repo}/actions/workflows/produzir.yml/dispatches', '-f', 'ref=main',
                '-f', f"inputs[episodio]={a['episodio']}", '-f', f'inputs[minutos]={MINUTOS}')
        elif a['acao'] == 'cortes_extras':
            _gh('-X', 'POST', f'repos/{repo}/actions/workflows/cortes_extras_lote.yml/dispatches', '-f', 'ref=main',
                '-f', f"inputs[episodios]={a['episodio']}")
        print('disparado:' if a['acao'] in ('publicar', 'produzir', 'retomar', 'cortes_extras') else 'sem disparo:', json.dumps(a, ensure_ascii=False))
    if any(a['acao'] == 'sem_pauta' for a in acoes):
        raise SystemExit('a fila de pautas acabou: o longo diário parou (o alerta do motor abre a issue)')


def main():
    a = argparse.ArgumentParser()
    a.add_argument('--banco')
    a.add_argument('--calendario')
    a.add_argument('--fila')
    a.add_argument('--agora')
    a.add_argument('--saida', help='grava a decisão em JSON')
    a.add_argument('--executar', help='JSON de uma decisão: dispara as ações no repositório GITHUB_REPOSITORY')
    a.add_argument('--ocupada', action='store_true', help='já há tarefa do estado rodando ou na fila')
    a.add_argument('--ocupado-em')
    args = a.parse_args()
    if args.ocupado_em:
        raise SystemExit(0 if producao_ocupada(args.ocupado_em) else 1)
    if args.executar:                          # passo 2, com o token do próprio motor (actions: write)
        executar(os.environ.get('GITHUB_REPOSITORY', ''),
                 json.loads(Path(args.executar).read_text(encoding='utf-8'))['acoes'])
        return
    agora = datetime.fromisoformat(args.agora) if args.agora else datetime.now(timezone.utc)
    con = sqlite3.connect(args.banco)
    calendario = json.loads(Path(args.calendario).read_text(encoding='utf-8'))
    calendario += coletaneas(Path(args.calendario).parent / 'maratonas.json')
    fila = json.loads(Path(args.fila).read_text(encoding='utf-8')).get('ordem', [])
    r = decidir(con, calendario, fila, agora, args.ocupada)
    from tronqueira import pausa
    if pausa.motivo(Path(args.calendario).parent / 'pausa.json'):
        r = {**r, 'acoes': [], 'pausado': True}
    print(json.dumps(r, ensure_ascii=False, indent=1))
    if args.saida:
        Path(args.saida).write_text(json.dumps(r, ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    main()
