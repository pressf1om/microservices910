FROM postgres:16-alpine
# Copy instead of bind-mounting a script: Docker Desktop file sharing may
# report host scripts as executable while denying execution of the mount.
# The official entrypoint sources non-executable .sh files during first init.
COPY --chmod=0644 infra/postgres/init-databases.sh /docker-entrypoint-initdb.d/01-init.sh
