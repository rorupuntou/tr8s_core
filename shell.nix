{ pkgs ? import <nixpkgs> {} }:
pkgs.mkShell {
  packages = with pkgs; [
    gcc
    pkg-config
    alsa-lib
    alsa-utils
  ];

  LD_LIBRARY_PATH = pkgs.lib.makeLibraryPath [
    pkgs.alsa-lib
    pkgs.stdenv.cc.cc.lib
  ];
}
