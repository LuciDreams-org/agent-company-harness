#!/bin/sh
# Every page has a title. Made-up test for the example project.
status=0
for page in pages/*.html; do
  grep -q "<title>" "$page" || { echo "no title: $page"; status=1; }
done
exit $status
