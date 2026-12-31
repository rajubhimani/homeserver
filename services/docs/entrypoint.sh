#!/bin/sh
set -e
cp /template/index.html /tmp/index.html
# Analytics only when a script is set and the server is public: nothing on a local server calls out.
if [ -z "${PLAUSIBLE_SCRIPT:-}" ] || [ "${URL_SCHEME:-https}" = "http" ]; then
  sed -i '/PLAUSIBLE_SCRIPT_PLACEHOLDER/d' /tmp/index.html
fi
sed \
  -e "s/SITE_TITLE_PLACEHOLDER/${SITE_TITLE}/g" \
  -e "s/DOMAIN_PLACEHOLDER/${DOMAIN}/g" \
  -e "s/PLAUSIBLE_SCRIPT_PLACEHOLDER/${PLAUSIBLE_SCRIPT}/g" \
  /tmp/index.html > /usr/share/nginx/html/index.html
exec nginx -g 'daemon off;'
