from typing import Optional

from renderer.data import ReplayData


class ConsumableManager:
    """Tracks active ship consumables using absolute expiry timestamps."""

    def __init__(self, replay_data: list[ReplayData]) -> None:
        self.replay_data = replay_data
        # ship_id -> {consumable_id: expire_at_game_time}
        self.active_consumables: dict[int, dict[int, int]] = {}
        self._last_time: Optional[int] = None

    def _expire(self, game_time: int) -> None:
        for sid in list(self.active_consumables.keys()):
            acs = self.active_consumables[sid]
            for cid in list(acs.keys()):
                if game_time >= acs[cid]:
                    acs.pop(cid, None)
            if not acs:
                self.active_consumables.pop(sid, None)

    def interrupt(self, ship_id: int, cid: int) -> None:
        """Immediately ends an active consumable for ``ship_id``."""
        acs = self.active_consumables.get(ship_id)
        if not acs:
            return
        acs.pop(cid, None)
        if not acs:
            self.active_consumables.pop(ship_id, None)

    def update(self, game_time: int) -> None:
        self._last_time = game_time
        self._expire(game_time)

        consumables: dict[int, list] = {}
        dead_ships: set[int] = set()
        consumable_ends: list = []

        for replay_data in self.replay_data:
            evt = replay_data.events.get(game_time)
            if evt is None:
                continue
            for sid, items in (evt.evt_consumable or {}).items():
                if items:
                    consumables.setdefault(sid, []).extend(items)
            for vid, vehicle in (evt.evt_vehicle or {}).items():
                if not vehicle.is_alive:
                    dead_ships.add(vid)
            ends = getattr(evt, "evt_consumable_ends", None)
            if ends:
                consumable_ends.extend(ends)

        for items in consumables.values():
            for player_consumable in items:
                if player_consumable.ship_id in dead_ships:
                    continue
                acs = self.active_consumables.setdefault(
                    player_consumable.ship_id, {}
                )
                duration_sec = max(1, round(player_consumable.duration))
                acs[player_consumable.consumable_id] = game_time + duration_sec

        for end_ev in consumable_ends:
            if isinstance(end_ev, tuple) and len(end_ev) >= 2:
                self.interrupt(end_ev[0], end_ev[1])
            elif hasattr(end_ev, "ship_id") and hasattr(end_ev, "consumable_id"):
                self.interrupt(end_ev.ship_id, end_ev.consumable_id)

        for sid in dead_ships:
            self.active_consumables.pop(sid, None)

    def tick(self, game_time: Optional[int] = None) -> None:
        """Backward-compatible expiry hook.

        Expiry is driven by absolute timestamps in ``update(game_time)``.
        Passing ``game_time`` explicitly prunes entries with ``game_time >= expire_at``.
        """
        if game_time is not None:
            self._expire(game_time)
