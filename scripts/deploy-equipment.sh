#!/usr/bin/env bash
set -euo pipefail

if [[ $# -ne 2 ]]; then
    printf 'Usage: %s REGISTRY_ID CONTAINER_ID\n' "$0" >&2
    exit 2
fi

registry_id=$1
container_id=$2
repository_name=ikbo6723-troetskiy-belitsky-derevyanko-kbeyan-zhernakov
repository="$registry_id/$repository_name"
cd -- "$(dirname -- "$0")/.."
image="cr.yandex/$repository:$(git rev-parse HEAD)"

docker_cmd=(docker)
if ! docker info >/dev/null 2>&1; then
    docker_cmd=(sudo docker)
fi
docker_config=$(mktemp -d)
trap 'rm -f -- "$docker_config/config.json"; rmdir -- "$docker_config" 2>/dev/null || true' EXIT

"${docker_cmd[@]}" build --platform linux/amd64 -f services/equipment/Dockerfile -t "$image" .
yc iam create-token | "${docker_cmd[@]}" --config "$docker_config" login --username iam --password-stdin cr.yandex
"${docker_cmd[@]}" --config "$docker_config" push "$image"

repository_id=$(yc container repository get "$repository" --format json | jq -er .id)
if ! yc container repository list-access-bindings "$repository_id" --format json |
    jq -e 'any(.[]; .role_id == "container-registry.images.puller" and .subject.type == "system" and .subject.id == "allUsers")' >/dev/null; then
    yc container repository add-access-binding "$repository_id" \
        --role container-registry.images.puller --subject system:allUsers
fi

internal_key=$(openssl rand -hex 32)
jwt_secret=$(openssl rand -hex 32)
yc serverless container revision deploy --container-id "$container_id" --image "$image" \
    --cores 1 --memory 512MB --execution-timeout 30s \
    --environment "DATABASE_URL=sqlite+aiosqlite:////tmp/equipment.db,BROKER_ENABLED=false,INTERNAL_API_KEY=$internal_key,JWT_SECRET=$jwt_secret" \
    --format json | jq -e '{id, status, image: .image.image_url}'

url=$(yc serverless container get "$container_id" --format json | jq -er .url)
token=$(yc iam create-token)
curl --fail-with-body --silent --show-error --retry 4 --retry-all-errors --max-time 35 \
    -H "Authorization: Bearer $token" "${url%/}/health"
printf '\n'
if ! result=$(curl --fail-with-body --silent --show-error --max-time 35 \
    -H "Authorization: Bearer $token" -H "X-Equipment-Key: $internal_key" \
    -H 'Content-Type: application/json' -d '{"serial_number":"00M123456789012"}' \
    "${url%/}/serial/resolve"); then
    printf '%s\n' "$result" >&2
    exit 1
fi
printf '%s\n' "$result"
jq -e '.model == "X1C"' <<< "$result" >/dev/null
