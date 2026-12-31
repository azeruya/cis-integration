#!/bin/sh

set -eu

echo "Initializing CIS database..."

if [ "$POSTGRES_DB" != "cis_db_docker" ]; then
    echo "ERROR: Unexpected database name."
    exit 1
fi

echo "Applying initial CIS schema..."

psql \
    -X \
    -v ON_ERROR_STOP=1 \
    --username "$POSTGRES_USER" \
    --dbname "$POSTGRES_DB" \
    --host /var/run/postgresql \
    -f /schema/cis_initial_schema.sql

for migration in /schema/migrations/*.sql; do
    echo "Applying migration: $(basename "$migration")"

    psql \
        -X \
        -v ON_ERROR_STOP=1 \
        --username "$POSTGRES_USER" \
        --dbname "$POSTGRES_DB" \
        --host /var/run/postgresql \
        -f "$migration"
done

echo "CIS database initialization completed."