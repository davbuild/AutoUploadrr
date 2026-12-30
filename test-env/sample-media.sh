#!/usr/bin/env bash
# Makes two tiny test videos in the shared media folder (one movie, one episode) with the ffmpeg inside the app container.
#   bash test-env/sample-media.sh
set -euo pipefail
cd "$(dirname "$0")/.."
compose=(docker compose -f docker-compose.test.yml)

make() {  # name, seconds
  "${compose[@]}" exec -T autouploadrr sh -c \
    "mkdir -p /media/downloads && ffmpeg -loglevel error -y -f lavfi -i testsrc=duration=$2:size=640x360:rate=24 -f lavfi -i sine=frequency=440:duration=$2 -shortest -c:v libx264 -pix_fmt yuv420p -c:a aac '/media/downloads/$1'"
  echo "created /media/downloads/$1"
}

make "Blade.Runner.1982.1080p.BluRay.x264-TEST.mkv" 8
make "Breaking.Bad.S01E01.1080p.WEB-DL.H.264-TEST.mkv" 8
echo "In the panel: New job -> path /media/downloads/<name>.mkv"
