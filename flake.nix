{
  description = "vexam: run and verify a publicly verifiable exam";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs =
    { self, nixpkgs }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
        "aarch64-darwin"
      ];
      forAll = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
    in
    {
      packages = forAll (pkgs: {
        default = pkgs.python3Packages.buildPythonApplication {
          pname = "vexam";
          version = "0.1.0";
          pyproject = true;
          src = self;
          build-system = [ pkgs.python3Packages.setuptools ];
          dependencies = with pkgs.python3Packages; [
            py-ecc
            # py_ecc imports eth_utils, which needs it.
            pydantic
          ];
          # git reads the subject repo, ssh-keygen checks signatures, ots
          # timestamps.
          makeWrapperArgs = [
            "--prefix"
            "PATH"
            ":"
            (pkgs.lib.makeBinPath [
              pkgs.git
              pkgs.openssh
              pkgs.opentimestamps-client
            ])
          ];
          nativeCheckInputs = [
            pkgs.python3Packages.pytestCheckHook
            pkgs.git
            pkgs.openssh
          ];
          meta.mainProgram = "vexam";
        };
      });

      apps = forAll (pkgs: {
        default = {
          type = "app";
          program = nixpkgs.lib.getExe self.packages.${pkgs.system}.default;
        };
      });

      # The tests run when the package builds (pytestCheckHook).
      checks = forAll (pkgs: {
        vexam = self.packages.${pkgs.system}.default;
      });

      devShells = forAll (pkgs: {
        default = pkgs.mkShell {
          inputsFrom = [ self.packages.${pkgs.system}.default ];
          packages = [ pkgs.nixfmt ];
        };
      });

      formatter = forAll (pkgs: pkgs.nixfmt);
    };
}
