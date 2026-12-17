"""Create missing local configuration files without replacing existing values."""
import configparser
import os
from pathlib import Path
import secrets

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]


def main():
    instance = ROOT / "instance"
    instance.mkdir(exist_ok=True)
    configuration = instance / "deci.ini"
    environment = ROOT / ".env"
    external = {**dotenv_values(environment), **os.environ}
    settings = configparser.ConfigParser(interpolation=None)
    creating = not configuration.exists()
    settings.read(ROOT / "config.example.ini" if creating else configuration, encoding="utf-8-sig")
    if not settings.has_section("MAIN"):
        settings.add_section("MAIN")
    main_settings = settings["MAIN"]
    if creating:
        main_settings["env"] = "development"
        main_settings["secret_key"] = secrets.token_urlsafe(48)
        with configuration.open("x", encoding="utf-8") as stream:
            settings.write(stream)
        print("Created instance/deci.ini. Configure MySQL before use.")
    elif not main_settings.get("secret_key") and not external.get("DECI_SECRET_KEY"):
        with environment.open("a", encoding="utf-8") as stream:
            if not main_settings.get("env") and not external.get("DECI_ENV"):
                stream.write("\nDECI_ENV=development")
            stream.write("\nDECI_SECRET_KEY=" + secrets.token_urlsafe(48) + "\n")
    print("Configuration ready. Existing files were preserved.")


if __name__ == "__main__":
    main()
