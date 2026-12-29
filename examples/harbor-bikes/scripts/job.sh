#!/bin/sh
# Shared body of the example job scripts. $1 is the job's script name.
name="$1"
if [ "${HARBOR_FAIL:-}" = "$name" ]; then
  echo "$name: failed (example failure)" >&2
  exit 1
fi
echo "$name: ok"
