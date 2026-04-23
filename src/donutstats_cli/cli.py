from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx
import typer
from PIL import Image
from rich import box
from rich.align import Align
from rich.columns import Columns
from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

API_BASE_URL = "https://api.donutsmp.net"
HEAD_URL = "https://mc-heads.net/avatar/{username}/16"
CONFIG_PATH = Path.home() / ".config" / "dstats" / "config.json"
STAT_LABELS = {
    "money": "Money",
    "shards": "Shards",
    "kills": "Kills",
    "deaths": "Deaths",
    "playtime": "Playtime",
    "placed_blocks": "Placed Blocks",
    "broken_blocks": "Broken Blocks",
    "mobs_killed": "Mobs Killed",
    "money_spent_on_shop": "Shop Spend",
    "money_made_from_sell": "Sell Earnings",
}
MONEY_FIELDS = {"money", "money_spent_on_shop", "money_made_from_sell"}
COUNT_FIELDS = {"shards", "kills", "deaths", "placed_blocks", "broken_blocks", "mobs_killed"}

console = Console()


class DstatsError(RuntimeError):
    """Known application error."""


@dataclass(slots=True)
class PlayerProfile:
    username: str
    stats: dict[str, str]
    online: bool
    rank: str | None = None
    location: str | None = None


class DonutAPI:
    def __init__(self, api_key: str) -> None:
        self.client = httpx.Client(
            base_url=API_BASE_URL,
            headers={"Authorization": f"Bearer {api_key}", "User-Agent": "dstats/0.1.0"},
            timeout=15.0,
        )

    def close(self) -> None:
        self.client.close()

    def _get(self, path: str) -> dict[str, Any]:
        try:
            response = self.client.get(path)
        except httpx.HTTPError as exc:
            raise DstatsError(f"Network error while contacting DonutSMP API: {exc}") from exc

        try:
            payload = response.json()
        except ValueError as exc:
            raise DstatsError("DonutSMP API returned invalid JSON.") from exc

        if response.status_code == 401:
            message = payload.get("message", "Unauthorized request.")
            raise DstatsError(f"API key rejected: {message}")

        return payload

    def fetch_stats(self, username: str) -> dict[str, str]:
        payload = self._get(f"/v1/stats/{username}")
        if payload.get("status") != 200 or "result" not in payload:
            message = payload.get("message", "Player stats could not be loaded.")
            raise DstatsError(message)
        return payload["result"]

    def fetch_lookup(self, username: str) -> tuple[bool, str | None, str | None]:
        payload = self._get(f"/v1/lookup/{username}")
        if payload.get("status") == 200 and "result" in payload:
            result = payload["result"]
            return True, result.get("rank"), result.get("location")

        message = str(payload.get("message", ""))
        if "not currently online" in message.lower():
            return False, None, None

        return False, None, None


def load_config() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        return {}
    try:
        return json.loads(CONFIG_PATH.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def save_config(data: dict[str, Any]) -> None:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(data, indent=2) + "\n")


def resolve_api_key(explicit_key: str | None) -> str:
    if explicit_key:
        return explicit_key
    if env_key := os.getenv("DONUTSMP_API_KEY"):
        return env_key
    if config_key := load_config().get("api_key"):
        return str(config_key)
    raise DstatsError(
        "No API key configured. Run `dstats --configure-key <key>` or set DONUTSMP_API_KEY."
    )


def parse_decimal(value: str) -> Decimal | None:
    try:
        return Decimal(value)
    except (InvalidOperation, TypeError):
        return None


def format_number(value: str, style: str) -> str:
    number = parse_decimal(value)
    if number is None:
        return value

    if style == "money":
        return f"${number:,.2f}"
    if style == "count":
        return f"{int(number):,}"
    if style == "playtime":
        total_seconds = int(number / Decimal(1000))
        days, rem = divmod(total_seconds, 86400)
        hours, rem = divmod(rem, 3600)
        minutes, _ = divmod(rem, 60)
        parts: list[str] = []
        if days:
            parts.append(f"{days}d")
        if hours or days:
            parts.append(f"{hours}h")
        parts.append(f"{minutes}m")
        return " ".join(parts)
    return value


def clean_username(username: str) -> str:
    cleaned = username.strip()
    if not re.fullmatch(r"[A-Za-z0-9_]{1,16}", cleaned):
        raise DstatsError("Minecraft usernames must be 1-16 characters using letters, numbers, or underscores.")
    return cleaned


def fetch_avatar(username: str) -> bytes | None:
    try:
        response = httpx.get(
            HEAD_URL.format(username=username),
            timeout=15.0,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0"},
        )
        response.raise_for_status()
        return response.content
    except httpx.HTTPError:
        return None


def render_avatar(username: str) -> Panel:
    content = fetch_avatar(username)
    if not content:
        return Panel.fit(Text("skin unavailable", style="dim"), title="Skin", border_style="yellow")

    image = Image.open(BytesIO(content)).convert("RGBA")
    blocks = Text()

    for y in range(0, image.height, 2):
        for x in range(image.width):
            top = image.getpixel((x, y))
            bottom = image.getpixel((x, min(y + 1, image.height - 1)))

            top_visible = top[3] > 0
            bottom_visible = bottom[3] > 0

            if top_visible and bottom_visible:
                blocks.append("▀", style=f"#{top[0]:02x}{top[1]:02x}{top[2]:02x} on #{bottom[0]:02x}{bottom[1]:02x}{bottom[2]:02x}")
            elif top_visible:
                blocks.append("▀", style=f"#{top[0]:02x}{top[1]:02x}{top[2]:02x}")
            elif bottom_visible:
                blocks.append("▄", style=f"#{bottom[0]:02x}{bottom[1]:02x}{bottom[2]:02x}")
            else:
                blocks.append(" ")
        blocks.append("\n")

    return Panel.fit(Align.center(blocks), title="Skin", border_style="magenta", box=box.ROUNDED)


def build_stats_table(stats: dict[str, str]) -> Table:
    table = Table(box=box.SIMPLE_HEAVY, expand=True, show_header=False, pad_edge=False)
    table.add_column("Stat", style="bold cyan", ratio=1)
    table.add_column("Value", justify="right", style="bold white", ratio=1)

    for key, label in STAT_LABELS.items():
        value = stats.get(key, "N/A")
        if key in MONEY_FIELDS:
            display = format_number(value, "money")
        elif key == "playtime":
            display = format_number(value, "playtime")
        elif key in COUNT_FIELDS:
            display = format_number(value, "count")
        else:
            display = value
        table.add_row(label, display)

    return table


def build_summary(profile: PlayerProfile) -> Panel:
    kd_ratio = "N/A"
    kills = parse_decimal(profile.stats.get("kills", "0"))
    deaths = parse_decimal(profile.stats.get("deaths", "0"))
    if kills is not None and deaths is not None:
        kd_ratio = f"{(kills / deaths):.2f}" if deaths != 0 else "Perfect"

    lines = [
        Text(profile.username, style="bold bright_white"),
        Text(f"Status: {'ONLINE' if profile.online else 'OFFLINE'}", style="green" if profile.online else "red"),
        Text(f"K/D: {kd_ratio}", style="bold yellow"),
    ]
    if profile.rank:
        lines.append(Text(f"Rank: {profile.rank}", style="bright_cyan"))
    if profile.location:
        lines.append(Text(f"Location: {profile.location}", style="bright_cyan"))

    return Panel.fit(Group(*lines), title="Profile", border_style="cyan", box=box.ROUNDED)


def render_profile(profile: PlayerProfile) -> None:
    header = Text("DONUT SMP STATS", style="bold bright_magenta")
    console.print(Align.center(header))
    console.print()

    top = Columns([render_avatar(profile.username), build_summary(profile)], expand=False, equal=True)
    console.print(top)
    console.print()
    console.print(Panel(build_stats_table(profile.stats), title="Stats", border_style="blue", box=box.ROUNDED))


def show_player(username: str, api_key: str | None) -> None:
    resolved_username = clean_username(username)
    client = DonutAPI(resolve_api_key(api_key))
    try:
        stats = client.fetch_stats(resolved_username)
        online, rank, location = client.fetch_lookup(resolved_username)
    finally:
        client.close()

    render_profile(
        PlayerProfile(
            username=resolved_username,
            stats=stats,
            online=online,
            rank=rank,
            location=location,
        )
    )


def main_command(
    player: str | None = typer.Argument(None, help="Minecraft username to inspect."),
    api_key: str | None = typer.Option(None, "--api-key", help="Override the configured DonutSMP API key."),
    configure_key: str | None = typer.Option(
        None,
        "--configure-key",
        help="Persist a DonutSMP API key to the local dstats config.",
    ),
    where: bool = typer.Option(False, "--where", help="Show the config path and exit."),
) -> None:
    if where:
        console.print(CONFIG_PATH)
        return
    if configure_key:
        save_config({"api_key": configure_key.strip()})
        console.print(f"Saved API key to [bold]{CONFIG_PATH}[/bold]")
        return
    if not player:
        raise typer.BadParameter("Provide a player name or use `--configure-key <key>`.")
    try:
        show_player(player, api_key)
    except DstatsError as exc:
        console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(1) from exc


def main() -> None:
    typer.run(main_command)


if __name__ == "__main__":
    main()
