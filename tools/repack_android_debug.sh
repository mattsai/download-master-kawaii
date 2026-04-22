#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

export PATH="${HOME}/.local/bin:${PATH}"

if [ -n "${HTTP_PROXY:-}" ] && [ -z "${HTTPS_PROXY:-}" ]; then
  export HTTPS_PROXY="${HTTP_PROXY}"
fi
if [ -n "${http_proxy:-}" ] && [ -z "${https_proxy:-}" ]; then
  export https_proxy="${http_proxy}"
fi

cd "${REPO_ROOT}"
buildozer android debug
