"""Read gonk's config file, which the user writes by hand.

ADR 0004 explains the format.
"""

import tomllib

from gonk.errors import GonkError
from gonk.folders import gonk_folder
from gonk.mapping import MappingError, TagMapping


class ConfigError(GonkError):
    """The config file has a mistake."""


def read_scripts() -> dict[str, str]:
    """Return the config file's scripts by iPod field, or nothing if there is no file.

    Raises `ConfigError` if the file has a mistake, even in a script that --map would replace.
    """
    path = gonk_folder("XDG_CONFIG_HOME", ".config") / "config.toml"
    try:
        config = tomllib.loads(path.read_text(encoding="utf-8"))
        scripts = _scripts(config)
        # This finds mistakes here, where the message can name the file.
        TagMapping(scripts)
    except FileNotFoundError:
        return {}
    except (ConfigError, MappingError, ValueError) as error:
        raise ConfigError(f"{path}: {error}") from error
    return scripts


def _scripts(config: dict[str, object]) -> dict[str, str]:
    """Return the scripts under [mapping]. Raises `ConfigError` for anything unexpected."""
    for name in config:
        if name != "mapping":
            raise ConfigError(f"Unknown setting '{name}'. Scripts go under [mapping]")
    mapping = config.get("mapping", {})
    if not isinstance(mapping, dict):
        raise ConfigError("mapping should be a section, written as [mapping]")
    for field, script in mapping.items():
        if not isinstance(script, str):
            raise ConfigError(f"The script for {field} should be text in quotes")
    return mapping
