from typing import Any, Optional

from PIL import Image, ImageDraw
from renderer import i18n
from renderer.base import LayerBase
from renderer.const import COLORS_NORMAL
from renderer.data import Message, ReplayData
from renderer.render import Renderer
from renderer.report.quick_cmd import decode_quick_command

QUICK_CMD_COLOR = "#7ec8f2"
QUICK_CMD_DEDUP_SEC = 3
_MAX_STORED_MESSAGES = 32


class LayerChatBase(LayerBase):
    """Handles battle chat & decoded radio quick commands with unified Anonymizer."""

    def __init__(
        self, renderer: Renderer, replay_data: Optional[ReplayData] = None
    ):
        self._renderer = renderer
        self._replay_data = (
            replay_data if replay_data else self._renderer.replay_data
        )
        self._lang = i18n.normalize_lang(
            getattr(renderer, "lang", "en"), default="en"
        )
        self._enable_quick_cmd = bool(
            getattr(renderer, "enable_quick_cmd", True)
        )
        self._font = None  # to be decided per message
        self._players = self._replay_data.player_info
        self._ships_by_id = {p.ship_id: p for p in self._players.values()}
        try:
            self._ships_dict = self._renderer.resman.load_json("ships.json")
        except Exception:
            self._ships_dict = {}
        self._map_manifest = self._load_map_manifest_entry()
        self._generated_lines: dict[int, Image.Image] = {}
        self._messages: list[tuple[int, Message]] = []
        self._line_cache: dict[
            tuple[Optional[int], Message, int], Image.Image
        ] = {}
        # (player_id, cmd_dedup_key) -> last_ts_sec for 3s anti-spam deduplication
        self._recent_qcmd: dict[tuple[int, str], int] = {}
        self._consumed_qcmd_times: set[int] = set()

        int_keys = sorted(
            k for k in self._replay_data.events if isinstance(k, int)
        )
        self._start_time_left = (
            self._replay_data.events[int_keys[0]].time_left
            if int_keys
            else 1200
        )
        self._last_event_time = int_keys[-1] if int_keys else 0
        self._qcmd_by_sec: dict[int, list[tuple[int, Any]]] = (
            self._index_quick_commands()
        )

    def _load_map_manifest_entry(self) -> Optional[tuple[float, float, float]]:
        map_code = self._replay_data.game_map
        try:
            manifest = self._renderer.resman.load_json("manifest.json", "spaces")
            entry = manifest.get(map_code)
            if isinstance(entry, (list, tuple)) and len(entry) >= 3:
                return (float(entry[0]), float(entry[1]), float(entry[2]))
        except Exception:
            pass
        space_size = getattr(self._renderer, "minimap_space_size", 0)
        if space_size and space_size > 0:
            return (760.0, float(space_size), 760.0 / float(space_size))
        return None

    def _index_quick_commands(self) -> dict[int, list[tuple[int, Any]]]:
        raw_cmds = getattr(self._renderer, "quick_commands", None)
        if not raw_cmds or not self._enable_quick_cmd:
            return {}
        battle_start = getattr(self._renderer, "battle_start_time", None)
        indexed: dict[int, list[tuple[int, Any]]] = {}
        max_t = self._last_event_time if self._last_event_time > 0 else 99999
        for item in raw_cmds:
            if not isinstance(item, (tuple, list)) or len(item) < 3:
                continue
            t_sec, p_id, cmd_blob = item[0], int(item[1]), item[2]
            if battle_start is not None:
                cmd_t = max(0, min(max_t, int(round(float(t_sec) - float(battle_start)))))
            else:
                cmd_t = max(0, min(max_t, int(round(float(t_sec)))))
            indexed.setdefault(cmd_t, []).append((p_id, cmd_blob))
        return indexed

    def _chat_bounds(self) -> tuple[int, int, int, int]:
        layout = getattr(self._renderer, "layout", None)
        if layout is not None and layout.logs and layout.card_w > 0:
            return (
                layout.chat_x,
                layout.chat_bottom_y,
                layout.chat_min_y,
                layout.chat_max_w,
            )
        return (
            self._renderer.px(818),
            self._renderer.px(840),
            self._renderer.px(750),
            max(1, self._renderer.px(518)),
        )

    def _resolve_ts(self, game_time: int, evt) -> int:
        if isinstance(game_time, int):
            return max(0, game_time)
        battle_time = getattr(self._renderer, "current_battle_time", None)
        if isinstance(battle_time, int):
            return max(0, battle_time)
        return max(0, self._start_time_left - evt.time_left)

    @staticmethod
    def _qcmd_dedup_key(raw_cmd: Any, decoded_text: str) -> str:
        if isinstance(raw_cmd, (bytes, bytearray, memoryview)) and len(raw_cmd) > 0:
            return f"cid:{bytes(raw_cmd)[0]}:{decoded_text}"
        if (
            isinstance(raw_cmd, (tuple, list))
            and len(raw_cmd) == 5
            and raw_cmd[0] == "legacy5"
        ):
            return f"cid:{raw_cmd[2]}:{decoded_text}"
        return f"txt:{decoded_text}"

    def _append_quick_cmd(
        self, ts_sec: int, player_id: int, raw_or_text: Any, control_points: dict
    ) -> None:
        if not self._enable_quick_cmd:
            return
        speaker = self._players.get(player_id)
        if isinstance(raw_or_text, str):
            decoded = raw_or_text
        else:
            decoded = decode_quick_command(
                raw_or_text,
                self._players,
                self._ships_by_id,
                self._map_manifest,
                ships_dict=self._ships_dict,
                sender_team_id=speaker.team_id if speaker is not None else -1,
                control_points=control_points,
                lang=self._lang,
            )
        if not decoded:
            return
        dedup_key = (player_id, self._qcmd_dedup_key(raw_or_text, decoded))
        last_ts = self._recent_qcmd.get(dedup_key)
        if last_ts is not None and abs(ts_sec - last_ts) <= QUICK_CMD_DEDUP_SEC:
            return
        self._recent_qcmd[dedup_key] = ts_sec
        self._messages.append(
            (ts_sec, Message(player_id=player_id, namespace="battle_quick", message=decoded))
        )

    def _ingest_events(self, game_time: int) -> None:
        evt = self._replay_data.events.get(game_time)
        if evt is None:
            return
        ts_sec = self._resolve_ts(game_time, evt)

        if evt.evt_chat:
            for msg in evt.evt_chat:
                if msg.namespace in ("battle_quick", "QUICK_COMMAND"):
                    self._append_quick_cmd(
                        ts_sec, msg.player_id, msg.message, evt.evt_control or {}
                    )
                else:
                    self._messages.append((ts_sec, msg))

        if (
            self._enable_quick_cmd
            and self._qcmd_by_sec
            and ts_sec not in self._consumed_qcmd_times
        ):
            self._consumed_qcmd_times.add(ts_sec)
            scheduled = self._qcmd_by_sec.get(ts_sec)
            if scheduled:
                cp_snap = evt.evt_control or {}
                for p_id, raw_blob in scheduled:
                    self._append_quick_cmd(ts_sec, p_id, raw_blob, cp_snap)

        if len(self._messages) > _MAX_STORED_MESSAGES:
            self._messages = self._messages[-_MAX_STORED_MESSAGES:]

    def advance_state(self, game_time: int, dt: float = 1.0) -> None:
        """Pure-state fast-forward ingesting chat and quick commands without PIL rendering."""
        self._ingest_events(game_time)

    def draw(self, game_time: int, image: Image.Image):
        """Draws in-game chat and decoded radio commands onto ``image``."""
        self._ingest_events(game_time)
        x_pos, y_pos, min_y, max_w = self._chat_bounds()

        for ts_sec, message in reversed(self._messages[-5:]):
            line = self.build(message, ts_sec, max_w=max_w)
            _, l_h = line.size
            y_pos -= l_h
            if y_pos < min_y:
                break
            image.alpha_composite(line, (x_pos, y_pos))

    def _resolve_sender_identity(self, player) -> tuple[str, str, int, str]:
        if player is None:
            return "", "System", 0, "white"

        anonymizer = getattr(self._renderer, "anonymizer", None)
        if anonymizer is not None:
            clan_tag = anonymizer.clan_tag_for_player(player)
            name = anonymizer.name_for_player(player)
        elif getattr(self._renderer, "anon", False):
            usernames = getattr(self._renderer, "usernames", {})
            clan_tag = "#" * len(player.clan_tag) if player.clan_tag else ""
            name = usernames.get(player.id, player.name)
        else:
            clan_tag = player.clan_tag or ""
            name = player.name

        clan_color = player.clan_color or 0
        n_color = (
            COLORS_NORMAL[0]
            if player.relation in (-1, 0)
            else COLORS_NORMAL[1]
        )
        return clan_tag, name, clan_color, n_color

    def build(
        self,
        message: Message,
        timestamp_sec: Optional[int] = None,
        max_w: Optional[int] = None,
    ) -> Image.Image:
        """Builds a single rendered chat / radio-command line image."""
        if max_w is None:
            _, _, _, max_w = self._chat_bounds()
        max_w = max(1, int(max_w))
        cache_key = (timestamp_sec, message, max_w)
        if cached := self._line_cache.get(cache_key):
            return cached

        player = self._players.get(message.player_id)
        clan_tag, name, clan_color, n_color = self._resolve_sender_identity(player)

        raw_msg = str(message.message or "")
        anonymizer = getattr(self._renderer, "anonymizer", None)
        if anonymizer is not None:
            msg_text = anonymizer.sanitize_chat_text(raw_msg)
        else:
            msg_text = raw_msg

        is_quick = message.namespace in ("battle_quick", "QUICK_COMMAND")
        display_body = f"[CMD] {msg_text}" if is_quick else msg_text

        combined = f"{clan_tag}{name}{display_body}"
        spec = self._renderer.resman.select_font_filename_for_text(combined)
        if spec == "warhelios_bold.ttf" and self._lang != "en":
            self._font = self._renderer.resman.load_font_for_lang(
                self._lang, size=12
            )
        else:
            self._font = self._renderer.resman.load_font_with_text(
                combined, size=12
            )

        line_h = max(1, self._renderer.px(18))
        base = Image.new("RGBA", (max_w, line_h))
        draw = ImageDraw.Draw(base)

        sample_text = f"[00:00] [{clan_tag}]{name}: {display_body}"
        sb = self._font.getbbox(sample_text)
        draw_y = (line_h - (sb[3] - sb[1])) // 2 - sb[1]

        x_pos = 0
        if timestamp_sec is not None:
            ts_clamped = max(0, int(timestamp_sec))
            ts_str = f"[{ts_clamped // 60:02d}:{ts_clamped % 60:02d}] "
            ts_b = self._font.getbbox(ts_str)
            ts_w = ts_b[2] - ts_b[0]
            draw.text((x_pos, draw_y), ts_str, "#9fb2c8", self._font)
            x_pos += ts_w

        if clan_tag:
            clan_str = f"[{clan_tag}]"
            c_b = self._font.getbbox(clan_str)
            c_w = c_b[2] - c_b[0]
            draw.text(
                (x_pos, draw_y),
                clan_str,
                self.unpack_color(clan_color),
                self._font,
            )
            x_pos += c_w

        name_str = f"{name}: "
        n_b = self._font.getbbox(name_str)
        n_w = n_b[2] - n_b[0]
        draw.text((x_pos, draw_y), name_str, n_color, self._font)
        x_pos += n_w

        if is_quick:
            m_color = QUICK_CMD_COLOR
        elif message.namespace == "battle_common":
            m_color = "white"
        elif message.namespace == "battle_prebattle":
            m_color = "#ffd24c"
        else:
            m_color = n_color

        text = display_body
        avail_w = max(0, max_w - x_pos)
        if text and avail_w > 0:
            mb = self._font.getbbox(text)
            m_w = mb[2] - mb[0]
            if m_w > avail_w:
                low, high, best = 0, len(text), 0
                while low <= high:
                    mid = (low + high) // 2
                    cand = f"{text[:mid]}..."
                    cb = self._font.getbbox(cand)
                    if (cb[2] - cb[0]) <= avail_w:
                        best = mid
                        low = mid + 1
                    else:
                        high = mid - 1
                text = f"{text[:best]}..."
            draw.text((x_pos, draw_y), text, m_color, self._font)
        self._line_cache[cache_key] = base
        return base

    @staticmethod
    def unpack_color(packed_value: int) -> tuple:
        """Unpacks packed color integer as RGB component."""
        bits = [8, 8, 8]
        values = []
        for bit in bits:
            value = packed_value & (2**bit - 1)
            packed_value = packed_value >> bit
            values.append(value)
        return tuple(reversed(values))
