#!/usr/bin/env bash
# Run Neo4j without Docker, as your own user (fallback when Docker access is unavailable).
# Usage: bin/neo4j-local.sh start|stop|status|console|init
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export JAVA_HOME="$ROOT/.runtime/jdk21"
export NEO4J_HOME="$ROOT/.runtime/neo4j"
export PATH="$JAVA_HOME/bin:$PATH"

case "${1:-status}" in
  init)   # set the password from backend/.env (only before the first start)
          PW="$(grep '^NEO4J_PASSWORD=' "$ROOT/backend/.env" | cut -d= -f2-)"
          "$NEO4J_HOME/bin/neo4j-admin" dbms set-initial-password "$PW" ;;
  start|stop|status|console|restart)
          "$NEO4J_HOME/bin/neo4j" "$1" ;;
  *) echo "usage: $0 start|stop|status|console|restart|init"; exit 1 ;;
esac
