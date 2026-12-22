#!/bin/sh
# Starts OpenMetadata with the key pair of this installation. The image carries the key that
# is public in OpenMetadata's repository, so without one of its own it does not start.
set -eu
: "${OPENMETADATA_SIGNING_KEY:?is not set, run: uv run poe env}"
umask 077
keys=$(mktemp -d)
printf %s "${OPENMETADATA_SIGNING_KEY%%.*}" | base64 -d >"$keys/private.der"
printf %s "${OPENMETADATA_SIGNING_KEY##*.}" | base64 -d >"$keys/public.der"
unset OPENMETADATA_SIGNING_KEY
export RSA_PRIVATE_KEY_FILE_PATH="$keys/private.der" RSA_PUBLIC_KEY_FILE_PATH="$keys/public.der"
exec /bin/bash /openmetadata-start.sh
