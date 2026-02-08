"""jbcontrol — BLE controller for GVM LED lights."""

import argparse
import asyncio

from bleak import BleakClient, BleakScanner

from gvm_protocol import (
    cmd_power, cmd_brightness, cmd_color_temp, cmd_hue, cmd_saturation,
    cmd_mode, cmd_scene, parse_response, SCENES,
)


DEFAULT_ADDRESS = "94:C9:60:1E:BB:D7"

# GVM LED BLE characteristic
GVM_CHAR = "00010203-0405-0607-0809-0a0b0c0d2b10"


async def find_device(address: str, timeout: float = 15.0):
    """Scan and return BLEDevice."""
    found_event = asyncio.Event()
    result = None

    def on_detect(d, adv):
        nonlocal result
        if d.address.upper() == address.upper():
            result = d
            print(f"  Found {d.name} RSSI={adv.rssi}")
            found_event.set()

    scanner = BleakScanner(detection_callback=on_detect, scanning_mode="active")
    await scanner.start()
    try:
        await asyncio.wait_for(found_event.wait(), timeout=timeout)
    except asyncio.TimeoutError:
        pass
    await scanner.stop()
    return result


async def send_command(args, data: bytes, wait_response: bool = True):
    """Find device, connect, send command, show response."""
    device = await find_device(args.address, timeout=args.timeout)
    if not device:
        print("Device not found. Is it on and disconnected from your phone?")
        return

    print("Connecting...")
    client = BleakClient(device, timeout=30.0)
    try:
        await client.connect()
        print(f"Connected (MTU={client.mtu_size})")

        if wait_response:
            def on_notify(_handle, resp):
                parsed = parse_response(resp)
                if parsed:
                    print(f"  Response: {parsed}")
                else:
                    print(f"  Raw: {resp.hex(' ')}")
            await client.start_notify(GVM_CHAR, on_notify)

        print(f"  Sending: {data.hex(' ')}")
        await client.write_gatt_char(GVM_CHAR, data, response=False)

        if wait_response:
            await asyncio.sleep(1.5)
            try:
                await client.stop_notify(GVM_CHAR)
            except Exception:
                pass
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass  # device often drops connection first

    print("Done.")


async def cmd_scan(args):
    """Scan for BLE devices."""
    print(f"Scanning for {args.timeout}s...")
    devices = await BleakScanner.discover(timeout=args.timeout, return_adv=True)
    for address, (device, adv) in sorted(
        devices.items(), key=lambda x: x[1][1].rssi or -999, reverse=True
    ):
        rssi = adv.rssi or -999
        name = device.name or "(unknown)"
        marker = " <-- TARGET" if device.address.upper() == args.address.upper() else ""
        print(f"  {device.address}  RSSI={rssi:>4}  {name}{marker}")


async def cmd_discover(args):
    """Connect to device and dump GATT profile."""
    device = await find_device(args.address, timeout=args.timeout)
    if not device:
        print("Device not found.")
        return

    print("Connecting...")
    async with BleakClient(device, timeout=30.0) as client:
        print(f"Connected! MTU={client.mtu_size}")
        for service in client.services:
            print(f"\n[Service] {service.uuid} - {service.description or ''}")
            for char in service.characteristics:
                props = ", ".join(char.properties)
                print(f"  [Char] {char.uuid} ({props}) handle=0x{char.handle:04x}")
                if "read" in char.properties:
                    try:
                        val = await client.read_gatt_char(char)
                        print(f"    Value: {val.hex(' ')}")
                    except Exception as e:
                        print(f"    Read error: {e}")


async def cmd_on(args):
    """Turn light on."""
    await send_command(args, cmd_power(True))


async def cmd_off(args):
    """Turn light off (soft off, power stays on)."""
    await send_command(args, cmd_power(False))


async def cmd_bright(args):
    """Set brightness."""
    await send_command(args, cmd_brightness(args.value))


async def cmd_temp(args):
    """Set color temperature."""
    await send_command(args, cmd_color_temp(args.value))


async def cmd_set_hue(args):
    """Set hue."""
    await send_command(args, cmd_hue(args.value))


async def cmd_set_sat(args):
    """Set saturation."""
    await send_command(args, cmd_saturation(args.value))


async def cmd_set_scene(args):
    """Set scene effect."""
    await send_command(args, cmd_scene(args.name))


async def cmd_interactive(args):
    """Interactive raw hex mode."""
    device = await find_device(args.address, timeout=args.timeout)
    if not device:
        print("Device not found.")
        return

    print("Connecting...")
    async with BleakClient(device, timeout=30.0) as client:
        print(f"Connected! MTU={client.mtu_size}")

        def on_notify(_handle, data):
            parsed = parse_response(data)
            if parsed:
                print(f"\n  << {parsed}")
            else:
                print(f"\n  << {data.hex(' ')}")

        await client.start_notify(GVM_CHAR, on_notify)
        print("Interactive mode. Type hex bytes to send, 'q' to quit.")
        try:
            while client.is_connected:
                line = await asyncio.get_event_loop().run_in_executor(
                    None, input, ">> "
                )
                line = line.strip()
                if line.lower() in ("q", "quit", "exit"):
                    break
                if not line:
                    continue
                try:
                    data = bytes.fromhex(line.replace(" ", ""))
                    await client.write_gatt_char(GVM_CHAR, data, response=False)
                except ValueError:
                    print("  Invalid hex. Example: 4c 54 09 ...")
        except (KeyboardInterrupt, EOFError):
            pass

        await client.stop_notify(GVM_CHAR)
    print("Disconnected.")


def main():
    parser = argparse.ArgumentParser(description="GVM LED light BLE controller")
    parser.add_argument(
        "-a", "--address", default=DEFAULT_ADDRESS,
        help=f"BLE device address (default: {DEFAULT_ADDRESS})",
    )
    parser.add_argument(
        "-t", "--timeout", type=float, default=30.0,
        help="Scan timeout in seconds",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("scan", help="Scan for BLE devices")
    sub.add_parser("discover", help="Connect and dump GATT services")
    sub.add_parser("on", help="Turn light on")
    sub.add_parser("off", help="Turn light off")

    p = sub.add_parser("brightness", help="Set brightness (0-100)")
    p.add_argument("value", type=int, help="Brightness percentage (0-100)")

    p = sub.add_parser("temp", help="Set color temperature")
    p.add_argument("value", type=int, help="Color temp in Kelvin (3200-5600)")

    p = sub.add_parser("hue", help="Set hue (0-360)")
    p.add_argument("value", type=int, help="Hue in degrees (0-360)")

    p = sub.add_parser("saturation", help="Set saturation (0-100)")
    p.add_argument("value", type=int, help="Saturation percentage (0-100)")

    p = sub.add_parser("scene", help="Set scene effect")
    p.add_argument(
        "name", choices=list(SCENES.keys()),
        help="Scene name",
    )

    sub.add_parser("interactive", help="Interactive raw hex mode")

    args = parser.parse_args()

    handlers = {
        "scan": cmd_scan,
        "discover": cmd_discover,
        "on": cmd_on,
        "off": cmd_off,
        "brightness": cmd_bright,
        "temp": cmd_temp,
        "hue": cmd_set_hue,
        "saturation": cmd_set_sat,
        "scene": cmd_set_scene,
        "interactive": cmd_interactive,
    }
    asyncio.run(handlers[args.command](args))


if __name__ == "__main__":
    main()
