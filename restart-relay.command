#!/bin/zsh -l
# Relay: backend va frontend'ni qayta ishga tushiradi. Ikki marta bosish kifoya.
cd "$(dirname "$0")" || exit 1
BACK_PORT=$(grep -E '^PORT=' backend/.env 2>/dev/null | cut -d= -f2); BACK_PORT=${BACK_PORT:-3001}
FRONT_PORT=5173

echo "Eski jarayonlar to'xtatilmoqda (portlar $BACK_PORT va $FRONT_PORT)..."
for port in $BACK_PORT $FRONT_PORT; do
  pids=$(lsof -ti tcp:$port -sTCP:LISTEN 2>/dev/null)
  [ -n "$pids" ] && kill $pids 2>/dev/null
done
sleep 2

echo "Backend ishga tushirilmoqda..."
nohup .venv/bin/python backend/app.py > backend/relay.log 2>&1 &!
echo "Frontend ishga tushirilmoqda..."
(cd frontend && nohup npm run dev > vite.log 2>&1 &!)

for i in {1..20}; do
  sleep 1
  back=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:$BACK_PORT/api/bots)
  front=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:$FRONT_PORT/)
  [ "$back" = "401" ] && [ "$front" = "200" ] && break
done
echo ""
echo "Backend:  http://127.0.0.1:$BACK_PORT  -> $back (401 = ishlayapti)"
echo "Frontend: http://localhost:$FRONT_PORT  -> $front (200 = ishlayapti)"
[ "$back" != "401" ] && { echo "--- backend/relay.log ---"; tail -20 backend/relay.log; }
[ "$front" != "200" ] && { echo "--- frontend/vite.log ---"; tail -20 frontend/vite.log; }
echo ""
echo "Tayyor. Bu oynani yopsangiz ham serverlar ishlashda davom etadi."
