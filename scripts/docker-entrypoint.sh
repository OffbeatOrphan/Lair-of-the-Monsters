#!/bin/sh

# In an installed folder Codename: Kaiju runs as the folder's user, and what it writes (the provider's password, the
# indexers' keys) is readable by that user only. Run as root (the development copy), it keeps the default.
[ "$(id -u)" = 0 ] || umask 077

# Ensure config.json exists in the mounted volume: whole or not at all, as an empty one counts as damaged
if [ ! -f /app/config/config.json ]; then
  if echo '{"indexers":[]}' > /app/config/config.json.new && mv /app/config/config.json.new /app/config/config.json; then
    echo "✅ Created default config.json"
  else
    rm -f /app/config/config.json.new
  fi
fi

exec "$@"
