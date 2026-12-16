"""One-shot setup: install dependencies, Playwright browsers, and create config files."""
import shutil
from pathlib import Path
import subprocess
import sys

from core.storage.paths import get_config_dir

ROOT = Path(__file__).resolve().parent


def create_default_configs() -> None:
    """Copy *.example.json -> *.json so the app runs without manual config editing."""
    template_dir = ROOT / "config"
    cfg_dir = get_config_dir(create=True)
    for example in sorted(template_dir.glob("*.example.json")):
        target = cfg_dir / (example.name.replace(".example.json", ".json"))
        if not target.exists():
            shutil.copyfile(example, target)
            print(f"  created {target.name}")


def main() -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    print("Installing requirements...")
    subprocess.run([sys.executable, "-m", "pip", "install",
                    "-r", str(ROOT / "requirements.txt")], check=True)

    print("Installing Playwright Chromium browser...")
    try:
        subprocess.run([sys.executable, "-m", "playwright", "install", "chromium"], check=False)
    except Exception as e:
        print(f"  Note: Playwright browser install deferred ({e}).")

    print("Creating default config files...")
    create_default_configs()

    print(f"\nSetup complete! Add your Gemini API key in Sonu AI Settings or {get_config_dir() / 'api_keys.json'}.")
    print("   python main.py")


if __name__ == "__main__":
    main()
