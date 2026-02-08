"""GVM LED BLE protocol implementation.

Protocol details from reverse-engineering of the GVM LED APK.
Uses Ai-Thinker BLE module with SPP-over-BLE.

Frame format:
  HEADER(3) | DEVICE_ID(1) | DEVICE_TYPE(1) | PREFIX(2) | CMD(1) | SEP(1) | PARAM(1+) | CRC16(2) | TRAILER(1)

CRC: CRC-16/XMODEM over all bytes before CRC field.
"""

HEADER = bytes.fromhex("4C5409")
PREFIX = bytes.fromhex("5700")
SEPARATOR = bytes([0x01])
TRAILER = bytes([0xFF])

# Default device
DEFAULT_DEVICE_ID = 0x00
DEFAULT_DEVICE_TYPE = 0x10  # BT_LED panel (0x30 for 800D, 0x48 for RGB)


# CRC-16/XMODEM
def crc16_xmodem(data: bytes) -> int:
    crc = 0x0000
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = (crc << 1) ^ 0x1021
            else:
                crc <<= 1
            crc &= 0xFFFF
    return crc


def build_command(
    cmd: int,
    param: int | bytes,
    device_id: int = DEFAULT_DEVICE_ID,
    device_type: int = DEFAULT_DEVICE_TYPE,
) -> bytes:
    """Build a GVM LED BLE command frame.

    Args:
        cmd: Command code (0x00-0x07)
        param: Parameter value (int for single byte, bytes for multi-byte)
        device_id: Device ID (default 0x00)
        device_type: Device type (default 0x30)

    Returns:
        Raw bytes to write to the BLE characteristic.
    """
    if isinstance(param, int):
        param = bytes([param])

    payload = (
        HEADER
        + bytes([device_id, device_type])
        + PREFIX
        + bytes([cmd])
        + SEPARATOR
        + param
    )

    crc = crc16_xmodem(payload)
    crc_bytes = bytes([(crc >> 8) & 0xFF, crc & 0xFF])  # big-endian

    return payload + crc_bytes + TRAILER


# Command builders

def cmd_power(on: bool, **kw) -> bytes:
    """Power on/off."""
    return build_command(0x00, 0x01 if on else 0x00, **kw)


def cmd_brightness(percent: int, **kw) -> bytes:
    """Set brightness (0-100%)."""
    percent = max(0, min(100, percent))
    return build_command(0x02, percent, **kw)


def cmd_color_temp(kelvin: int, **kw) -> bytes:
    """Set color temperature (3200-5600K)."""
    kelvin = max(3200, min(5600, kelvin))
    return build_command(0x03, kelvin // 100, **kw)


def cmd_hue(degrees: int, **kw) -> bytes:
    """Set hue (0-360 degrees)."""
    degrees = max(0, min(360, degrees))
    return build_command(0x04, degrees // 5, **kw)


def cmd_saturation(percent: int, **kw) -> bytes:
    """Set saturation (0-100%)."""
    percent = max(0, min(100, percent))
    return build_command(0x05, percent, **kw)


def cmd_mode(mode: str, **kw) -> bytes:
    """Set mode: 'cct', 'huesat', or 'scene'."""
    modes = {"cct": 0x01, "huesat": 0x02, "scene": 0x03}
    return build_command(0x06, modes[mode], **kw)


SCENES = {
    "lightning": 0x01,
    "cop_car": 0x02,
    "candle": 0x03,
    "tv": 0x04,
    "bad_bulb": 0x05,
    "party": 0x06,
    "disco": 0x07,
    "paparazzi": 0x08,
}


def cmd_scene(name: str, **kw) -> bytes:
    """Set scene effect."""
    return build_command(0x07, SCENES[name], **kw)


def parse_response(data: bytes) -> dict | None:
    """Parse a response/notification from the device.

    Response formats observed:
      Ack:    4c54 08 00 10 02 00 CMD PARAM CRC16     (cmd ack, len=11)
      State:  4c54 09 00 10 03 01 00 BRIGHT HUE CRC16 (state update, len=12)
      Status: 4c54 0a 00 10 53 00 00 02 ... CRC16     (full status, len=13)

    Returns dict or None if unrecognized.
    """
    if len(data) < 10:
        return None

    # Check header
    if data[0] != 0x4C or data[1] != 0x54:
        return None

    msg_type = data[5]

    # Command acknowledgment (type 0x02)
    if msg_type == 0x02 and len(data) >= 11:
        return {
            "type": "ack",
            "cmd": data[7],
            "param": data[8],
        }

    # State update (type 0x03)
    if msg_type == 0x03 and len(data) >= 12:
        return {
            "type": "state",
            "power": bool(data[6]),
            "brightness": data[8],
            "secondary": data[9],  # hue/color_temp depending on mode
        }

    # Status query response (type 0x53)
    if msg_type == 0x53 and len(data) >= 13:
        return {
            "type": "status",
            "raw": data.hex(' '),
        }

    return {"type": "unknown", "raw": data.hex(' ')}
