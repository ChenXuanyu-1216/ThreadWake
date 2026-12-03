"""Double-click to open Threadwake's PR reviews page. The 1.x Tk workbench now lives in the app."""
from threadwake.web.server import main


if __name__ == "__main__":
    main(["--page", "reviews"])
