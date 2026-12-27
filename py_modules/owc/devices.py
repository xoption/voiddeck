"""Supported GPD devices (GPDProducts.h + MainWindow::getDevice / isCompatible)."""
from dataclasses import dataclass
from typing import Optional, Tuple

from .controller import (BACK_BUTTON_4, DEADZONE, LEDS, RUMBLE, XINPUT_MAPPING, Controller, ControllerV1,
                         ControllerV2)


@dataclass(frozen=True)
class Product:
    board: str
    name: str
    proto: int
    features: Tuple[str, ...]
    min_k: Optional[Tuple[int, int]]  # None = any firmware


PRODUCTS = {p.board: p for p in [
    Product("G1618-04", "GPD Win 4", 1, (DEADZONE, LEDS, RUMBLE), (0x4, 0x7)),
    Product("G1617-01", "GPD Win Mini (2024)", 1, (DEADZONE, RUMBLE), (0x5, 0x3)),
    Product("G1619-04", "GPD Win Max 2 (2022)", 1, (DEADZONE, RUMBLE), (0x1, 0x23)),
    Product("G1619-05", "GPD Win Max 2 (2025)", 1, (DEADZONE, RUMBLE), (0x1, 0x23)),
    Product("G1618-05", "GPD Win 5", 2, (RUMBLE, XINPUT_MAPPING, BACK_BUTTON_4), (0x1, 0x8)),
    Product("G1617-02", "GPD Win Mini (2025)", 2, (DEADZONE, RUMBLE, XINPUT_MAPPING), (0x1, 0x22)),
    Product("G1617-02-L", "GPD Win Mini (2025, L)", 2, (DEADZONE, RUMBLE, XINPUT_MAPPING), (0x1, 0x22)),
    Product("G1638-01", "GPD Win Max 3", 2, (RUMBLE, XINPUT_MAPPING, BACK_BUTTON_4), None),
]}


def find_product(vendor: str, *names: str) -> Optional[Product]:
    """The supported device with this DMI vendor and board (or product) name, else None."""
    if vendor != "GPD":
        return None
    return next((PRODUCTS[n] for n in names if n in PRODUCTS), None)


def is_firmware_supported(product: Product, k_version: Tuple[int, int]) -> bool:
    # same (slightly odd) comparison as the desktop app: each component is checked on its own
    if product.min_k is None:
        return True
    return k_version[0] >= product.min_k[0] and k_version[1] >= product.min_k[1]


def make_controller(product: Product, transport, **kw) -> Controller:
    cls = ControllerV1 if product.proto == 1 else ControllerV2
    return cls(transport, list(product.features), **kw)
