#!/bin/sh
set -eu

case "$(uname -m)" in
  aarch64|arm64) mc_arch=linux-arm64 ;;
  x86_64) mc_arch=linux-amd64 ;;
  *) echo "unsupported arch $(uname -m)"; exit 1 ;;
esac

wget -q -O /tmp/mc "https://github.com/minio/mc/releases/download/RELEASE.2025-08-13T08-35-41Z/mc.${mc_arch}.RELEASE.2025-08-13T08-35-41Z"
chmod +x /tmp/mc

until /tmp/mc alias set local http://minio:9000 "$MINIO_ROOT_USER" "$MINIO_ROOT_PASSWORD"; do
  sleep 2
done

/tmp/mc mb --ignore-existing "local/${MINIO_BUCKET}"
/tmp/mc mb --ignore-existing local/langfuse
echo "buckets ${MINIO_BUCKET} and langfuse are ready"
