
PACKAGE_NAME=ryzen-smu-dkms
PACKAGE_SOURCES=/usr/share/ryzen-smu-dkms
LEGACY_SOURCES=/usr/src
MODULE_SYSFS=/sys/module/ryzen_smu
DRIVER_SYSFS=/sys/kernel/ryzen_smu_drv
MANAGED_MARKER=.ryzen-smu-dkms

fail() {
    echo "$PACKAGE_NAME: $*" >&2
    exit 1
}

valid_component() {
    case "$1" in ''|.|..|*[!a-zA-Z0-9._+-]*) return 1 ;; esac
}

load_dkms_paths() {
    dkms_release="$(dkms --version)" || return 1
    case "$dkms_release" in
        'dkms: '*) dkms_release="${dkms_release#dkms: }" ;;
        dkms-*) dkms_release="${dkms_release#dkms-}" ;;
    esac
    release="$(printf '%s\n' "$dkms_release" | awk -F . '
        $0 !~ /^[0-9]+\.[0-9]+\.[0-9]+/ { invalid=1; next }
        $1 == 3 || ($1 == 2 && $2 == 8) { printf "%d.%d.%d\n", $1, $2, $3; next }
        { invalid=1 }
        END { if (NR != 1 || invalid) exit 1 }
    ')" || return 1
    # Evaluate DKMS system configuration in a separate Bash process with the
    # version-specific file order and framework state carried between files.
    paths="$(bash --noprofile --norc -p -c '
        IFS=. read -r major minor patch <<< "$1"
        dkms_tree=/var/lib/dkms
        source_tree=/usr/src
        install_tree=/lib/modules
        tmp_location=${TMPDIR:-/tmp}
        current_kernel=$(uname -r)
        current_os=$(uname -s)
        verbose=
        symlink_modules=

        set -- /etc/dkms/framework.conf
        if (( major == 3 && (minor > 0 || patch >= 4) )); then
            set -- "$@" /etc/dkms/framework.conf.d/*.conf
        fi
        shared=()
        if (( major == 3 && (minor > 0 || patch >= 9) )); then
            shared=(source_tree dkms_tree install_tree tmp_location verbose symlink_modules
                    autoinstall_all_kernels modprobe_on_install)
            if (( minor >= 1 )); then
                shared+=(parallel_jobs)
            fi
            if (( minor >= 2 || (minor == 1 && patch >= 2) )); then
                shared+=(compress_gzip_opts compress_xz_opts compress_zstd_opts)
                compress_gzip_opts=
                compress_xz_opts="--check=crc32 --lzma2=dict=1MiB"
                compress_zstd_opts="-q --rm -T0"
                if (( minor == 1 && patch < 5 )); then
                    compress_gzip_opts="-9"
                    compress_zstd_opts="-q -T0 -19"
                elif (( minor == 1 && patch == 5 )); then
                    compress_zstd_opts="-q -T0"
                fi
            fi
            if (( minor >= 2 )); then
                shared+=(post_transaction)
            fi
            if (( minor >= 3 )); then
                shared+=(build_environment)
            fi
        fi

        newline=$(printf "\n.")
        newline=${newline%.}
        end_of_settings="${newline}__ryzen_smu_framework_end__"
        read_settings() {
            local name declaration attributes
            . "$1" >/dev/null || return 1
            for name in "${shared[@]}"; do
                [[ -v $name ]] || continue
                declaration=$(declare -p "$name") || return 1
                attributes=${declaration#declare -}
                case "${attributes%% *}" in *[aA]*) return 1 ;; esac
                builtin printf "%s=%q\n" "$name" "${!name}"
            done
            builtin printf "%s\n" "$end_of_settings"
        }
        for conf do
            [[ -e $conf || -L $conf ]] || continue
            [[ -f $conf && -r $conf ]] || exit 1
            if (( ${#shared[@]} == 0 )); then
                . "$conf" >/dev/null || exit 1
            else
                settings=$(read_settings "$conf") || exit 1
                [[ $settings == *"$end_of_settings" ]] || exit 1
                eval "${settings%"$end_of_settings"}" || exit 1
            fi
        done
        for directory in "$dkms_tree" "$source_tree"; do
            [[ $directory == /* && $directory != *"$newline"* ]] || exit 1
            canonical=$(realpath -m -- "$directory") || exit 1
            [[ $canonical == /* && $canonical != / && $canonical != *"$newline"* ]] || exit 1
            builtin printf "%s\n" "$canonical"
        done
    ' dkms-paths "$release")" || return 1
    NL='
'
    DKMS_TREE="${paths%%"$NL"*}"
    SOURCE_TREE="${paths#*"$NL"}"
    case "$SOURCE_TREE" in *"$NL"*) return 1 ;; esac
    [ "$paths" != "$DKMS_TREE" ] && [ -n "$DKMS_TREE" ] && [ -n "$SOURCE_TREE" ]
}

dkms_run() {
    dkms "$@" --dkmstree "$DKMS_TREE" --sourcetree "$SOURCE_TREE"
}

installed_version() (
    status="$(dkms_run status -m ryzen_smu -k "$1" -a "$2")" || exit 1
    printf '%s\n' "$status" | awk -F '[, :]+' -v kernel="$1" -v arch="$2" '
        /^ryzen_smu\// && $2 == kernel && $3 == arch && $4 == "installed" { sub(/^ryzen_smu\//, "", $1); version=$1; count++ }
        $1 == "ryzen_smu" && $3 == kernel && $4 == arch && $5 == "installed" { version=$2; count++ }
        END { if (count > 1) exit 1; if (count == 1) print version }
    '
)

module_present() {
    [ -d "$MODULE_SYSFS" ] || [ -d "$DRIVER_SYSFS" ]
}

running_id() (
    note="$MODULE_SYSFS/notes/.note.gnu.build-id"
    [ -r "$note" ] || exit 1
    # The GNU build-ID note starts with a 12-byte header and a four-byte name.
    id="$(od -An -v -tx1 -j 16 "$note")" || exit 1
    id="$(printf '%s' "$id" | tr -d '[:space:]')"
    [ -n "$id" ] || exit 1
    printf '%s\n' "$id"
)

file_id() (
    [ -f "$1" ] || exit 1
    file="$1"
    case "$file" in
        *.ko) reader= ;;
        *.ko.gz) reader=gzip ;;
        *.ko.xz) reader=xz ;;
        *.ko.zst) reader=zstd ;;
        *) exit 1 ;;
    esac
    if [ -n "$reader" ]; then
        scratch="$(mktemp -- "$DKMS_TREE/.ryzen-smu-build-id.XXXXXX")" || exit 1
        trap 'rm -f -- "$scratch"' EXIT
        "$reader" -dc -- "$file" > "$scratch" || exit 1
        file="$scratch"
    fi
    notes="$(LC_ALL=C readelf --notes "$file" 2>/dev/null)" || exit 1
    printf '%s\n' "$notes" | awk '/Build ID: [0-9a-fA-F]+$/ { print tolower($NF); found=1; exit } END { if (!found) exit 1 }'
)

retained_id() (
    valid_component "$1" && valid_component "$2" && valid_component "$3" || exit 1
    dir="$DKMS_TREE/ryzen_smu/$1/$2/$3/module"
    for artifact in "$dir"/ryzen_smu.ko "$dir"/ryzen_smu.ko.zst "$dir"/ryzen_smu.ko.xz "$dir"/ryzen_smu.ko.gz; do
        [ -f "$artifact" ] || continue
        file_id "$artifact"
        exit $?
    done
    exit 1
)

disk_id() (
    resolved="$(modinfo -n ryzen_smu 2>/dev/null)" || exit 1
    disk="$(file_id "$resolved")" || exit 1
    retained="$(retained_id "$1" "$2" "$3")" || exit 1
    [ "$disk" = "$retained" ] || exit 1
    printf '%s\n' "$disk"
)

owned_source() (
    valid_component "$1" || exit 1
    registry="$DKMS_TREE/ryzen_smu/$1"
    [ -L "$registry/source" ] || exit 1
    source_dir="$(readlink -f -- "$registry/source")" || exit 1
    if [ "$source_dir" = "$SOURCE_TREE/ryzen_smu-$1" ] || [ "$source_dir" = "$registry/.legacy-sources" ]; then
        [ -f "$source_dir/dkms.conf" ] && [ -f "$source_dir/$MANAGED_MARKER" ] || exit 1
        printf '%s\n' "$source_dir"
    else
        exit 1
    fi
)

stage_sources() (
    source_dir="$1"
    target_dir="$2"
    version="$3"
    if [ -e "$target_dir" ] || [ -L "$target_dir" ]; then
        [ ! -L "$target_dir" ] && [ -f "$target_dir/$MANAGED_MARKER" ] || exit 1
        printf '%s\n' existing
        exit 0
    fi
    staged="$(mktemp -d "${target_dir%/*}/.ryzen-smu-dkms.XXXXXX")" || exit 1
    trap 'rm -rf -- "$staged"' EXIT
    for file in drv.c smu.c smu.h Makefile LICENSE dkms.conf; do
        [ ! -L "$source_dir/$file" ] && cp -- "$source_dir/$file" "$staged/$file" || exit 1
    done
    for file in "$source_dir"/*.c "$source_dir"/*.h "$source_dir/VERSION"; do
        [ -f "$file" ] || continue
        [ ! -L "$file" ] && cp -- "$file" "$staged/" || exit 1
    done
    printf '%s\n' "$version" > "$staged/$MANAGED_MARKER" || exit 1
    chmod 755 "$staged" || exit 1
    mv -T -n -- "$staged" "$target_dir" || exit 1
    if [ ! -e "$staged" ]; then
        printf '%s\n' created
    elif [ ! -L "$target_dir" ] && [ -f "$target_dir/$MANAGED_MARKER" ]; then
        printf '%s\n' existing
    else
        exit 1
    fi
)

unregister() (
    version="$1"
    source_dir="$2"
    registry="$DKMS_TREE/ryzen_smu/$version"
    if [ -e "$registry" ] || [ -L "$registry" ]; then
        owned="$(owned_source "$version")" || exit 1
        [ "$owned" = "$source_dir" ] || exit 1
        dkms_run remove -m ryzen_smu -v "$version" --all || exit 1
        [ ! -e "$registry" ] && [ ! -L "$registry" ] || exit 1
    fi
)

remove_registration() {
    unregister "$1" "$2" && rm -rf -- "$2"
}

discard_candidate() (
    # A previous registration may contain uninstalled builds for other kernels.
    [ "$3" = 1 ] || exit 0
    status="$(dkms_run status -m ryzen_smu -v "$1")" || exit 0
    if printf '%s\n' "$status" | grep -Eq ': installed([[:space:]]|-|$)'; then
        exit 0
    fi
    if ! unregister "$1" "$2" || { [ "$4" = created ] && ! rm -rf -- "$2"; }; then
        echo "$PACKAGE_NAME: could not discard unused candidate $1; kept its sources." >&2
    fi
)

load_verified() {
    modprobe ryzen_smu && [ -d "$DRIVER_SYSFS" ] && [ "$(running_id)" = "$1" ]
}
