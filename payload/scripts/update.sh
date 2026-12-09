#!/usr/bin/env bash
# StorCore application updater.
# Updates application files only; never modifies RAID/LVM/iSCSI/network data paths.
set -Eeuo pipefail
umask 077

APP='StorCore'
CONFIG='/etc/r510-storage/update.conf'
KEYRING='/etc/r510-storage/update-keyring.gpg'
STATE='/var/lib/r510-storage'
BACKUPS="$STATE/update-backups"
API='https://api.github.com'
TMP=''
CURL_AUTH_CONFIG=''

log() { printf '[storcore-update] %s\n' "$*"; }
die() { log "ERRO: $*" >&2; exit 1; }
cleanup() {
  [[ -z "$TMP" || ! -d "$TMP" ]] || rm -rf -- "$TMP"
  [[ -z "$CURL_AUTH_CONFIG" || ! -f "$CURL_AUTH_CONFIG" ]] || rm -f -- "$CURL_AUTH_CONFIG"
}
trap cleanup EXIT

require_root() { [[ "$(id -u)" -eq 0 ]] || die 'Execute como root.'; }
load_config() {
  [[ -r "$CONFIG" ]] || die "Configuração ausente: $CONFIG. Consulte docs/UPDATE.md."
  local repo
  repo="$(sed -n 's/^GITHUB_REPOSITORY=//p' "$CONFIG" | tail -n1 | tr -d '\r')"
  [[ "$repo" =~ ^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$ ]] || die 'GITHUB_REPOSITORY inválido em update.conf.'
  GITHUB_REPOSITORY="$repo"
}
prepare_curl_auth() {
  local token_file='/etc/r510-storage/github-token' token
  [[ -s "$token_file" ]] || return 0
  token="$(tr -d '\r\n' < "$token_file")"
  [[ "$token" =~ ^[A-Za-z0-9_=-]+$ ]] || die 'Token GitHub contém caracteres inválidos.'
  CURL_AUTH_CONFIG="$(mktemp /run/r510-update-curl.XXXXXX)"
  chmod 0600 "$CURL_AUTH_CONFIG"
  printf 'oauth2-bearer = "%s"\n' "$token" > "$CURL_AUTH_CONFIG"
}

get_release() {
  command -v curl >/dev/null || die 'curl não instalado.'
  command -v jq >/dev/null || die 'jq não instalado.'
  prepare_curl_auth
  local auth=()
  [[ -z "$CURL_AUTH_CONFIG" ]] || auth+=(--config "$CURL_AUTH_CONFIG")
  curl "${auth[@]}" --fail --silent --show-error --location \
    --retry 3 --retry-delay 2 \
    -H 'Accept: application/vnd.github+json' \
    -H 'X-GitHub-Api-Version: 2022-11-28' \
    "$API/repos/$GITHUB_REPOSITORY/releases/latest"
}
asset_url() {
  local json="$1" name="$2"
  jq -er --arg n "$name" '[.assets[] | select(.name == $n) | .browser_download_url][0]' <<<"$json"
}
version_from_tag() {
  local tag="$1"
  tag="${tag#v}"
  [[ "$tag" =~ ^[0-9]+\.[0-9]+\.[0-9]+([.-][A-Za-z0-9.-]+)?$ ]] || die "Tag de versão inválida: $tag"
  printf '%s' "$tag"
}

current_version() {
  if [[ -r /etc/r510-storage/version ]]; then cat /etc/r510-storage/version; else printf 'unknown'; fi
}

check_release() {
  local json tag version current
  json="$(get_release)" || die 'Não foi possível consultar a última release do GitHub.'
  tag="$(jq -er '.tag_name' <<<"$json")" || die 'Release sem tag.'
  version="$(version_from_tag "$tag")"
  current="$(current_version)"
  printf 'Aplicação: %s\nRepositório: %s\nVersão instalada: %s\nÚltima versão publicada: %s (%s)\n' \
    "$APP" "$GITHUB_REPOSITORY" "$current" "$version" "$tag"
  if [[ "$current" == "$version" ]]; then
    log 'A aplicação já está na última versão publicada.'
  else
    log 'Existe uma atualização disponível. Use: storcore-update apply'
  fi
}

safe_tar_list() {
  local archive="$1" entry
  while IFS= read -r entry; do
    [[ "$entry" != /* ]] || die "Caminho absoluto no pacote: $entry"
    [[ "/$entry/" != *'/../'* ]] || die "Travessia de diretório no pacote: $entry"
  done < <(tar -tzf "$archive")
}

make_backup() {
  local stamp dest
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  dest="$BACKUPS/$stamp-$(current_version)"
  install -d -m 0700 "$dest"
  local paths=()
  [[ ! -d /usr/share/storcore/web ]] || paths+=(usr/share/storcore/web)
  [[ ! -f /usr/local/sbin/storcore-storage-ops ]] || paths+=(usr/local/sbin/storcore-storage-ops)
  [[ ! -f /etc/r510-storage/profile.json ]] || paths+=(etc/r510-storage/profile.json)
  [[ ! -f /etc/r510-storage/version ]] || paths+=(etc/r510-storage/version)
  local f
  for f in r510-export-config r510-stage-restore r510-upload-gdrive r510-daily-backup storcore-update r510-update; do
    [[ ! -e "/usr/local/sbin/$f" ]] || paths+=("usr/local/sbin/$f")
  done
  for f in r510-daily-backup.service r510-daily-backup.timer; do
    [[ ! -e "/etc/systemd/system/$f" ]] || paths+=("etc/systemd/system/$f")
  done
  if ((${#paths[@]})); then tar -czf "$dest/application-backup.tar.gz" -C / "${paths[@]}"; fi
  printf '%s\n' "$dest" > "$BACKUPS/LATEST"
  chmod 0600 "$BACKUPS/LATEST"
  log "Backup da aplicação criado em $dest"
}

restore_snapshot() {
  local dir="$1"
  [[ -s "$dir/application-backup.tar.gz" ]] || die "Snapshot de aplicação inválido: $dir"
  tar -xzf "$dir/application-backup.tar.gz" -C /
  systemctl daemon-reload
  log 'Arquivos da aplicação restaurados. Nenhum serviço de storage foi reiniciado.'
}

install_release() {
  local root="$1" version="$2" web_src="$1/payload/web"
  [[ -d "$web_src" && -s "$web_src/server.py" ]] || die 'Aplicação web StorCore ausente no pacote.'
  [[ -s "$root/payload/profile.json" ]] || die 'profile.json ausente no pacote.'
  local f
  for f in "$root"/payload/scripts/*.sh; do [[ -e "$f" ]] && bash -n "$f"; done
  python3 -m py_compile "$web_src/server.py" "$root/payload/scripts/storage-ops.py"
  if command -v node >/dev/null 2>&1; then node --check "$web_src/app.js" >/dev/null; fi

  local stage='/usr/share/storcore/.web.new'
  install -d -m 0755 /usr/share/storcore
  rm -rf -- "$stage"
  install -d -m 0755 "$stage"
  cp -a "$web_src"/. "$stage"/
  rm -rf -- /usr/share/storcore/web.old
  if [[ -d /usr/share/storcore/web ]]; then
    mv /usr/share/storcore/web /usr/share/storcore/web.old
  fi
  mv "$stage" /usr/share/storcore/web
  rm -rf -- /usr/share/storcore/web.old

  install -d -m 0750 /usr/local/sbin /etc/r510-storage /etc/systemd/system
  local source target
  for source in "$root"/payload/scripts/*.sh; do
    [[ -f "$source" ]] || continue
    case "$(basename "$source")" in
      export-config.sh) target=r510-export-config ;;
      stage-restore.sh) target=r510-stage-restore ;;
      upload-gdrive.sh) target=r510-upload-gdrive ;;
      daily-backup.sh) target=r510-daily-backup ;;
      update.sh) target=storcore-update ;;
      *) die "Script sem mapeamento de instalação: $(basename "$source")" ;;
    esac
    install -m 0750 "$source" "/usr/local/sbin/.${target}.new"
    mv -f "/usr/local/sbin/.${target}.new" "/usr/local/sbin/$target"
  done
  install -m 0750 "$root/payload/scripts/storage-ops.py" /usr/local/sbin/storcore-storage-ops
  # Preserve existing config/secrets: only update the non-secret profile and version.
  install -m 0640 "$root/payload/profile.json" /etc/r510-storage/profile.json
  if [[ -d "$root/payload/systemd" ]]; then
    for f in "$root"/payload/systemd/*; do
      [[ -f "$f" ]] || continue
      install -m 0644 "$f" "/etc/systemd/system/$(basename "$f")"
    done
  fi
  install -m 0644 "$root/payload/systemd/storcore-web.service" /etc/systemd/system/storcore-web.service
  ln -sfn storcore-update /usr/local/sbin/r510-update
  printf '%s\n' "$version" > /etc/r510-storage/version
  chmod 0644 /etc/r510-storage/version
  systemctl daemon-reload
  systemctl restart storcore-web.service
  log "Aplicação atualizada para $version. Conta local, configuração de rede e serviços de storage foram preservados."
}

apply_update() {
  command -v gpgv >/dev/null || die 'gpgv não instalado.'
  command -v sha256sum >/dev/null || die 'sha256sum não instalado.'
  [[ -s "$KEYRING" ]] || die "Chave pública de atualização ausente: $KEYRING. Consulte docs/UPDATE.md."
  local json tag version pkg_name checks_name sig_name pkg_url checks_url sig_url
  json="$(get_release)" || die 'Não foi possível consultar a última release.'
  tag="$(jq -er '.tag_name' <<<"$json")" || die 'Release sem tag.'
  version="$(version_from_tag "$tag")"
  [[ "$(current_version)" != "$version" ]] || { log 'Já está atualizado.'; return 0; }
  pkg_name="storcore-$version.tar.gz"
  checks_name='SHA256SUMS'
  sig_name='SHA256SUMS.asc'
  pkg_url="$(asset_url "$json" "$pkg_name")" || die "Asset ausente: $pkg_name"
  checks_url="$(asset_url "$json" "$checks_name")" || die "Asset ausente: $checks_name"
  sig_url="$(asset_url "$json" "$sig_name")" || die "Asset ausente: $sig_name"

  TMP="$(mktemp -d /var/tmp/r510-update.XXXXXX)"
  local auth=()
  [[ -z "$CURL_AUTH_CONFIG" ]] || auth+=(--config "$CURL_AUTH_CONFIG")
  curl "${auth[@]}" -fLsS --retry 3 "$pkg_url" -o "$TMP/$pkg_name"
  curl "${auth[@]}" -fLsS --retry 3 "$checks_url" -o "$TMP/$checks_name"
  curl "${auth[@]}" -fLsS --retry 3 "$sig_url" -o "$TMP/$sig_name"
  gpgv --keyring "$KEYRING" "$TMP/$sig_name" "$TMP/$checks_name" || die 'Assinatura GPG inválida.'
  (cd "$TMP" && grep -F "  $pkg_name" "$checks_name" | sha256sum --check --status) || die 'SHA256 do pacote não confere.'
  safe_tar_list "$TMP/$pkg_name"
  mkdir "$TMP/unpack"
  tar -xzf "$TMP/$pkg_name" --no-same-owner --no-same-permissions -C "$TMP/unpack"
  [[ "$(tr -d '\r\n' < "$TMP/unpack/VERSION")" == "$version" ]] || die 'Versão interna não corresponde à release.'

  printf 'Atualizar Storage Manager %s -> %s?\n' "$(current_version)" "$version"
  printf 'Esta atualização troca o painel e helper do StorCore; não executa alterações em RAID, LVM, LUNs, rede ou parâmetros de kernel.\n'
  read -r -p 'Digite ATUALIZAR para confirmar: ' answer
  [[ "$answer" == 'ATUALIZAR' ]] || die 'Atualização cancelada.'
  make_backup
  local snapshot
  snapshot="$(cat "$BACKUPS/LATEST")"
  if ! install_release "$TMP/unpack" "$version"; then
    log 'Falha ao aplicar atualização. Restaurando snapshot da aplicação...'
    restore_snapshot "$snapshot"
    die 'Atualização revertida.'
  fi
  log 'Atualização concluída. Verifique o painel StorCore em uma nova sessão do navegador.'
}

rollback_update() {
  [[ -s "$BACKUPS/LATEST" ]] || die 'Nenhum backup de aplicação disponível para rollback.'
  local dir
  dir="$(cat "$BACKUPS/LATEST")"
  [[ "$dir" == "$BACKUPS"/* ]] || die 'Referência de snapshot inválida.'
  [[ -d "$dir" ]] || die 'Snapshot não encontrado.'
  printf 'Restaurar versão anterior da aplicação a partir de %s?\n' "$dir"
  read -r -p 'Digite ROLLBACK para confirmar: ' answer
  [[ "$answer" == 'ROLLBACK' ]] || die 'Rollback cancelado.'
  restore_snapshot "$dir"
  log 'Rollback da aplicação concluído.'
}

usage() {
  cat <<'USAGE'
Uso: storcore-update <check|apply|rollback|version>
  check     Consulta a última versão publicada no GitHub.
  apply     Verifica assinatura/hash, cria backup e atualiza somente a aplicação.
  rollback  Restaura o último snapshot da aplicação.
  version   Exibe a versão instalada.
USAGE
}

cmd="${1:-}"
case "$cmd" in
  version) current_version ;;
  check) require_root; load_config; check_release ;;
  apply) require_root; load_config; apply_update ;;
  rollback) require_root; rollback_update ;;
  *) usage; exit 2 ;;
esac
