{
  description = "RL for Skull (Skull & Roses) — Python dev environment via uv";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-24.11";
    flake-utils.url = "github:numtide/flake-utils";
  };

  outputs = { self, nixpkgs, flake-utils }:
    flake-utils.lib.eachDefaultSystem (system:
      let
        pkgs = import nixpkgs { inherit system; };
        # Native libs that manylinux binary wheels (torch, numpy) load at
        # runtime. Nix's Python/loader won't find them on FHS paths, so we put
        # them on LD_LIBRARY_PATH.
        runtimeLibs = pkgs.lib.makeLibraryPath [
          pkgs.stdenv.cc.cc.lib   # libstdc++, libgcc_s, libgomp
          pkgs.zlib
        ];
      in
      {
        devShells.default = pkgs.mkShell {
          packages = [ pkgs.uv ];

          env = {
            # Let uv download and manage a standalone CPython rather than using
            # a nix-patched interpreter (avoids binary-wheel loader mismatches).
            UV_PYTHON_PREFERENCE = "only-managed";
            UV_PYTHON = "3.11";
          };

          shellHook = ''
            export LD_LIBRARY_PATH="${runtimeLibs}''${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
            echo "$(uv --version)"
            echo ""
            echo "Setup:   uv sync            # create .venv and install deps"
            echo "Run:     uv run python -m scripts.verify_encoder"
            echo "Verify:  uv run python -c 'import torch; print(torch.__version__)'"
          '';
        };
      });
}
