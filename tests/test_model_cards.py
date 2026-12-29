"""The committed model cards match the published meta.json (regenerate with `route-radar export`)."""
import json

from route_radar import model_cards
from route_radar.config import SITE_DATA


def test_model_cards_are_current():
    meta = json.loads((SITE_DATA / "meta.json").read_text())
    if not meta.get("evaluation"):
        return  # a build without the evaluation step has nothing to card
    assert model_cards.OUT.read_text() == model_cards.render(meta), "docs/MODEL_CARDS.md is stale: run route-radar export"
