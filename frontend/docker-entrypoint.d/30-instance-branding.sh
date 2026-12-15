#!/bin/sh
# Puts the instance's name, logo and language in index.html when the container
# starts (ADR F0007). Link previews (WhatsApp, Slack...) read that file and run
# no JavaScript, and the app reads its first language from <html lang>.
#
# Always rendered from the build's own copy, so a restart with other values, or
# none, starts clean. With nothing set the page is the build's, byte for byte.
# A page that cannot be written never stops the web server.
TEMPLATE="${INDEX_TEMPLATE:-/usr/share/nginx/index.template.html}"
INDEX="${INDEX_FILE:-/usr/share/nginx/html/index.html}"

# Text made safe for HTML, inside an attribute or not.
html() {
  printf '%s' "$1" | tr -s '[:cntrl:] ' ' ' |
    sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g' -e 's/"/\&quot;/g' -e "s/'/\&#39;/g" \
      -e 's/^ *//' -e 's/ *$//'
}
# Text made safe as a sed replacement delimited by |.
replacement() { printf '%s' "$1" | sed -e 's/[\\&|]/\\&/g'; }

name="$(html "${APP_NAME:-}")"
[ -n "$name" ] || name=Securo
url="$(html "${FRONTEND_URL:-}")"
url="${url%/}"
lang="${APP_LANGUAGE:-}"
case "$lang" in
  *[!A-Za-z-]*)
    echo "30-instance-branding: APP_LANGUAGE '$lang' is not a language code; using English" >&2
    lang='' ;;
esac

set --
[ -z "$lang" ] || set -- "$@" -e "s|<html lang=\"en\">|<html lang=\"$lang\">|"
if [ "$name" != Securo ] || [ -n "${APP_LOGO_PATH:-}" ]; then
  tags="<title>$name</title><meta property=\"og:title\" content=\"$name\" /><meta property=\"og:site_name\" content=\"$name\" /><meta property=\"og:type\" content=\"website\" /><meta name=\"twitter:card\" content=\"summary\" />"
  # Previews need an absolute address. Without a logo there is no image tag.
  case "$url" in
    http://* | https://*)
      [ -z "${APP_LOGO_PATH:-}" ] ||
        tags="$tags<meta property=\"og:image\" content=\"$url/api/branding/icon/512\" />" ;;
  esac
  set -- "$@" -e "s|<title>Securo</title>|$(replacement "$tags")|"
fi
[ $# -gt 0 ] || set -- -e ''

if page="$(sed "$@" "$TEMPLATE")" && [ -n "$page" ]; then
  printf '%s\n' "$page" 2>/dev/null > "$INDEX" ||
    echo "30-instance-branding: cannot write $INDEX; keeping the default page" >&2
else
  echo "30-instance-branding: cannot read $TEMPLATE; keeping the default page" >&2
fi
exit 0
