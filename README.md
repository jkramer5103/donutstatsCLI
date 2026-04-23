# dstats

`dstats` is a small Python CLI for DonutSMP player stats.

It pulls data from the official DonutSMP API and shows:

- a clean terminal summary
- formatted money, shard, combat, and playtime stats
- a pixel-style ANSI render of the player's Minecraft skin
- online status when the API lookup endpoint has it

## Install

```bash
uv tool install git+https://github.com/jkramer5103/donutstatsCLI.git
```

## First Run

```bash
dstats --configure-key YOUR_DONUTSMP_API_KEY
dstats Drdonutt
```

## Usage

```bash
dstats <player>
```

Optional flags:

- `--api-key` to override the saved key for one run
- `--where` to print the config file path

## Development

```bash
uv sync
uv run dstats Drdonutt
```
