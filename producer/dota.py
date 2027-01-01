"""Dota 2's own game data, read on this PC.

Dota can report what is happening in your match to a program on the same PC
(Valve calls it Game State Integration). It only ever tells a player about
their own game: your kills, deaths and assists, your hero, your gold and
buyback, whether the match is on, who won, and when Roshan dies or the Aegis
is picked up. Nothing about the other players that you couldn't see yourself.

What this does with it:

- an automatic win/loss record, and a K/D/A counter, for the widgets you made for them
- a buyback line: ready, on cooldown, or how much gold you are short
- Roshan and Aegis timers, started the moment the game reports them
- named events ("a match started", "you died") that other parts can listen for

Game data is data, never a command. It can fill in the widgets made for it and
put up its timers, and nothing else. Setting it up means one small file in
Dota's folder and one launch option in Steam; see the README.
"""

from __future__ import annotations

import hmac
import logging
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any, Callable

from .autonomy import Autonomy
from .config import Config
from .core import Core
from .events import Events
from .state import ActionError

log = logging.getLogger("producer.dota")

CFG_NAME = "gamestate_integration_producer.cfg"
CFG_FOLDER = Path("steamapps") / "common" / "dota 2 beta" / "game" / "dota" / "cfg"
LAUNCH_OPTION = "-gamestateintegration"
STALE_SECONDS = 45              # no data for this long means Dota is closed or not set up
ROSHAN_EARLIEST, ROSHAN_LATEST = 8 * 60, 11 * 60
AEGIS_SECONDS = 5 * 60
MULTI_KILL_WINDOW = 18.0     # seconds between kills for them to count as one multi-kill, as in Dota
CLIP_AFTER = 6.0             # wait this long after the last kill, then save the clip
TURBO_HINT = ("turbo",)
REMEMBER_MATCHES = 30

PHASES = {
    "DOTA_GAMERULES_STATE_WAIT_FOR_PLAYERS_TO_LOAD": "loading",
    "DOTA_GAMERULES_STATE_HERO_SELECTION": "picking",
    "DOTA_GAMERULES_STATE_STRATEGY_TIME": "strategy",
    "DOTA_GAMERULES_STATE_TEAM_SHOWCASE": "strategy",
    "DOTA_GAMERULES_STATE_PRE_GAME": "playing",
    "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS": "playing",
    "DOTA_GAMERULES_STATE_POST_GAME": "post_game",
}


def config_file(port: int, token: str) -> str:
    """The small file Dota reads to know where to send its data."""
    return f'''"Producer"
{{
    "uri"           "http://127.0.0.1:{port}/gsi/dota"
    "timeout"       "5.0"
    "buffer"        "0.2"
    "throttle"      "0.5"
    "heartbeat"     "15.0"
    "auth"
    {{
        "token"     "{token}"
    }}
    "data"
    {{
        "provider"  "1"
        "map"       "1"
        "player"    "1"
        "hero"      "1"
        "events"    "1"
    }}
}}
'''


def find_steam_libraries() -> list[Path]:
    """Every folder Steam keeps games in, as far as can be found. Looks; changes nothing."""
    roots: list[Path] = []
    try:
        import winreg

        for hive, key in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
                          (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam")):
            try:
                with winreg.OpenKey(hive, key) as opened:
                    for name in ("SteamPath", "InstallPath"):
                        try:
                            roots.append(Path(winreg.QueryValueEx(opened, name)[0]))
                        except OSError:
                            pass
            except OSError:
                pass
    except ImportError:
        pass
    for drive in "CDEFGH":
        for guess in (r"Program Files (x86)\Steam", r"Program Files\Steam", "Steam", "SteamLibrary", r"Games\Steam", r"Games\SteamLibrary"):
            roots.append(Path(f"{drive}:\\") / guess)
    found: list[Path] = []
    for root in roots:
        try:
            listing = root / "steamapps" / "libraryfolders.vdf"
            if listing.is_file():
                for match in re.finditer(r'"path"\s+"([^"]+)"', listing.read_text(encoding="utf-8", errors="replace")):
                    found.append(Path(match.group(1).replace("\\\\", "\\")))
            found.append(root)
        except OSError:
            continue
    return list(dict.fromkeys(found))


def find_dota_cfg(libraries: list[Path] | None = None) -> Path | None:
    """Dota's settings folder, if Dota is installed where Steam says it keeps games."""
    for library in libraries if libraries is not None else find_steam_libraries():
        try:
            if (library / CFG_FOLDER).is_dir():
                return library / CFG_FOLDER
        except OSError:
            continue
    return None


class Dota:
    def __init__(self, core: Core, config: Config, events: Events, autonomy: Autonomy | None = None,
                 port: int = 4747, now: Callable[[], float] = time.time) -> None:
        self.core = core
        self.config = config
        self.events = events
        self.autonomy = autonomy
        self.port = port
        self.now = now
        self.last_data = 0.0
        self.packets = 0
        self.phase = "menu"
        self.match: dict[str, Any] | None = None       # the match being played: id, team, hero, started
        self.kda = (0, 0, 0)
        self.paused = False
        self._seen_events: set[tuple] = set()
        self._buyback = ""
        self._timers: dict[str, float] = {}             # widget id -> when to take it down
        self._spree, self._last_kill, self._clip_timer = 0, 0.0, None
        self.alive = True
        if autonomy is not None:
            autonomy.register("dota.record", "Dota: keep my record", "Offer a win/loss record that fills itself in from Dota when a match starts.")
            autonomy.register("dota.clips", "Dota: clip big moments", "Save a clip after a triple kill or better, or when the Aegis is stolen. "
                              "It saves a file and nothing else. (The one thing game data may do besides change what's displayed; you asked for it.)",
                              start_at="tell")
            autonomy.register("dota.timers", "Dota: Roshan and Aegis timers", "Put up a timer when Roshan dies or the Aegis is picked up, and take it down afterwards.")

    # ---- setting up ------------------------------------------------------------

    def token(self) -> str:
        if not self.config["dota_token"]:
            self.config.set("dota_token", secrets.token_urlsafe(24))
        return str(self.config["dota_token"])

    def allowed(self, payload: Any) -> bool:
        """Only Dota itself, on this PC, carrying the token from the file Producer wrote."""
        token = ((payload.get("auth") or {}).get("token") if isinstance(payload, dict) else None) or ""
        return bool(self.config["dota_token"]) and hmac.compare_digest(str(token), str(self.config["dota_token"]))

    def set_up(self, folder: str | None = None) -> str:
        """Write the one small file Dota needs. Only the control panel calls this."""
        cfg = Path(folder) if folder else find_dota_cfg()
        if folder:
            cfg = next((p for p in (cfg, cfg / CFG_FOLDER, cfg / "game" / "dota" / "cfg") if p.is_dir() and p.name == "cfg"), None)
        if cfg is None or not cfg.is_dir():
            raise ActionError("I couldn't find Dota 2. In Steam, right-click Dota 2 → Manage → Browse local files, "
                              "copy that folder's address from the top of the window, and paste it into the box.")
        target = cfg / "gamestate_integration"
        try:
            target.mkdir(exist_ok=True)
            (target / CFG_NAME).write_text(config_file(self.port, self.token()), encoding="utf-8")
        except OSError as err:
            raise ActionError(f"Windows wouldn't let me write the file: {err.strerror or err}.") from None
        self.config.set("dota_cfg", str(target / CFG_NAME))
        return ("Wrote Dota's settings file. One step left, in Steam: right-click Dota 2 → Properties → General → "
                f"Launch Options, type {LAUNCH_OPTION} and close the window. Then restart Dota.")

    def remove(self) -> str:
        path = self.config["dota_cfg"]
        try:
            if path and Path(path).name == CFG_NAME:       # only ever the file Producer wrote
                Path(path).unlink(missing_ok=True)
        except OSError:
            pass
        self.config.set("dota_cfg", None)
        return "Removed Producer's file from Dota's folder."

    def receiving(self) -> bool:
        return self.now() - self.last_data < STALE_SECONDS

    # ---- reading what Dota sends -------------------------------------------------

    def accept(self, data: dict[str, Any]) -> bool:
        """One report from Dota. Returns True if anything on screen changed."""
        self.last_data = self.now()
        if isinstance(data.get("hero"), dict) and isinstance(data["hero"].get("alive"), bool):
            self.alive = data["hero"]["alive"]
        self.packets += 1
        game, player, hero = (data.get(k) if isinstance(data.get(k), dict) else {} for k in ("map", "player", "hero"))
        changed = self._phase(game)
        mine = self._is_my_match(game, player)
        match_id = str(game.get("matchid") or "")
        winner = str(game.get("win_team") or "none").lower()

        if mine and hero.get("name") and winner == "none" and (not self.match or self.match["id"] != match_id):
            changed |= self._match_started(match_id, player, hero, game)
        if self.match and mine and self.match["id"] == match_id:
            self.match["team"] = str(player.get("team_name") or self.match["team"]).lower()
            changed |= self._kda(player)
            changed |= self._buyback_line(player, hero)
            changed |= self._paused(bool(game.get("paused")))
            changed |= self._events(data.get("events"), game)
            if winner in ("radiant", "dire"):
                changed |= self._match_ended(winner)
        elif self.match and (not game or self.phase in ("menu", "post_game")):
            changed |= self._match_left()
        changed |= self._tidy_timers()
        return changed

    def _is_my_match(self, game: dict, player: dict) -> bool:
        return (str(game.get("matchid") or "0") not in ("0", "")
                and player.get("activity") == "playing"
                and str(player.get("team_name") or "").lower() in ("radiant", "dire")   # not watching someone else's game
                and not game.get("customgamename"))                                    # not an arcade game or hero demo

    def _phase(self, game: dict) -> bool:
        phase = PHASES.get(str(game.get("game_state") or ""), "menu") if game else "menu"
        if phase == self.phase:
            return False
        before, self.phase = self.phase, phase
        self.events.announce("dota.phase", phase=phase, before=before)
        self._covers()
        return True

    def _covers(self) -> None:
        """Put up or take down the covers that follow the game: the draft cover while picking, the map cover in a match.

        This only changes what is displayed, which is what game data is allowed to do.
        """
        drafting = self.phase in ("picking", "strategy")
        in_match = self.phase in ("showcase", "pregame", "playing")
        for widget in self.core.store.widgets.values():
            if widget["kind"] == "cover" and widget.get("when") in ("dota_match", "dota_draft"):
                widget["visible"] = in_match if widget["when"] == "dota_match" else drafting

    def _match_started(self, match_id: str, player: dict, hero: dict, game: dict) -> bool:
        handled = list(self.config["dota_matches"] or [])
        self.match = {"id": match_id, "team": str(player.get("team_name")).lower(), "started": self.now(),
                      "hero": str(hero.get("name") or "").replace("npc_dota_hero_", "").replace("_", " "),
                      "counted": match_id in handled}
        self.kda, self._buyback, self.paused = (0, 0, 0), "", False
        self._seen_events.clear()
        self.events.announce("dota.match_started", match=match_id, hero=self.match["hero"])
        self.core.store.feed_numbers("dota.kda", [0, 0, 0])
        if self.autonomy is not None and not self.core.store.has_feed("dota.record"):
            self._offer_record()
        return True

    def _offer_record(self) -> None:
        import asyncio

        def add() -> str:
            self.core.store.apply({"type": "widget.create", "kind": "counter", "title": "Record", "items": ["W", "L"], "feed": "dota.record"})
            return "Added a win/loss record that fills itself in from Dota"

        try:
            asyncio.get_running_loop().create_task(self.autonomy.propose(
                "dota.record", "Keep a win/loss record on stream, filled in from Dota", "a Dota match just started", add))
        except RuntimeError:
            pass

    def _kda(self, player: dict) -> bool:
        try:
            kda = (int(player.get("kills") or 0), int(player.get("deaths") or 0), int(player.get("assists") or 0))
        except (TypeError, ValueError):
            return False
        if kda == self.kda:
            return False
        before, self.kda = self.kda, kda
        if kda[1] > before[1]:
            self.events.announce("dota.death", deaths=kda[1])
        if kda[0] > before[0]:
            self.events.announce("dota.kill", kills=kda[0], streak=player.get("kill_streak"))
            self._multi_kill(kda[0] - before[0])
        return self.core.store.feed_numbers("dota.kda", list(kda))

    def _buyback_line(self, player: dict, hero: dict) -> bool:
        cost, wait, gold = hero.get("buyback_cost"), hero.get("buyback_cooldown"), player.get("gold")
        if not all(isinstance(v, (int, float)) for v in (cost, wait, gold)):
            return False
        if wait > 0:
            line = f"BUYBACK in {int(wait) // 60}:{int(wait) % 60:02d}"
        elif gold >= cost:
            line = "BUYBACK READY"
        else:
            line = f"BUYBACK: need {int(cost - gold)} more gold"
        if line == self._buyback:
            return False
        self._buyback = line
        return self.core.store.feed_text("dota.buyback", line)

    def _paused(self, paused: bool) -> bool:
        if paused == self.paused:
            return False
        self.paused = paused
        for widget_id in list(self._timers):
            try:
                self.core.store.apply({"type": "timer.control", "id": widget_id, "op": "pause" if paused else "start"})
                self.core.store.drop_last_undo()
            except ActionError:
                pass
        self.events.announce("dota.paused" if paused else "dota.resumed")
        return bool(self._timers)

    def _events(self, reported: Any, game: dict) -> bool:
        changed = False
        for event in reported if isinstance(reported, list) else []:
            if not isinstance(event, dict):
                continue
            kind, at = str(event.get("event_type") or ""), event.get("game_time")
            key = (kind, at, event.get("player_id"))
            if key in self._seen_events:
                continue                                  # Dota repeats each one for a while
            self._seen_events.add(key)
            ago = 0.0
            if isinstance(at, (int, float)) and isinstance(game.get("game_time"), (int, float)):
                ago = max(0.0, float(game["game_time"]) - float(at))   # e.g. after reconnecting, it happened a while ago
            if kind == "roshan_killed":
                self.events.announce("dota.roshan_killed")
                changed |= self._timer("Roshan back", ROSHAN_EARLIEST - ago, ROSHAN_LATEST - ago, "Roshan was killed")
            elif kind == "aegis_picked_up":
                self.events.announce("dota.aegis", snatched=bool(event.get("snatched")))
                if event.get("snatched"):
                    self._clip("Aegis stolen", "the Aegis was stolen")
                changed |= self._timer("Aegis", AEGIS_SECONDS - ago, AEGIS_SECONDS - ago, "the Aegis was picked up")
        return changed

    @property
    def in_the_action(self) -> bool:
        """True while you are alive in a running match: not the moment for a suggestion to appear."""
        return self.phase == "playing" and self.alive and not self.paused and self.now() - self.last_data < STALE_SECONDS

    # ---- clips of big moments ------------------------------------------------------
    #
    # Kills that follow each other within Dota's own multi-kill window count together.
    # The clip is saved a few seconds after the last one, so a triple kill that becomes
    # a rampage is one clip, named for how it ended.

    def _multi_kill(self, kills: int) -> None:
        import asyncio

        now = self.now()
        self._spree = (self._spree if now - self._last_kill <= MULTI_KILL_WINDOW else 0) + kills
        self._last_kill = now
        if self._spree < 3:
            return
        if self._clip_timer:
            self._clip_timer.cancel()
        name = {3: "Triple kill", 4: "Ultra kill"}.get(self._spree, "Rampage")
        try:
            self._clip_timer = asyncio.get_running_loop().call_later(CLIP_AFTER, self._clip, name, f"you got a {name.lower()}")
        except RuntimeError:
            pass

    def _clip(self, note: str, because: str) -> None:
        import asyncio

        self._clip_timer = None
        if self.autonomy is None:
            return

        async def save() -> str:
            try:
                return await self.core.execute({"type": "obs.clip", "note": note}, automatic=True)
            except ActionError as err:
                return f"Couldn't clip the {note.lower()} ({str(err).rstrip('.')})"

        try:
            asyncio.get_running_loop().create_task(self.autonomy.propose("dota.clips", f"Save a clip of that ({note.lower()})", because, save))
        except RuntimeError:
            pass

    def _timer(self, title: str, seconds: float, keep_for: float, because: str) -> bool:
        if self.autonomy is None or seconds < 5:
            return False
        import asyncio

        started = self.now()

        def add() -> str:
            left = seconds - (self.now() - started)       # if you said yes a little later, it is still right
            if left < 5:
                return f"Too late for a “{title}” timer"
            for old in [i for i, w in self.core.store.widgets.items() if w.get("auto") == "dota" and w["title"] == title]:
                self._take_down(old)
            self.core.store.apply({"type": "widget.create", "kind": "timer", "title": title, "mode": "down", "seconds": round(left)})
            self.core.store.drop_last_undo()
            widget = self.core.store.find(title, "timer")
            widget["auto"] = "dota"
            self._timers[widget["id"]] = started + keep_for + 20
            return f"Put up a “{title}” timer"

        try:
            asyncio.get_running_loop().create_task(self.autonomy.propose("dota.timers", f"Put up a “{title}” timer", because, add))
        except RuntimeError:
            pass
        return True

    def _take_down(self, widget_id: str) -> None:
        self._timers.pop(widget_id, None)
        try:
            self.core.store.apply({"type": "widget.remove", "id": widget_id})
            self.core.store.drop_last_undo()
        except ActionError:
            pass

    def _tidy_timers(self) -> bool:
        due = [i for i, until in self._timers.items() if self.now() >= until and not self.paused]
        for widget_id in due:
            self._take_down(widget_id)
        return bool(due)

    def _match_ended(self, winner: str) -> bool:
        match, self.match = self.match, None
        won = winner == match["team"]
        self.events.announce("dota.match_ended", match=match["id"], result="win" if won else "loss", hero=match["hero"],
                             kills=self.kda[0], deaths=self.kda[1], assists=self.kda[2],
                             minutes=round((self.now() - match["started"]) / 60))
        for widget_id in list(self._timers):
            self._take_down(widget_id)
        if match["counted"]:
            return True                                   # this match was already counted before a restart
        self.config.set("dota_matches", (list(self.config["dota_matches"] or []) + [match["id"]])[-REMEMBER_MATCHES:])
        self.core.store.feed_add("dota.record", 0 if won else 1)
        k, d, a = self.kda
        self.core.store.add_log(f"Dota: {'won' if won else 'lost'} as {match['hero']} ({k}/{d}/{a})", source="dota")
        return True

    def _match_left(self) -> bool:
        match, self.match = self.match, None
        for widget_id in list(self._timers):
            self._take_down(widget_id)
        self.events.announce("dota.match_left", match=match["id"])
        if not match["counted"]:
            self.core.store.add_log("Dota: the match ended without a result reaching me (you left before the end?). "
                                    "If it should count, say “add a win” or “add a loss”.", source="dota")
        return True

    # ---- what the control panel shows --------------------------------------------

    def view(self) -> dict[str, Any]:
        cfg = self.config["dota_cfg"]
        return {
            "set_up": bool(cfg and os.path.exists(cfg)),
            "receiving": self.receiving(),
            "phase": self.phase if self.receiving() else None,
            "hero": self.match["hero"] if self.match and self.receiving() else None,
            "kda": list(self.kda) if self.match and self.receiving() else None,
            "launch_option": LAUNCH_OPTION,
        }
