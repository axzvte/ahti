#!/usr/bin/env bash
# Optional rootless, pinned Linux x86_64 installation. No FUSE or sudo required.
set -euo pipefail

version=2026.11
archive_sha=6e8cd7049c09ef48ec7ea2ece88e91f2c70bf67547c77a71b6ff44c4e008fa06
prefix="${1:-${XDG_DATA_HOME:-$HOME/.local/share}/ahti/bambu/$version}"
if [[ $(uname -s) != Linux || $(uname -m) != x86_64 ]]; then
    echo 'This installer supports Linux x86_64 (including WSL) only.' >&2
    exit 1
fi
for dependency in curl sha256sum python3; do
    command -v "$dependency" >/dev/null || { echo "Missing $dependency" >&2; exit 1; }
done
prefix=$(python3 -c 'import os,sys; print(os.path.abspath(sys.argv[1]))' "$prefix")
if [[ "$prefix" == *[[:space:]]* ]]; then
    echo 'Choose an installation path without whitespace; upstream Bambu settings require it.' >&2
    exit 1
fi
if [[ -e "$prefix" ]]; then
    echo "Installation path already exists: $prefix (left unchanged)" >&2
    exit 1
fi
mkdir -p "$(dirname "$prefix")"
staging=$(mktemp -d "$(dirname "$prefix")/.bambu-install.XXXXXX")
trap 'rm -rf -- "$staging"' EXIT
echo "Downloading Bambu $version (about 509 MiB) from the official distribution..."
curl --fail --location --retry 3 --proto '=https' \
    "https://release.bambuhls.eu/bambu-$version.AppImage" -o "$staging/bambu.AppImage"
printf '%s  %s\n' "$archive_sha" "$staging/bambu.AppImage" | sha256sum --check --status
chmod +x "$staging/bambu.AppImage"
(cd "$staging"; ./bambu.AppImage --appimage-extract > extract.log)
# The installed wrapper sources the tool's environment on every invocation.
cat > "$staging/squashfs-root/bambu" <<'WRAPPER'
#!/usr/bin/env bash
set -e
bambu_root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
# Upstream settings scripts are not written for nounset.
source "$bambu_root/usr/settings.sh"
if [[ -z "${BAMBU_HLS:-}" || -z "${BAMBU_HLS_BACKEND_PATH:-}" ]]; then
    echo 'Bambu environment initialization failed.' >&2
    exit 1
fi
exec "$bambu_root/AppRun" "$@"
WRAPPER
chmod +x "$staging/squashfs-root/bambu"
"$staging/squashfs-root/bambu" --version > "$staging/version.log"
mv -T -- "$staging/squashfs-root" "$prefix"
printf 'Installed: %s\nRun with: --bambu "%s/bambu"\n' "$prefix" "$prefix"
