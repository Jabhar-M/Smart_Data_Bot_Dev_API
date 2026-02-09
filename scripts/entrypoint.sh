#!/bin/bash
set -e
set -o pipefail

# Optional: Run prestart script before starting the application
# if ! python scripts/kaleido.py; then
#   echo "[Entrypoint] Error: Failed to run scripts/kaleido.py" >&2
#   exit 1
# fi

# Install Chrome for Plotly if needed
if ! echo y | plotly_get_chrome; then
  echo "[Entrypoint] Error: Failed to run plotly_get_chrome" >&2
  exit 1
fi

# Run prompts versioning script
# if ! python scripts/prompts_versioning.py; then
#   echo "[Entrypoint] Error: Failed to run scripts/prompts_versioning.py" >&2
#   exit 1
# fi

# Run choreo_diagnose and exit if it fails
if ! choreo_diagnose; then
  echo "[Entrypoint] Error: Failed to run choreo_diagnose" >&2
  exit 1
fi

echo "Starting the application..."

exec "$@"