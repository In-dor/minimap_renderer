from pathlib import Path
import pytest

from renderer.render import Renderer
from replay_parser import ReplayParser

REPO_ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.slow
@pytest.mark.parametrize(
    "file",
    [
        "replays/116.wowsreplay",
        "replays/117.wowsreplay",
        "replays/118.wowsreplay",
        "replays/119.wowsreplay",
        "replays/1110.wowsreplay",
        "replays/1111.wowsreplay",
        "replays/120.wowsreplay",
        "replays/121.wowsreplay",
        "replays/122.wowsreplay",
        "replays/123.wowsreplay",
        "replays/124.wowsreplay",
        "replays/125.wowsreplay",
        "replays/126.wowsreplay",
        "replays/127.wowsreplay",
        "replays/128.wowsreplay",
        "replays/129.wowsreplay",
        "replays/1210.wowsreplay",
        "replays/1211.wowsreplay",
        "replays/130.wowsreplay",
        "replays/131.wowsreplay",
        "replays/132.wowsreplay",
        "replays/133.wowsreplay",
        "replays/134.wowsreplay",
        "replays/135.wowsreplay",
        "replays/136.wowsreplay",
        "replays/137.wowsreplay",
        "replays/138.wowsreplay",
        "replays/139.wowsreplay",
        "replays/1310.wowsreplay",
        "replays/1311.wowsreplay",
        "replays/140.wowsreplay",
        "replays/141.wowsreplay",
        "replays/142.wowsreplay",
        "replays/143.wowsreplay",
        "replays/144.wowsreplay",
        "replays/145.wowsreplay",
        "replays/146.wowsreplay",
        "replays/147.wowsreplay",
        "replays/1471-1.wowsreplay",
        "replays/1471-2.wowsreplay",
        "replays/148.wowsreplay",
        "replays/149.wowsreplay",
        "replays/1410.wowsreplay",
        "replays/1411.wowsreplay",
        "replays/1500.wowsreplay",
        "replays/1580.wowsreplay",
        "replays/1590.wowsreplay",
        "replays/1510.wowsreplay",
        "replays/1511.wowsreplay",
        "replays/languages.wowsreplay",
    ],
)
def test_all(file, tmp_path):
    replay_path = REPO_ROOT / file
    assert replay_path.exists(), f"Replay fixture missing: {replay_path}"

    out_video = tmp_path / f"{replay_path.stem}.mp4"
    with replay_path.open("rb") as f:
        replay_info = ReplayParser(
            f, strict=True, raw_data_output=False
        ).get_info()

        renderer = Renderer(
            replay_info["hidden"]["replay_data"],
            logs=True,
            enable_chat=True,
            use_tqdm=False,
        )
        renderer.get_player_build()
        renderer.start(str(out_video))

    assert out_video.exists()
    assert out_video.stat().st_size > 0
