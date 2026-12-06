"""P8: pacote de publicação de um episódio.

Por que existe: o YouTube trava como privado, sem recurso, todo vídeo enviado pela API a partir de projeto do
Google Cloud criado depois de 28/07/2020 que não passou pela auditoria de conformidade (aviso no topo da
referência de videos.insert). Até a auditoria sair, a publicação é feita no YouTube Studio a partir deste
pacote; depois, o mesmo metadados.json alimenta o envio pela API.

O pacote é um PUBLICAR.md com tudo na ordem dos campos do Studio, para copiar e colar.
"""
import json
from datetime import datetime, timedelta
from pathlib import Path

CATEGORIA = 'Pessoas e blogs'   # Studio: Categoria. Na API, categoryId 22 (sem categoria de "histórias")
HORARIO_LONGO = '19:00'         # provisório até o P9 medir quando o público está on-line
HORARIO_CORTES = ['12:00', '20:30']
# playlists criadas em 16/11/2026 (docs/CANAL_SOBRE.md), uma por linha editorial
PLAYLIST_DA_LINHA = {'Itãs e voduns': 'Itãs dos orixás', 'Entidades': 'Entidades: exus, pombagiras e malandros',
                     'Parábolas': 'Parábolas e lendas de terreiro'}


def _proximo_dia(base, dias: int) -> str:
    return (base + timedelta(days=dias)).strftime('%d/%m/%Y') if base else f'[dia do longo + {dias}]'


def pacote(pasta: Path, data_publicacao: datetime | None = None) -> Path:
    """data_publicacao None: o pacote sai com a data em aberto (episódio produzido antes de ter vaga na agenda)."""
    """Escreve pasta/PUBLICAR.md a partir de metadados.json e cortes/cortes.json."""
    pasta = Path(pasta)
    meta = json.loads((pasta / 'metadados.json').read_text(encoding='utf-8'))
    cortes_json = pasta / 'cortes' / 'cortes.json'
    cortes = [c for c in json.loads(cortes_json.read_text(encoding='utf-8'))] if cortes_json.exists() else []
    cortes = [c for c in cortes if c.get('ok')]
    dia = data_publicacao.strftime('%d/%m/%Y') if data_publicacao else '[data a definir]'
    L = [f"# Publicar: {meta['titulo']}", '',
         f'Vídeo longo em {dia} às {HORARIO_LONGO}; cortes nos dias seguintes. Tudo agendado de uma vez no Studio.', '',
         '## 1. Vídeo longo (YouTube Studio > Criar > Enviar vídeos)', '',
         '- Arquivo: `video_1080p.mp4`', '',
         '**Título** (copie):', '', '```', meta['titulo'], '```', '']
    alt = (meta.get('titulos_alternativos') or [])[:2]
    L += ['**Descrição** (copie):', '', '```', meta['descricao'].rstrip(), '```', '',
          '**Miniatura e título em teste A/B** ("Testar e comparar", só no Studio do computador e com os recursos '
          'avançados do canal ativos): escolha "Título e miniatura" e monte os pares: ' +
          '; '.join(f'`{t}` + "{n}"' for t, n in zip(meta['thumbnails'], [meta['titulo']] + alt)) +
          '. O YouTube fica com o par que segura mais tempo de exibição. Sem a opção, envie só `'
          + meta['thumbnails'][0] + '`.', '',
          '**Público**: "Não, não é conteúdo para crianças".', '',
          '**Mostrar mais**:',
          '- Conteúdo alterado ou sintético: **Sim** (narração e imagens são de IA; a política do YouTube exige).',
          f"- Tags (copie): `{', '.join(meta.get('tags') or [])}`",
          '- Idioma do vídeo: Português (Brasil)',
          f'- Categoria: {CATEGORIA}',
          '- Capítulos automáticos: deixe ligado (os capítulos já estão na descrição).'] + (
          [f"- Playlist (em Detalhes, logo abaixo da miniatura): **{PLAYLIST_DA_LINHA[meta['linha']]}**"]
          if meta.get('linha') in PLAYLIST_DA_LINHA else []) + ['',
          '**Elementos do vídeo**:',
          '- Legendas: Enviar arquivo > "Com sincronização" > `legendas.srt`.',
          '- Tela final: "Importar do vídeo" depois do primeiro episódio; no primeiro, use "1 vídeo, 1 inscrição".', '',
          f'**Visibilidade**: Programar > {dia} {HORARIO_LONGO}.', '']
    if cortes:
        L += ['## 2. Cortes verticais (Shorts)', '',
              'Envie depois que o longo estiver programado, para poder ligar o Short ao vídeo completo.', '']
        for n, c in enumerate(cortes, 1):
            hora = HORARIO_CORTES[(n - 1) % len(HORARIO_CORTES)]
            titulo = (c.get('titulo') or meta['titulo']).strip()
            L += [f"### Corte {n}: `cortes/{c['arquivo']}`", '',
                  '**Título** (copie):', '', '```', f'{titulo} #shorts', '```', '',
                  '**Descrição** (copie):', '', '```',
                  f"A história completa está no canal: {meta['titulo']}",
                  '```', '',
                  '- Vídeo relacionado: escolha o episódio longo acima.',
                  '- Conteúdo alterado ou sintético: **Sim**. Não é para crianças.',
                  f'- Programar: {_proximo_dia(data_publicacao, n)} {hora}.', '']
    L += ['## 3. Depois de programar', '',
          '- Responda aqui "publicado EP" para o painel do P9 começar a contar D+1, D+7 e D+28.', '']
    destino = pasta / 'PUBLICAR.md'
    destino.write_text('\n'.join(L), encoding='utf-8')
    return destino
