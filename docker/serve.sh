#!/bin/sh
set -eu
ollama serve &
server=$!
trap 'kill "$server" 2>/dev/null || true' TERM INT
until ollama list >/dev/null 2>&1; do kill -0 "$server"; sleep 1; done
ollama show "$MODEL" >/dev/null 2>&1 || ollama pull "$MODEL"
wait "$server"
