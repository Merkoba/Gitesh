{
  description = "Gitesh - a mouse-driven git overview for multiple repositories";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";

  outputs = { self, nixpkgs }:
    let
      systems = [ "x86_64-linux" "aarch64-linux" ];
      forAllSystems = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
      runtimePackages = ps: [ ps.tkinter ps.platformdirs ps.pygments ps.pillow ps.markdown-it-py ];
      pythonFor = pkgs: pkgs.python3.withPackages runtimePackages;

      # The dev shell's Python also has pytest (utils/test.sh).
      pythonDevFor = pkgs: pkgs.python3.withPackages (ps: runtimePackages ps ++ [ ps.pytest ]);
    in
    {
      packages = forAllSystems (pkgs:
        let
          launcher = pkgs.writeShellApplication {
            name = "gitesh";
            # zenity is optional: it gives a native folder picker in the "Add repo" wizard.
            # libnotify (notify-send) is optional: desktop notifications for pushes.
            # Python is invoked by absolute path below so it doesn't shadow the user's
            # python3 in terminals or editors launched from Gitesh.
            runtimeInputs = [ pkgs.git pkgs.xdg-utils pkgs.zenity pkgs.libnotify ];
            text = ''exec ${pythonFor pkgs}/bin/python3 ${self}/main.py "$@"'';
          };

          # Menu entry for app launchers (rofi, GNOME, KDE, ...).
          # StartupWMClass matches Tk's WM_CLASS class (APP_ID "gitesh" capitalized by Tk).
          desktopItem = pkgs.makeDesktopItem {
            name = "gitesh";
            desktopName = "Gitesh";
            genericName = "Git Overview";
            comment = "A mouse-driven git overview for multiple repositories";
            exec = "gitesh";
            # Absolute path: the icon isn't a standard theme size, and every launcher accepts a path.
            icon = "${self}/gitesh/assets/icon.png";
            categories = [ "Development" "RevisionControl" ];
            startupWMClass = "Gitesh";
          };
        in
        {
          default = pkgs.symlinkJoin {
            name = "gitesh";
            paths = [ launcher desktopItem ];
            meta.mainProgram = "gitesh";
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
            (pythonDevFor pkgs)
            pkgs.git
            pkgs.xdg-utils
            pkgs.zenity
            pkgs.libnotify
            # Linting and type checking (utils/check2.sh), tests run with pytest (utils/test.sh)
            pkgs.ruff
            pkgs.mypy
            pkgs.pyright
          ];
        };
      });
    };
}
