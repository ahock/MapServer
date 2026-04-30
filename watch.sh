#!/bin/bash
if ! command -v entr &>/dev/null; then
  echo "entr nicht gefunden – installiere via Homebrew …"
  brew install entr
fi

echo "Watching server.py + index.html – Ctrl+C zum Beenden"
ls server.py index.html | entr -r python server.py
