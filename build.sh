#!/bin/sh
# Build the .deb:  ./build.sh 1.0.0
set -e
cd "$(dirname "$0")"
V=${1:-1.0.0}
D=$(mktemp -d)
chmod 755 "$D"
install -Dm755 croppy.py "$D/usr/bin/croppy"
install -Dm644 croppy.desktop "$D/usr/share/applications/croppy.desktop"
install -Dm644 croppy.svg "$D/usr/share/icons/hicolor/scalable/apps/croppy.svg"
mkdir "$D/DEBIAN"
cat > "$D/DEBIAN/control" <<END
Package: croppy
Version: $V
Architecture: all
Maintainer: Mak
Depends: python3, python3-tk, python3-pil, python3-pil.imagetk, tkdnd, libglib2.0-bin
Section: graphics
Priority: optional
Description: Lightweight photo cropper
 Open a photo, drag the box, and apply the crop.
END
dpkg-deb --root-owner-group --build "$D" "croppy_${V}_all.deb"
rm -rf "$D"
