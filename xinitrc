#!/bin/sh
# Runs as the unprivileged kiosk user (see README.md). Never add --no-sandbox: the page embeds
# third-party iframes and shows arbitrary URLs sent to /api/url.
DASHBOARD_HOST="${DASHBOARD_HOST:-127.0.0.1}"
DASHBOARD_PORT="${DASHBOARD_PORT:-8090}"
DASHBOARD_API_USER="${DASHBOARD_API_USER:-projector-dashboard}"
SCREEN_ROTATE="${SCREEN_ROTATE:-normal}"
case "$SCREEN_ROTATE" in
  left | right) window_size=1080,1920 ;;
  *) window_size=1920,1080 ;;
esac

# The dashboard API (own user) switches the outputs with xrandr/xset
xhost "+si:localuser:${DASHBOARD_API_USER}"

xset s off
xset s noblank
xset -dpms
configure_outputs() {
  for out in $(xrandr --query | awk '/ connected/{print $1}'); do
    xrandr --output "$out" --mode 1920x1080 --rate 60 --rotate "$SCREEN_ROTATE" || xrandr --output "$out" --auto --rotate "$SCREEN_ROTATE"
  done
}
configure_outputs
(
  prev_connected=""
  while sleep 5; do
    curr_connected="$(xrandr --query | awk '/ connected/{print $1}' | tr '\n' ' ')"
    if [ -n "$curr_connected" ] && [ "$curr_connected" != "$prev_connected" ]; then
      configure_outputs
    fi
    prev_connected="$curr_connected"
  done
) &
openbox-session &
unclutter -idle 0.5 -root &
exec chromium \
  --kiosk \
  --incognito \
  --noerrdialogs \
  --disable-infobars \
  --disable-session-crashed-bubble \
  --disable-features=TranslateUI \
  --check-for-update-interval=31536000 \
  --autoplay-policy=no-user-gesture-required \
  --window-position=0,0 \
  --window-size="$window_size" \
  "http://${DASHBOARD_HOST}:${DASHBOARD_PORT}/"
