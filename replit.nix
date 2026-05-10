{pkgs}: {
  deps = [
    pkgs.harfbuzz
    pkgs.freetype
    pkgs.fontconfig
    pkgs.libffi
    pkgs.gobject-introspection
    pkgs.gdk-pixbuf
    pkgs.cairo
    pkgs.pango
  ];
}
