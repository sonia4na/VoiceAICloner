#!/bin/bash
# Double-click to start VoiceAICloner on macOS.
cd "$(dirname "$0")" || exit 1
bash scripts/launch.sh "$@"
status=$?
if [ "$status" -ne 0 ]; then
  echo
  read -r -p "Press Enter to close this window..." _
fi
exit "$status"
