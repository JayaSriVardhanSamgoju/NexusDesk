#!/bin/sh
set -eu

# Creates an optional least-privilege read-only PostgreSQL role for the MCP server.
# Skips gracefully when MCP_DB_PASSWORD is not provided in the environment.
if [ -z "${MCP_DB_PASSWORD:-}" ]; then
  echo "INFO: MCP_DB_PASSWORD not set; skipping mcp_readonly role provisioning."
  exit 0
fi

MCP_ROLE="${MCP_DB_USER:-mcp_readonly}"
TARGET_DB="${POSTGRES_DB:-nexusdesk}"

psql -v ON_ERROR_STOP=1 \
     -v mcp_role="$MCP_ROLE" \
     -v mcp_password="$MCP_DB_PASSWORD" \
     -v target_db="$TARGET_DB" \
     --username "$POSTGRES_USER" \
     --dbname "$TARGET_DB" <<'EOSQL'
SELECT format(
    'CREATE ROLE %I WITH LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION',
    :'mcp_role',
    :'mcp_password'
)
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = :'mcp_role')
\gexec

SELECT format('GRANT CONNECT ON DATABASE %I TO %I', :'target_db', :'mcp_role')
\gexec

SELECT format('GRANT USAGE ON SCHEMA public TO %I', :'mcp_role')
\gexec

SELECT format('REVOKE CREATE ON SCHEMA public FROM %I', :'mcp_role')
\gexec

SELECT format('GRANT SELECT ON TABLE employees, leave_balances, leave_requests, support_tickets TO %I', :'mcp_role')
\gexec

SELECT format('GRANT INSERT ON TABLE support_tickets TO %I', :'mcp_role')
\gexec
EOSQL

echo "INFO: Provisioned least-privilege read-only role '${MCP_ROLE}' on '${TARGET_DB}'."
