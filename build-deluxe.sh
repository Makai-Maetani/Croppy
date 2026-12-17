#!/bin/sh
# Build the .deb:  ./build.sh 1.0.0
set -e
cd "$(dirname "$0")"
V=${1:-1.0.0}
D=$(mktemp -d)
chmod 755 "$D"
install -Dm755 deluxe.py "$D/usr/bin/croppy-deluxe"
install -Dm644 core.py "$D/usr/lib/croppy-deluxe/core.py"
install -Dm644 croppy-deluxe.desktop "$D/usr/share/applications/croppy-deluxe.desktop"
install -Dm644 croppy-deluxe.svg "$D/usr/share/icons/hicolor/scalable/apps/croppy-deluxe.svg"
mkdir "$D/DEBIAN"
cat > "$D/DEBIAN/control" <<END
Package: croppy-deluxe
Version: $V
Architecture: all
Maintainer: Mak
Depends: python3, python3-tk, python3-pil, python3-pil.imagetk, tkdnd, fontconfig, fonts-dejavu-core, zenity, libglib2.0-bin, pkexec | policykit-1
Section: graphics
Priority: optional
Description: Lightweight photo cropper and markup tool
 Open a photo, drag the box, and apply the crop.
END
dpkg-deb --root-owner-group --build "$D" "croppy-deluxe_${V}_all.deb"
rm -rf "$D"
