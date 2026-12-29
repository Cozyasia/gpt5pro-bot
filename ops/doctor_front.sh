# Подключается из start_telegram_local.sh. Любая неудача здесь оставляет Neyronix на его прежнем порту.
doctor_front() {
  [ "${DOCTOR_WEB:-1}" = "1" ] || return 0
  command -v nginx >/dev/null 2>&1 || return 0
  _front="${PORT:-10000}"
  _dom="${DOCTOR_DOMAIN:-$(sed -n 's/^DOCTOR_DOMAIN=//p' /etc/secrets/doctor.env 2>/dev/null | tr -d ' "\r' | head -n 1)}"
  _dom="${_dom:-doctorpuls.ru}"   # у сервиса на Render занят предел в 300 переменных, поэтому домен по умолчанию здесь
  case "$_dom" in *[!a-z0-9.-]*|"") _dom="doctor.invalid" ;; esac
  sed -e "s/__DOMAIN__/${_dom}/g; s/__PORT__/${_front}/g; s/__NEYRONIX__/18000/; s/__DOCTOR__/18001/" "${DOCTOR_FRONT_CONF:-/app/ops/doctor_front.conf}" > /tmp/doctor_front.conf || return 0
  if ! nginx -t -q -c /tmp/doctor_front.conf 2>/dev/null; then echo "DOCTOR_FRONT выключен: настройка не прошла проверку"; return 0; fi
  export PORT=18000 DOCTOR_WEB_PORT=18001
  [ "$_dom" = "doctor.invalid" ] || export DOCTOR_DOMAIN="$_dom"
  ( while :; do nginx -c /tmp/doctor_front.conf -g 'daemon off;' || true; sleep 1; done ) &
  echo "DOCTOR_FRONT включён"
}
doctor_front || true
