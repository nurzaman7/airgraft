"""Board profiles, the sensor catalog and link models, loaded from package data."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


Capability = Literal["gpio", "adc"]
Link = Literal["wifi", "ble", "lora", "ieee802154"]
Delivery = Literal["direct", "gateway"]


class I2CBus(_Strict):
    sda: str
    scl: str


class UpdateProfile(_Strict):
    scheme: Literal["esp-ota-ab", "mcuboot-swap"]
    slot_size: int = Field(gt=0)
    reserved_bytes: int = Field(default=0, ge=0)

    @property
    def max_image_size(self) -> int:
        return self.slot_size - self.reserved_bytes


class Board(_Strict):
    id: str
    name: str
    soc: str
    framework: Literal["esp-idf", "zephyr"]
    firmware: str
    build_target: str
    links: list[Link]
    delivery: dict[Delivery, Link]
    update: UpdateProfile
    pins: dict[str, list[Capability]]
    reserved_pins: dict[str, str] = {}
    i2c: dict[str, I2CBus] = {}

    @property
    def image_format(self) -> Literal["esp-app", "mcuboot"]:
        return "esp-app" if self.update.scheme == "esp-ota-ab" else "mcuboot"


class Component(_Strict):
    description: str
    interface: Literal["i2c", "adc", "gpio"]
    i2c_address: int | None = None
    outputs: list[str]


class LinkModel(_Strict):
    description: str
    throughput_bytes_per_s: int = Field(gt=0)
    chunk_size: int = Field(gt=0)


@dataclass(frozen=True)
class Registry:
    boards: dict[str, Board]
    components: dict[str, Component]
    links: dict[str, LinkModel]

    def board(self, board_id: str) -> Board:
        try:
            return self.boards[board_id]
        except KeyError:
            known = ", ".join(sorted(self.boards))
            raise KeyError(f"unknown board '{board_id}' (known: {known})") from None


def _load_yaml(*parts: str) -> dict:
    return yaml.safe_load(files("airgraft").joinpath("data", *parts).read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_registry() -> Registry:
    boards: dict[str, Board] = {}
    for entry in files("airgraft").joinpath("data", "boards").iterdir():
        if entry.name.endswith(".yaml"):
            board = Board.model_validate(yaml.safe_load(entry.read_text(encoding="utf-8")))
            boards[board.id] = board
    components = {
        name: Component.model_validate(body)
        for name, body in _load_yaml("components.yaml")["components"].items()
    }
    links = {
        name: LinkModel.model_validate(body)
        for name, body in _load_yaml("links.yaml")["links"].items()
    }
    return Registry(boards=boards, components=components, links=links)
