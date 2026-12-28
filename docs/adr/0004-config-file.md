# ADR 0004: Keep settings in a TOML file

- **Status:** accepted
- **Date:** 2026-12-27

## Context
Mapping scripts are long, and the same ones are needed every time. The user writes them by hand, so the file has to be easy to read and edit. gonk only has to read it.

## Options considered
1. **TOML.** Has comments, and Python can read it without another package. A field name with a space needs quotes.
2. **JSON.** Python can read and write it, but it has no comments, and one extra comma breaks the file.
3. **YAML**, as beets uses. Has comments, but needs another package. Scripts often have to be quoted, because `[`, `%` and `: ` mean something in YAML.

## Decision
Read `config.toml` from `~/.config/gonk`, or from `$XDG_CONFIG_HOME/gonk`. Scripts go in a `[mapping]` section, so other settings can get sections of their own.

`--map` replaces the file's script for one field. Anything gonk doesn't know is an error, because a typo that is ignored would put wrong tags on an iPod.

## Consequences
- A mistake in the file stops `gonk preview` and `gonk add`, even if `--map` replaces that script. Commands without a mapping, such as `gonk restore`, don't read the file.
- Changing the file from gonk would need another package. Keeping the user's comments would need one made for that.
