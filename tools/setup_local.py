"""Create missing local configuration files without replacing existing values."""
from pathlib import Path
import secrets
import shutil

ROOT = Path(__file__).resolve().parents[1]


def main():
    instance = ROOT / "instance"
    instance.mkdir(exist_ok=True)
    configuration = instance / "deci.ini"
    if not configuration.exists():
        shutil.copyfile(ROOT / "config.example.ini", configuration)
        print("Created instance/deci.ini; configure MySQL before use.")
    environment = ROOT / ".env"
    if not environment.exists():
        with environment.open("x", encoding="utf-8") as stream:
            stream.write("DECI_ENV=development\nDECI_SECRET_KEY=" + secrets.token_urlsafe(48) + "\n")
        print("Created .env with a unique local session secret.")
    else:
        content = environment.read_text(encoding="utf-8-sig")
        if "DECI_SECRET_KEY=" not in content:
            with environment.open("a", encoding="utf-8") as stream:
                stream.write("\nDECI_ENV=development\nDECI_SECRET_KEY=" + secrets.token_urlsafe(48) + "\n")
    print("Configuration ready. Existing files were preserved.")


if __name__ == "__main__":
    main()
