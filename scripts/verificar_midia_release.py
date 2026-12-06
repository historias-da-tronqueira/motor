"""Confere os bytes do release contra o manifesto aprovado, sem publicar."""
import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

from publicar_redes import RAIZ, _baixar, conferir_contas, meta


def conferir(ep, pasta, so_corte):
    manifesto = json.loads((RAIZ / 'docs' / 'lote' / f'MANIFESTO_{ep}.json').read_text())
    arquivos = manifesto['arquivos']
    nomes = ['cortes__corte_1.mp4'] if so_corte else [
        nome for nome in arquivos if nome.endswith(('.mp4', '.srt', '.jpg'))
    ]
    if not nomes:
        raise ValueError(f'{ep}: manifesto sem mídia')
    _baixar(ep, nomes, pasta)
    for nome in nomes:
        esperado = arquivos[nome]
        arquivo = pasta / nome
        with arquivo.open('rb') as fluxo:
            digest = hashlib.file_digest(fluxo, 'sha256').hexdigest()
        if digest != esperado['sha256'] or arquivo.stat().st_size != esperado['tamanho']:
            raise ValueError(f'{ep}/{nome}: integridade divergente')
        if nome.endswith('.mp4'):
            dados = json.loads(subprocess.check_output([
                'ffprobe', '-v', 'error', '-show_streams', '-show_format', '-of', 'json', str(arquivo)
            ]))
            video = next(s for s in dados['streams'] if s['codec_type'] == 'video')
            audio = next(s for s in dados['streams'] if s['codec_type'] == 'audio')
            if (video['width'], video['height'], video['codec_name'], audio['codec_name']) != (
                esperado['largura'], esperado['altura'], esperado['video'], esperado['audio']
            ) or abs(float(dados['format']['duration']) - esperado['duracao_s']) > 0.5:
                raise ValueError(f'{ep}/{nome}: parâmetros diferentes do manifesto')
        print(f'{ep}/{nome}: integridade conferida')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--meta', action='store_true')
    args = parser.parse_args()
    calendario = json.loads((RAIZ / 'docs/calendario_lancamento.json').read_text())
    episodios = [entrada['episodio'] for entrada in calendario]
    if args.meta:
        try:
            conferir_contas()
        except Exception as erro:
            raise SystemExit(f'Identidade Meta não confirmada ({type(erro).__name__})') from None
        episodios = episodios[:1]
    if not episodios:
        raise SystemExit('Calendário sem episódio para conferir')
    falhas = []
    for ep in episodios:
        try:
            with tempfile.TemporaryDirectory() as tmp:
                pasta = Path(tmp)
                conferir(ep, pasta, args.meta)
                if args.meta:
                    fb_id = meta.preparar_reel_facebook(pasta / 'cortes__corte_1.mp4', 'Homologação técnica')
                    print(f'Facebook: bytes transferidos para {fb_id}, sem finalização')
                    ident = meta.preparar_reel_instagram(pasta / 'cortes__corte_1.mp4', 'Homologação técnica')
                    print(f'Instagram: container {ident} FINISHED, sem publicação')
        except Exception as erro:
            # Respostas HTTP e URLs de requisições podem conter credenciais.
            falhas.append(f'{ep}: {type(erro).__name__}')
    if falhas:
        raise SystemExit(', '.join(falhas))


if __name__ == '__main__':
    main()
