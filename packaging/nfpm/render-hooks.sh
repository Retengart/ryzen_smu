#!/bin/sh
set -eu

version="$1"
output="$2"
case "$version" in ''|.|..|*[!a-zA-Z0-9._+-]*) exit 1 ;; esac
here="$(dirname -- "$0")"
mkdir -p -- "$output"
for hook in preinstall postinstall preremove; do
    {
        printf '#!/bin/sh\nset -eu\nVERSION=%s\n' "$version"
        cat "$here/dkms-common.sh" "$here/$hook.sh.in"
    } > "$output/$hook.sh"
    chmod 0755 "$output/$hook.sh"
done
