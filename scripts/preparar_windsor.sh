#!/usr/bin/env bash
# Garante video_1080p_windsor.mp4 (até ~92 MB) no release midia-<EP>: o Windsor sobe o vídeo por URL e aceita no
# máximo 100 MB. Recomprime só quando o original passa de 95 MB. Uso: preparar_windsor.sh EP-0015 [REPO]
set -euo pipefail
ep="$1"; R="${2:-${TRONQUEIRA_REPO_DADOS:-$GITHUB_REPOSITORY}}"
case "$ep" in EP-[0-9][0-9][0-9][0-9]) ;; *) echo "episódio inválido: $ep"; exit 1;; esac
if gh release view "midia-$ep" -R "$R" --json assets --jq '.assets[].name' | grep -qx video_1080p_windsor.mp4; then
  echo "video_1080p_windsor.mp4 já existe em midia-$ep"; exit 0
fi
d=$(mktemp -d); gh release download "midia-$ep" -R "$R" -p video_1080p.mp4 -D "$d" --clobber
f="$d/video_1080p.mp4"; tam=$(stat -c %s "$f")
if [ "$tam" -gt 95000000 ]; then
  dur=$(ffprobe -v error -show_entries format=duration -of csv=p=0 "$f")
  vb=$(python3 -c "print(int(92e6*8/float('$dur')/1000) - 210)")
  ffmpeg -v error -y -i "$f" -c:v libx264 -preset veryfast -b:v ${vb}k -maxrate $((vb*13/10))k \
    -bufsize $((vb*26/10))k -pix_fmt yuv420p -c:a copy -movflags +faststart "$d/video_1080p_windsor.mp4"
else
  cp "$f" "$d/video_1080p_windsor.mp4"
fi
ls -l "$d/video_1080p_windsor.mp4"
gh release upload "midia-$ep" -R "$R" "$d/video_1080p_windsor.mp4" --clobber
