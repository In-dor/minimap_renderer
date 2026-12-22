from .constants import get_property_maps


class PlayerType:
    PLAYER = 1
    BOT = 2
    OBSERVER = 3
    BUILDING = 4


class PlayersInfo:
    def __init__(self, rev: str = "15_10_0"):
        self._players: dict[int, dict] = {}
        (
            self._player_map,
            self._bot_map,
            self._observer_map,
            self._building_map,
        ) = get_property_maps(rev)

    def _convert_to_dict(self, player_info, player_type: int) -> dict:
        if player_type == PlayerType.PLAYER:
            property_map = self._player_map
        elif player_type == PlayerType.BOT:
            property_map = self._bot_map
        elif player_type == PlayerType.BUILDING:
            property_map = self._building_map
        elif player_type == PlayerType.OBSERVER:
            property_map = self._observer_map
        else:
            raise RuntimeError(f"Unknown player type: {player_type}")

        player_dict = {}
        for key, value in player_info:
            prop_name = property_map.get(key)
            if prop_name is not None:
                player_dict[prop_name] = value
        return player_dict

    def create_or_update_players(
        self, players_info, players_type: int = PlayerType.PLAYER
    ) -> list[dict]:
        updated: list[dict] = []
        for player_info in players_info:
            player_dict = self._convert_to_dict(player_info, players_type)
            if "id" not in player_dict:
                continue
            player_dict["playerType"] = players_type
            self._players.setdefault(player_dict["id"], {}).update(player_dict)
            updated.append(player_dict)
        return updated

    def get_info(self) -> dict[int, dict]:
        return self._players

    def __repr__(self):
        return str(self._players)
