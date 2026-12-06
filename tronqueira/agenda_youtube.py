"""Verifica a situação do próximo episódio na conta que já comprovou o ID do canal."""
import re
import unicodedata
from datetime import datetime, timezone


def normalizar(titulo):
    return ' '.join(unicodedata.normalize('NFC', titulo).casefold().split()) if isinstance(titulo, str) else ''


def horario(valor):
    if not isinstance(valor, str):
        return None
    try:
        momento = datetime.fromisoformat(valor.replace('Z', '+00:00'))
    except ValueError:
        return None
    return momento.astimezone(timezone.utc) if momento.tzinfo else None


class ListaDeEnviosIndisponivel(Exception):
    pass


def achado(estado, evidencia, **campos):
    return {'estado': estado, 'evidencia': evidencia, **campos}


def situacao(video, pauta, metodo):
    status = video.get('status') if isinstance(video.get('status'), dict) else {}
    privacidade = status.get('privacyStatus')
    evidencia = {'video_id': video['id'], 'metodo': metodo}
    if status.get('uploadStatus') in ('failed', 'rejected', 'deleted'):
        return achado('envio_indisponivel', 'O provedor informou falha, rejeição ou exclusão do envio.', **evidencia)
    if privacidade == 'public':
        return achado('publico', 'O YouTube devolveu visibilidade pública para esse vídeo.', **evidencia)
    if privacidade == 'unlisted':
        return achado('nao_listado', 'Vídeo não listado no YouTube.', **evidencia)
    if privacidade != 'private':
        return achado('inconclusivo', 'O YouTube não expôs a visibilidade do vídeo.', **evidencia)
    if not status.get('publishAt'):
        return achado('privado', 'Vídeo privado. A resposta não expôs hora de publicação.', **evidencia)
    marcado = horario(status['publishAt'])
    previsto = horario(pauta['previsto_utc'])
    if not marcado or not previsto:
        return achado('inconclusivo', 'O horário não pôde ser comparado com o calendário.', **evidencia)
    if marcado == previsto:
        return achado('agendado', 'O YouTube confirmou o horário do calendário.', publish_at=marcado.isoformat(), **evidencia)
    return achado('data_divergente', 'O horário do YouTube difere do calendário vigente.', publish_at=marcado.isoformat(),
                  **evidencia)


def conferir(pauta, canal, consultar):
    """Usa ID conhecido ou correspondência única na lista de envios do próprio canal."""
    campos = 'items(id,snippet(channelId,title),status(privacyStatus,publishAt,uploadStatus))'
    def detalhes(ids):
        resposta = consultar('videos', {'part': 'snippet,status', 'id': ','.join(ids), 'fields': campos})
        videos = resposta.get('items') if isinstance(resposta, dict) else None
        if not isinstance(videos, list) or not all(isinstance(v, dict) for v in videos):
            return None
        if {v.get('id') for v in videos} != set(ids):
            return None
        return videos

    ancorado = pauta.get('video_id')
    if ancorado:
        if not isinstance(ancorado, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{11}', ancorado):
            return achado('inconclusivo', 'A referência do episódio contém um ID de vídeo inválido.')
        itens = detalhes([ancorado])
        if itens and len(itens) == 1 and itens[0].get('snippet', {}).get('channelId') == canal:
            return situacao(itens[0], pauta, 'ID de vídeo registrado')
        return achado('inconclusivo', 'O ID registrado não foi confirmado como vídeo do canal.')
    titulos = {normalizar(t) for t in pauta.get('titulos', []) if normalizar(t)}
    if not titulos:
        return achado('inconclusivo', 'O episódio ainda não tem um título ou ID verificável.')
    canais = consultar('channels', {'part': 'contentDetails', 'id': canal}).get('items') or []
    if len(canais) != 1 or canais[0].get('id') != canal:
        return achado('inconclusivo', 'O YouTube não identificou a lista de envios do canal.')
    uploads = canais[0].get('contentDetails', {}).get('relatedPlaylists', {}).get('uploads')
    candidatos = {}

    def percorrer(recurso, parametros):
        cursores = set()
        while True:
            pagina = consultar(recurso, parametros)
            itens = pagina.get('items')
            total = pagina.get('pageInfo', {}).get('totalResults')
            if itens is None and total == 0:
                itens = []
            if not isinstance(itens, list) or not all(isinstance(i, dict) for i in itens):
                return achado('inconclusivo', 'A resposta não confirmou a lista de envios visíveis.')
            chave = 'id' if recurso == 'search' else 'contentDetails'
            ids = [(i.get(chave) or {}).get('videoId') for i in itens]
            if not all(isinstance(v, str) and re.fullmatch(r'[a-zA-Z0-9_-]{11}', v) for v in ids):
                return achado('inconclusivo', 'Um envio listado não pôde ser identificado.')
            if ids:
                videos = detalhes(ids)
                if videos is None:
                    return achado('inconclusivo', 'Há envios cujos detalhes a credencial não conseguiu ler.')
                for v in videos:
                    snippet = v.get('snippet') or {}
                    if snippet.get('channelId') == canal and normalizar(snippet.get('title')) in titulos:
                        candidatos[v['id']] = v
            proxima = pagina.get('nextPageToken')
            if not proxima:
                return None
            if not isinstance(proxima, str) or proxima in cursores:
                return achado('inconclusivo', 'A paginação repetiu um cursor. A busca será retomada no próximo ciclo.')
            cursores.add(proxima)
            parametros = {**parametros, 'pageToken': proxima}

    usar_busca = not uploads
    if uploads:
        try:
            falha = percorrer('playlistItems', {'part': 'contentDetails', 'playlistId': uploads, 'maxResults': 50,
                'fields': 'items(contentDetails/videoId),nextPageToken,pageInfo/totalResults'})
        except ListaDeEnviosIndisponivel:
            usar_busca = True
        else:
            if falha:
                return falha
    if usar_busca:
        # A playlist pode não existir em um canal novo. A segunda consulta continua autenticada.
        for titulo in sorted(titulos):
            falha = percorrer('search', {'part': 'snippet', 'type': 'video', 'forMine': 'true', 'q': titulo,
                'maxResults': 50, 'fields': 'items(id/videoId),nextPageToken,pageInfo/totalResults'})
            if falha:
                return falha
    if len(candidatos) > 1:
        return achado('homonimos', 'O canal tem vários vídeos com esses títulos. A referência precisa de um ID.')
    if not candidatos:
        return achado('nao_localizado', 'A consulta autenticada não localizou um envio correspondente ao episódio.',
                      consulta='busca do titular' if usar_busca else 'playlist de envios')
    metodo = 'Título confirmado na busca do titular' if usar_busca else 'Título único no acervo visível do canal'
    return situacao(next(iter(candidatos.values())), pauta, metodo)
