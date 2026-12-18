#!/bin/sh

# Codename: Kaiju runs as the folder's user (the development copy too), and what it writes (the provider's password, the
# indexers' keys) is readable by that user only. Run as root (the tests' copies), it keeps the default.
[ "$(id -u)" = 0 ] || umask 077

# Ensure config.json exists in the mounted volume
if [ ! -f /app/config/config.json ]; then
  echo '{"indexers":[]}' > /app/config/config.json
  echo "✅ Created default config.json"
fi

exec "$@"
