#!/bin/sh
set -eu

# Official PostgreSQL image runs this script once on a NEW volume.
for service in clients staff tickets dialogs equipment shipments analytics exports attachments
do
    variable="$(printf '%s' "$service" | tr '[:lower:]' '[:upper:]')_DB_PASSWORD"
    password="$(printenv "$variable")"
    psql --username "$POSTGRES_USER" --dbname postgres \
        --set=ON_ERROR_STOP=1 --set=database="$service" --set=password="$password" <<'SQL'
CREATE ROLE :"database" LOGIN PASSWORD :'password';
CREATE DATABASE :"database" OWNER :"database";
REVOKE ALL ON DATABASE :"database" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"database" TO :"database";
SQL
done
