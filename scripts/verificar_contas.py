"""Gera o relatório de contas e as fichas de cadastro a partir dos dados oficiais do projeto."""
import argparse
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from tronqueira import publicacao
from tronqueira.agenda_youtube import horario
from tronqueira.contas import (CANAL_ID, ESTADOS, PAGINA_NOME, ROTULOS,
                              numero, verificar_meta, verificar_youtube)

URL_DOC = 'docs/VERIFICACAO_CONTAS.md (repositório dos dados)'
BRASILIA = ZoneInfo('America/Sao_Paulo')
CAMPOS = {
    'nome': PAGINA_NOME, 'identificador_preferido': '@historiasdatronqueira',
    'idioma': 'Português (Brasil)', 'categoria_facebook': 'Criador de conteúdo digital',
    'url_facebook': 'https://www.facebook.com/profile.php?id=61597084672379',
    'instagram': 'Profissional, preferência Empresa', 'tiktok': 'Pessoal',
    'app_meta': 'Tronqueira Publicador',
    'avatar': 'assets/marca/avatar_800.png', 'capa': 'assets/marca/banner_2560x1440.jpg',
    'url_canal': f'https://www.youtube.com/channel/{CANAL_ID}',
}


def com_retentativa(verificar):
    dados = verificar(os.environ)
    if any(v['estado'] == 'transitorio' for v in dados.values()):
        time.sleep(3)
        return verificar(os.environ)
    return dados


def proxima_pauta(instante):
    calendario = json.loads((RAIZ / 'docs/calendario_lancamento.json').read_text(encoding='utf-8'))
    proximos = sorted(calendario, key=lambda e: e['data'])
    for entrada in proximos:
        previsto = datetime.fromisoformat(f"{entrada['data']}T{publicacao.HORARIO_LONGO}").replace(tzinfo=BRASILIA)
        if previsto < instante:
            continue
        ep = entrada['episodio']
        if not re.fullmatch(r'EP-[0-9]+', ep):
            raise ValueError('Identificador de episódio inválido no calendário.')
        arquivo = RAIZ / 'docs' / 'lote' / f'MANIFESTO_{ep}.json'
        manifesto = json.loads(arquivo.read_text(encoding='utf-8')) if arquivo.is_file() else {}
        if manifesto.get('episodio') != ep:
            manifesto = {}
        longo = next((i for i in manifesto.get('agenda', []) if i.get('item') == 'longo'), {})
        historico = horario(longo.get('utc'))
        titulos = [manifesto.get('titulo'), *entrada.get('titulos_alternativos', [])]
        return {'episodio': ep, 'data': entrada['data'], 'previsto_utc': previsto.astimezone(timezone.utc).isoformat(),
                'manifesto_utc': historico.isoformat() if historico else None,
                'manifesto_diverge': historico != previsto if historico else None,
                'titulos': [t for t in titulos if t], 'video_id': entrada.get('youtube_video_id')}
    return None


def relatorio(instante, anterior=None):
    anterior = anterior or {}
    referencias = {k: v for k, v in anterior.get('ids_meta', {}).items()
                  if k in ('pagina', 'vinculo') and numero(v)}
    proximo = proxima_pauta(instante)
    antigo = anterior.get('proximo_no_calendario') or {}
    if proximo and antigo.get('episodio') == proximo['episodio'] and not proximo.get('video_id'):
        proximo['video_id'] = antigo.get('video_id') or (antigo.get('leitura_youtube') or {}).get('video_id')

    def ler_meta(env):
        return verificar_meta(env, referencias)

    def ler_youtube(env):
        return verificar_youtube(env, proximo)

    contas = {**com_retentativa(ler_youtube), **com_retentativa(ler_meta)}
    situacao = contas.pop('agenda_youtube', None)
    if proximo:
        proximo['leitura_youtube'] = situacao
    ids_meta = referencias.copy()
    if contas['pagina'].get('id') and contas['pagina']['id'] != referencias.get('pagina'):
        ids_meta = {}
    for chave in ('pagina', 'vinculo'):
        if contas[chave].get('id'):
            ids_meta[chave] = contas[chave]['id']
    estados, regressoes = comparar(contas, anterior.get('ultimos_estados', {}))
    sobre = (RAIZ / 'docs/CANAL_SOBRE.md').read_text(encoding='utf-8')
    descricao = sobre.split('```', 2)[1].strip().splitlines()[0]
    fichas = {**CAMPOS, 'bio_do_canal': descricao}
    return {'versao': 2, 'medido_em_utc': instante.isoformat(timespec='seconds'),
            'titular': 'o titular do canal', 'contas': contas, 'ids_meta': ids_meta,
            'ultimos_estados': estados, 'novas_regressoes': regressoes,
            'proximo_no_calendario': proximo, 'ficha_cadastro': fichas,
            'outras_contas': {
                'TikTok': 'Conta pessoal. Identidade pendente de evidência no TikTok Studio.',
                'Kwai': 'Rede opcional. Ativação pendente de decisão do titular.',
                'Amazon Associados BR': 'Inscrição, ID e aprovação pendentes de evidência no Portal de Associados.'},
            'acoes': acoes(contas)}


def comparar(contas, anteriores):
    """Só uma perda de acesso confirmado deve sinalizar regressão ao operador."""
    estados = {k: v for k, v in anteriores.items() if k in ROTULOS and v in ESTADOS}
    regressoes = []
    for chave, atual in contas.items():
        estado = atual['estado']
        if estado in ('transitorio', 'depende', 'inconclusivo'):
            continue
        if estados.get(chave) == 'ok' and estado != 'ok':
            regressoes.append(chave)
        estados[chave] = estado
    return estados, regressoes


def acoes(contas):
    pendencias = []
    if contas['canal']['estado'] in ('aguarda', 'diverge', 'visibilidade', 'configuracao'):
        pendencias.append('Conferir a conexão Google e a seleção do canal de referência.')
    elif contas['analytics']['estado'] in ('aguarda', 'visibilidade'):
        pendencias.append('Conferir o acesso de leitura do YouTube Analytics na conexão do projeto.')
    pagina = contas['pagina']['estado']
    if pagina in ('aguarda', 'configuracao', 'diverge', 'visibilidade'):
        pendencias.append('Conferir o acesso de leitura da API à Página Histórias da Tronqueira já cadastrada.')
    elif pagina == 'ok':
        if contas['vinculo']['estado'] in ('aguarda', 'visibilidade', 'diverge'):
            pendencias.append('Conferir qual Instagram profissional está vinculado à Página e seu acesso na Meta.')
        elif contas['perfil']['estado'] in ('aguarda', 'visibilidade'):
            pendencias.append('Conferir a permissão de leitura do perfil profissional no aplicativo da Meta.')
        if contas['app']['estado'] in ('configuracao', 'inconclusivo'):
            pendencias.append('Usar o assistente da Meta para verificar o aplicativo emissor.')
    return pendencias


def resumo(dados):
    linhas = ['# Contas do Histórias da Tronqueira', '', f"Leitura em {dados['medido_em_utc']}.",
              '', '| Verificação | Estado | Evidência |', '| --- | --- | --- |']
    for nome, rotulo in ROTULOS.items():
        item = dados['contas'][nome]
        linhas.append(f"| {rotulo} | {ESTADOS[item['estado']]} | {item['evidencia']} |")
    if dados['novas_regressoes']:
        linhas.extend(['', '**Perda de acesso anteriormente confirmado** · ' +
                        ', '.join(ROTULOS[k] for k in dados['novas_regressoes'])])
    linhas.extend(['', '## Participação do titular', ''])
    linhas.extend([f'- {p}' for p in dados['acoes']] or
                  ['Nenhuma ação pessoal identificada pelo diagnóstico.'])
    linhas.extend(['', '## Próxima publicação no calendário', ''])
    ep = dados['proximo_no_calendario']
    if ep:
        quando = horario(ep['previsto_utc']).astimezone(BRASILIA).strftime('%d/%m/%Y às %Hh%M')
        linhas.append(f"**{ep['episodio']}** · {quando} de Brasília, conforme o calendário vigente.")
        if ep['manifesto_diverge']:
            anterior = horario(ep['manifesto_utc']).astimezone(BRASILIA).strftime('%d/%m/%Y às %Hh%M')
            linhas.append(f"\nO manifesto histórico traz {anterior}. A ficha usa o calendário vigente.")
        elif ep['manifesto_diverge'] is False:
            linhas.append('O manifesto e o calendário indicam o mesmo horário.')
        leitura = ep['leitura_youtube']
        linhas.append(f"\n**Resposta do YouTube** · {leitura['evidencia']}")
        if leitura.get('consulta'):
            linhas.append(f"Verificado pela {leitura['consulta']}.")
        if leitura.get('metodo'):
            linhas.append(f"Identificação por {leitura['metodo'].lower()}. ID `{leitura['video_id']}`.")
        if leitura.get('publish_at'):
            agendado = horario(leitura['publish_at']).astimezone(BRASILIA).strftime('%d/%m/%Y às %Hh%M')
            linhas.append(f"O YouTube indica {agendado} de Brasília.")
        linhas.append(f"Pacote de publicação: release midia-{ep['episodio']} do repositório dos dados")
    else:
        linhas.append('O calendário versionado não contém episódios futuros.')
    linhas.extend(['', '## Outros destinos', ''])
    linhas.extend(f'- **{nome}** · {estado}' for nome, estado in dados['outras_contas'].items())
    linhas.extend(['', f'[Conectar a Meta e consultar as fichas]({URL_DOC})', ''])
    return '\n'.join(linhas)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--saida', type=Path, default=Path('relatorio-contas.json'))
    parser.add_argument('--anterior', type=Path, help='Relatório anterior para comparar os IDs e os estados.')
    args = parser.parse_args()
    anterior = None
    if args.anterior and args.anterior.is_file():
        anterior = json.loads(args.anterior.read_text(encoding='utf-8'))
    dados = relatorio(datetime.now(timezone.utc), anterior)
    args.saida.write_text(json.dumps(dados, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    texto = resumo(dados)
    print(texto)
    if os.environ.get('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a', encoding='utf-8') as arquivo:
            arquivo.write(texto)
    if dados['novas_regressoes']:
        raise SystemExit(2)


if __name__ == '__main__':
    main()
