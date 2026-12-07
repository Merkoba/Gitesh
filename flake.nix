{
  description = "Gitesh - a mouse-driven git overview for multiple repositories";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAllSystems = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
      pythonFor = pkgs: pkgs.python3.withPackages (ps: [ ps.tkinter ps.platformdirs ps.pygments ]);
    in
    {
      packages = forAllSystems (pkgs: {
        default = pkgs.writeShellApplication {
          name = "gitesh";
          # zenity is optional: it gives a native folder picker in the "Add repo" wizard.
          # libnotify (notify-send) is optional: desktop notifications for pushes.
          runtimeInputs = [ (pythonFor pkgs) pkgs.git pkgs.xdg-utils pkgs.zenity pkgs.libnotify ];
          text = ''exec python3 ${self}/main.py "$@"'';
        };
      });

      apps = forAllSystems (pkgs: {
        default = {
          type = "app";
          program = "${self.packages.${pkgs.stdenv.hostPlatform.system}.default}/bin/gitesh";
        };
      });

      devShells = forAllSystems (pkgs: {
        default = pkgs.mkShell {
          packages = [
            (pythonFor pkgs)
            pkgs.git
            pkgs.xdg-utils
            pkgs.zenity
            pkgs.libnotify
            # Linting and type checking (utils/check2.sh)
            pkgs.ruff
            pkgs.mypy
            pkgs.pyright
          ];
        };
      });
    };
}
