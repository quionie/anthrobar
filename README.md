# anthrobar

A small CLI for checking how many tokens your Anthropic API key has used and roughly what it cost. Runs locally, keeps your key in the OS keyring, and talks to nothing except Anthropic's API.

```
$ anthrobar
╭──────── Today's usage ────────╮
│      Input tokens    124,500  │
│     Output tokens     38,220  │
│      Total tokens    162,720  │
│    Estimated cost      $0.94  │
╰───────────────────────────────╯
```

## Install

Needs Python 3.11+.

```
pip install .
```

This puts an `anthrobar` command on your PATH.

## Usage

```
anthrobar setup      store your API key
anthrobar            today's usage (same as `status`)
anthrobar status
anthrobar history    last 7 days
anthrobar reset      delete the stored key
```

## You need an admin key

Anthropic only exposes usage and cost through its Admin API, which requires an
admin key (`sk-ant-admin...`), not a regular one. A normal key can send messages
but can't read organization usage, so `status` and `history` will come back with
a permission error if you use one. Create an admin key in the Anthropic Console
under Settings.

## How the key is stored

- On your machine only. There's no server and no telemetry.
- In the OS keyring when one exists: Keychain on macOS, Credential Locker on
  Windows, Secret Service on Linux.
- If no keyring is available it falls back to a `chmod 600` file at
  `~/.config/anthrobar/credentials`, and tells you it did.
- Sent over HTTPS to `api.anthropic.com` and nowhere else. It's never logged;
  only a masked version (`sk-ant-…a1b2`) is printed.
- `anthrobar reset` wipes it whenever you want.

If you'd rather not store anything, set `ANTHROPIC_API_KEY` in your environment
and anthrobar will use it without touching disk.

## Costs are estimates

Cost figures come from a price table in `anthrobar/utils.py`. They can drift from
Anthropic's real pricing, so treat the Console as the source of truth and update
the table when prices change.

## Layout

```
anthrobar/
  cli.py       commands and output
  core.py      logic
  storage.py   key storage
  api.py       the only file that touches the network
  utils.py     pricing, formatting, validation
```

## Development

```
pip install -e ".[dev]"
pytest
```

CI runs the tests on 3.11 and 3.12 and greps the tree for anything shaped like a
committed key.

## License

MIT.
