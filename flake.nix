{
  description = "Infrahub development environment";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    flake-utils.url = "github:numtide/flake-utils";
  };

  outputs = { self, nixpkgs, flake-utils }:
    flake-utils.lib.eachDefaultSystem (system:
      let
        pkgs = nixpkgs.legacyPackages.${system};
      in
      {
        devShells.default = pkgs.mkShell {
          buildInputs = with pkgs; [
            git
            gh
            jq
            lychee
            vale
            stdenv.cc.cc.lib
            nodejs_24
          ] ++ lib.optionals stdenv.isLinux [
            # bonsai (enterprise extra) has no aarch64 Linux wheel, so it compiles from
            # sdist and links libldap + libsasl2. macOS uses a prebuilt wheel
            # against the system OpenLDAP, so neither is needed there.
            openldap
            cyrus_sasl
          ];

          shellHook = ''
            echo "Infrahub development environment"
            echo "Available tools:"
            echo "  - git: $(git --version)"
            echo "  - gh (GitHub CLI): $(gh --version | head -n1)"
            echo "  - jq (JSON processor): $(jq --version)"
            echo "  - lychee (link checker): $(lychee --version)"
            echo "  - vale (prose linter): $(vale --version)"
          '';
          LD_LIBRARY_PATH = pkgs.lib.makeLibraryPath ([
            pkgs.stdenv.cc.cc.lib
          ] ++ pkgs.lib.optionals pkgs.stdenv.isLinux [
            pkgs.openldap
            pkgs.cyrus_sasl
          ]);
        };
      }
    );
}
