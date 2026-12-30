"""Read gonk's config file, which the user writes by hand.

ADR 0004 explains the format.
"""

import tomllib
from dataclasses import dataclass, field

from gonk.audio import AudioFormat
from gonk.convert import DEFAULT_CONVERSION, Conversion
from gonk.device import MAX_AAC_KBPS, MIN_AAC_KBPS
from gonk.errors import GonkError
from gonk.folders import gonk_folder
from gonk.mapping import MappingError, TagMapping

Section = dict[str, object]

FORMATS = {"aac": AudioFormat.AAC, "alac": AudioFormat.ALAC}


class ConfigError(GonkError):
    """The config file has a mistake."""


@dataclass(frozen=True)
class Config:
    """The user's settings. `scripts` has the mapping's scripts by iPod field."""

    scripts: dict[str, str] = field(default_factory=dict)
    conversion: Conversion = DEFAULT_CONVERSION


def read_config() -> Config:
    """Return the settings in the config file, or the defaults if there is no file.

    Raises `ConfigError` if the file has a mistake, even in a script that --map would replace.
    """
    path = gonk_folder("XDG_CONFIG_HOME", ".config") / "config.toml"
    try:
        file = tomllib.loads(path.read_text(encoding="utf-8"))
        for name in file:
            if name not in ("mapping", "conversion"):
                raise ConfigError(
                    f"Unknown setting '{name}'. Settings go under [mapping] or [conversion]"
                )
        return Config(
            _read_scripts(_read_section(file, "mapping")),
            _read_conversion(_read_section(file, "conversion")),
        )
    except FileNotFoundError:
        return Config()
    except (ConfigError, MappingError, ValueError) as error:
        raise ConfigError(f"{path}: {error}") from error


def _read_section(file: Section, name: str) -> Section:
    """Return a section of the file, which is empty if it isn't there."""
    section = file.get(name, {})
    if not isinstance(section, dict):
        raise ConfigError(f"{name} should be a section, written as [{name}]")
    return section


def _read_scripts(section: Section) -> dict[str, str]:
    """Return the scripts under [mapping]."""
    scripts = {}
    for name, script in section.items():
        if not isinstance(script, str):
            raise ConfigError(f"The script for {name} should be text in quotes")
        scripts[name] = script
    # This finds mistakes here, where the message can name the file.
    TagMapping(scripts)
    return scripts


def _read_conversion(section: Section) -> Conversion:
    """Return the settings under [conversion]."""
    for name in section:
        if name not in ("format", "bitrate"):
            raise ConfigError(f"Unknown setting '{name}' under [conversion]")
    audio_format = section.get("format", "aac")
    if not isinstance(audio_format, str) or audio_format not in FORMATS:
        raise ConfigError('format should be "aac", or "alac" for Apple Lossless')
    bitrate = section.get("bitrate", DEFAULT_CONVERSION.bitrate_kbps)
    # isinstance would accept true and false, which are numbers in Python.
    if type(bitrate) is not int or not MIN_AAC_KBPS <= bitrate <= MAX_AAC_KBPS:
        raise ConfigError(f"bitrate should be a number from {MIN_AAC_KBPS} to {MAX_AAC_KBPS}")
    return Conversion(FORMATS[audio_format], bitrate)
