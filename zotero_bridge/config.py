from __future__ import annotations

import json
import os
import platform
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def default_config_file() -> Path:
    return Path.home() / ".config" / "zotero-bridge" / "config.json"


def _default_cache_dir() -> Path:
    if platform.system() == "Windows":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return base / "zotero-bridge"
    xdg = os.environ.get("XDG_CACHE_HOME")
    if xdg:
        return Path(xdg).expanduser() / "zotero-bridge"
    return Path.home() / ".cache" / "zotero-bridge"


def _load_file_config() -> dict[str, Any]:
    cfg_path = Path(os.environ.get("ZOTERO_BRIDGE_CONFIG", default_config_file())).expanduser()
    if cfg_path.exists():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


@dataclass(frozen=True)
class BridgeConfig:
    zotero_dir: Path
    obsidian_vault: Path | None
    bib_path: Path | None
    caj2pdf_dir: Path | None
    cache_dir: Path
    core_journals_path: Path | None = None

    @property
    def zotero_db(self) -> Path:
        return self.zotero_dir / "zotero.sqlite"

    @property
    def fulltext_db(self) -> Path:
        return self.zotero_dir / "fulltext.sqlite"

    @property
    def zotero_storage(self) -> Path:
        return self.zotero_dir / "storage"

    @property
    def literatures_dir(self) -> Path:
        if self.obsidian_vault is None:
            return Path("__no_obsidian_vault__")
        return self.obsidian_vault / "literatures"

    @property
    def snapshot_dir(self) -> Path:
        return self.cache_dir / "db_snapshot"

    @property
    def pages_cache_dir(self) -> Path:
        return self.cache_dir / "pages"

    @property
    def markdown_cache_dir(self) -> Path:
        return self.cache_dir / "markdown"

    @property
    def caj_work_dir(self) -> Path:
        return self.cache_dir / "caj_pdf"

    def ensure_cache_dirs(self) -> None:
        for d in (
            self.cache_dir,
            self.snapshot_dir,
            self.pages_cache_dir,
            self.markdown_cache_dir,
            self.caj_work_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)


def _resolve_opt_path(env_key: str, file_cfg: dict[str, Any], cfg_key: str, fallback: Path | None) -> Path | None:
    raw = os.environ.get(env_key)
    if raw is None:
        raw = file_cfg.get(cfg_key)
    if raw is None:
        return fallback
    raw_s = str(raw).strip()
    if not raw_s:
        return None
    return Path(raw_s).expanduser()


def load_config() -> BridgeConfig:
    home = Path.home()
    fcfg = _load_file_config()

    zotero_dir = _resolve_opt_path("ZOTERO_BRIDGE_ZOTERO_DIR", fcfg, "zotero_dir", home / "Zotero")
    assert zotero_dir is not None

    obs_default = home / "obsidian_vault" if (home / "obsidian_vault").exists() else None
    obsidian_vault = _resolve_opt_path("ZOTERO_BRIDGE_OBSIDIAN_VAULT", fcfg, "obsidian_vault", obs_default)

    bib_default = (obsidian_vault / "zotero_library.bib") if obsidian_vault else (zotero_dir / "zotero_library.bib")
    if bib_default and not bib_default.exists():
        bib_default = None
    bib_path = _resolve_opt_path("ZOTERO_BRIDGE_BIB_PATH", fcfg, "bib_path", bib_default)

    caj_default = home / "caj2pdf-easy" if (home / "caj2pdf-easy").exists() else None
    caj2pdf_dir = _resolve_opt_path("ZOTERO_BRIDGE_CAJ2PDF_DIR", fcfg, "caj2pdf_dir", caj_default)

    cache_dir = _resolve_opt_path("ZOTERO_BRIDGE_CACHE_DIR", fcfg, "cache_dir", _default_cache_dir())
    assert cache_dir is not None

    journals_default = Path.home() / ".config" / "zotero-bridge" / "core_journals.json"
    core_journals_path = _resolve_opt_path(
        "ZOTERO_BRIDGE_CORE_JOURNALS",
        fcfg,
        "core_journals_path",
        journals_default if journals_default.exists() else None,
    )

    cfg = BridgeConfig(
        zotero_dir=zotero_dir,
        obsidian_vault=obsidian_vault,
        bib_path=bib_path,
        caj2pdf_dir=caj2pdf_dir,
        cache_dir=cache_dir,
        core_journals_path=core_journals_path,
    )
    cfg.ensure_cache_dirs()
    return cfg
