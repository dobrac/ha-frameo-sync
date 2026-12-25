"""Validate release metadata and the Home Assistant links before publishing."""
from pathlib import Path
import hashlib
import re
from urllib.parse import quote
import yaml

root = Path(__file__).resolve().parents[1]
repo = yaml.safe_load((root / "repository.yaml").read_text())
app = root / "synology_frameo"
config = yaml.safe_load((app / "config.yaml").read_text())
translations = yaml.safe_load((app / "translations/en.yaml").read_text())
action = yaml.safe_load((root / "automation.yaml").read_text())["actions"][0]
url = repo["url"]
version = config["version"]
assert re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version)
assert url == "https://github.com/dobrac/ha-frameo-sync" == config["url"]
assert config["image"] == url.replace("https://github.com/", "ghcr.io/")
assert sorted(config["arch"]) == ["aarch64", "amd64"]
assert config["slug"] == app.name
assert config["schema"].keys() == translations["configuration"].keys()
assert config["options"]["mode"] == config["options"]["google_mode"] == "preview"
assert set(config["options"]) == {"mode","google_mode","interval_minutes","batch_size","delete_grace_minutes"}
slug = hashlib.sha1(url.lower().encode()).hexdigest()[:8] + "_" + config["slug"]
assert action["data"]["app"] == slug and action["data"]["input"] == {"command": "sync"}
readme = (root / "README.md").read_text()
assert "supervisor_add_addon_repository/?repository_url=" + quote(url, safe="") in readme
assert "supervisor_app/?app=" + slug in readme
assert (root / "LICENSE").read_bytes() == (app / "LICENSE").read_bytes()
print(f"version={version}")
