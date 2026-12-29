#!/bin/sh
# Content gate for Harbor Bikes guides and newsletters.
# Exit 0: pass. Exit 1: fail. Exit 3: nothing to look at.
[ "$#" -eq 0 ] && exit 3
for file in "$@"; do
  [ -s "$file" ] || exit 1
  if grep -qE '\bTODO\b|[Ll]orem ipsum|\[[Ii]nsert' "$file"; then
    echo "placeholder text in $file"
    exit 1
  fi
done
exit 0
