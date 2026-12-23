# Ручная установка и удаление

[← README](../README.ru.md)

Выберите блок для своей версии OpenWrt. Для Lite замените имя пакета в последней команде на `luci-app-5gmodem-lite`.

### APK · OpenWrt 25.12

```sh
(
  set -eu
  feed=https://fildunsky.github.io/luci-app-5gmodem
  work=$(mktemp -d)
  trap 'rm -rf "$work"' EXIT
  key_sha256=f9df764078e9b7a12e522591d502f7f1ccb66d3ef84803e92c18f756ad44c045
  wget -O "$work/5gmodem.pem" "$feed/keys/5gmodem.pem"
  printf '%s  %s\n' "$key_sha256" "$work/5gmodem.pem" | sha256sum -c -
  mkdir -p /etc/apk/keys /etc/apk/repositories.d /etc/5gmodem/feed-apk
  cp "$work/5gmodem.pem" /etc/5gmodem/feed-apk/5gmodem.pem
  cp "$work/5gmodem.pem" /etc/apk/keys/5gmodem.pem
  config=/etc/apk/repositories.d/customfeeds.list
  grep -Fxqs "$feed/apk/packages.adb" "$config" ||
    printf '\n%s\n' "$feed/apk/packages.adb" >> "$config"
  apk update
  apk add --upgrade luci-app-5gmodem
)
```

### OPKG · OpenWrt 24.10

Если проверка подписей opkg выключена, установщик проверит подписи через временную конфигурацию. Репозиторий 5gmodem сохраняется для дальнейших обновлений через opkg, когда проверка подписей уже включена.

```sh
(
  set -eu
  feed=https://fildunsky.github.io/luci-app-5gmodem
  work=$(mktemp -d)
  trap 'rm -rf "$work"' EXIT
  key_sha256=fa14a4a77e6da0a81bc4a8ac21add85269222b342b9bcea9c7b41619cdfdda11
  wget -O "$work/5gmodem.pub" "$feed/keys/5gmodem.pub"
  printf '%s  %s\n' "$key_sha256" "$work/5gmodem.pub" | sha256sum -c -
  for tool in opkg-key usign; do
    command -v "$tool" >/dev/null 2>&1 || {
      printf 'Для подписанных репозиториев opkg требуется %s\n' "$tool" >&2
      exit 1
    }
  done
  mkdir -p /etc/5gmodem
  cp "$work/5gmodem.pub" /etc/5gmodem/feed-usign.pub
  opkg-key add /etc/5gmodem/feed-usign.pub
  config=/etc/opkg.conf
  entry="src/gz 5gmodem $feed/opkg"
  if grep -qsE '^[[:space:]]*option[[:space:]]+check_signature([[:space:]]|$)' /etc/opkg.conf /etc/opkg/*.conf; then
    grep -Fxqs "$entry" /etc/opkg.conf /etc/opkg/*.conf ||
      printf '%s\n' "$entry" > /etc/opkg/5gmodem.conf
  else
    config="$work/opkg.conf"
    cp /etc/opkg.conf "$config"
    printf '\noption check_signature\n' >> "$config"
    grep -Fxqs "$entry" /etc/opkg.conf /etc/opkg/*.conf ||
      printf '%s\n' "$entry" >> "$config"
  fi
  opkg -f "$config" update
  opkg -f "$config" install luci-app-5gmodem
)
```

После подключения репозитория можно обновляться из 5gmodem или через менеджер пакетов. Подписанный репозиторий также содержит доступные пакеты переводов `luci-i18n-5gmodem-*`. Для офлайн-установки используйте локальную копию подписанного репозитория и тот же проверенный открытый ключ. Для проверки отдельных IPK перед установкой к релизу приложен подписанный файл `ipk-sha256sums`.

Full включает ModemManager и пакеты QMI/MBIM. Lite подходит для устройств с малым объёмом памяти и использует AT-порт для метрик, SMS и управления диапазонами. Если дозвон зависит от пакетов Full, сохраняйте эту редакцию.

### Удаление и повторная установка

Для обычного обновления достаточно повторить команду установки своей редакции. **Перед удалением проверьте независимый доступ к роутеру**, например по кабелю через LAN. Обе редакции устанавливают обработчики netifd для `fibocom`, `qmiraw` и `mbimp`. Без них модем может не подключиться повторно, даже если настройки сети сохранились.

1. Скопируйте с роутера на компьютер `/etc/config/5gmodem`, `/etc/config/network`, `/etc/config/dhcp`, `/etc/config/firewall`, а также каталоги `/etc/5gmodem/` и `/etc/5gmodem-private/`, если они есть. Сохраните и данные из нестандартных путей. Проверьте копию и никому её не передавайте.
2. Проверьте план удаления командой `apk del --simulate luci-app-5gmodem` или `opkg --noaction remove luci-app-5gmodem`. Для Lite укажите `luci-app-5gmodem-lite`. Остановитесь, если в списке есть пакеты, от которых зависит связь. Не используйте принудительное удаление и очистку зависимостей.
3. Выполните только команду для своей системы и редакции.

| OpenWrt | Full | Lite |
|---|---|---|
| 25.12 | `apk del luci-app-5gmodem` | `apk del luci-app-5gmodem-lite` |
| 24.10 | `opkg remove luci-app-5gmodem` | `opkg remove luci-app-5gmodem-lite` |

После удаления в `/etc/config/dhcp` могут остаться исключения dnsmasq для защиты от DNS rebinding. Перед изменением списка `rebind_domain` сравните его с резервной копией. Часть исключений могла существовать до установки 5gmodem.

В системе могут остаться интерфейсы, их привязки к зонам файрвола, ключи и записи репозитория. Эти команды только показывают, что осталось.

```sh
uci -q show network | grep -E '\.(proto|modem_path)='
uci -q get 'dhcp.@dnsmasq[0].rebind_domain'
uci -q show firewall | grep -E '\.(name|network)='
if command -v apk >/dev/null; then
  grep -hF 'fildunsky.github.io/luci-app-5gmodem/apk' /etc/apk/repositories /etc/apk/repositories.d/*.list 2>/dev/null
  sha256sum /etc/apk/keys/5gmodem.pem
else
  grep -hF 'fildunsky.github.io/luci-app-5gmodem/opkg' /etc/opkg.conf /etc/opkg/*.conf 2>/dev/null
  sha256sum "/etc/opkg/keys/$(usign -F -p /etc/5gmodem/feed-usign.pub)"
fi
```

Сверьте имена интерфейсов с привязками к зонам и сравните сумму ключа с `key_sha256` в ручной инструкции для своего менеджера пакетов. Временный репозиторий OPKG не оставляет новой записи.

Для повторной установки запустите команду установки той же редакции. Сверьте настройки и восстановите из копии только недостающие изменения. Проверьте связь через модем до отключения кабеля LAN.
