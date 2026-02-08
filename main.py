"""jbcontrol — BLE controller for GVM LED lights."""

import argparse
import asyncio
import shlex

from bleak import BleakClient, BleakScanner

from gvm_protocol import (
    cmd_power, cmd_brightness, cmd_hue, cmd_saturation,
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


# --- Persistent session ---

SHELL_HELP = """Commands:
  on                  Turn light on
  off                 Turn light off
  brightness <0-100>  Set brightness
  hue <0-360>         Set hue
  saturation <0-100>  Set saturation
  scene <name>        Set scene ({scenes})
  status              Request device status
  help                Show this help
  quit                Disconnect and exit
""".format(scenes=", ".join(SCENES.keys()))


async def shell_send(client, data: bytes):
    """Send command over persistent connection."""
    await client.write_gatt_char(GVM_CHAR, data, response=False)


async def cmd_shell(args):
    """Persistent connection with interactive command shell."""
    device = await find_device(args.address, timeout=args.timeout)
    if not device:
        print("Device not found. Is it on and disconnected from your phone?")
        return

    print("Connecting...")
    connected = asyncio.Event()
    connected.set()

    def on_disconnect(_client):
        connected.clear()
        print("\n  [connection lost]")

    client = BleakClient(
        device, timeout=30.0, disconnected_callback=on_disconnect,
    )

    try:
        await client.connect()
    except Exception as e:
        print(f"Connection failed: {e}")
        return

    print(f"Connected (MTU={client.mtu_size})")

    def on_notify(_handle, data):
        parsed = parse_response(data)
        if parsed:
            ptype = parsed.get("type", "")
            if ptype == "ack":
                pass  # quiet acks in shell mode
            elif ptype == "state":
                power = "on" if parsed["brightness"] > 0 or parsed.get("power") else "off"
                print(f"  brightness={parsed['brightness']}% power={power}")
            else:
                print(f"  {parsed}")

    try:
        await client.start_notify(GVM_CHAR, on_notify)
    except Exception:
        pass

    print(SHELL_HELP)

    loop = asyncio.get_event_loop()
    try:
        while connected.is_set():
            try:
                line = await loop.run_in_executor(None, input, "gvm> ")
            except EOFError:
                break

            line = line.strip()
            if not line:
                continue

            parts = line.split()
            cmd = parts[0].lower()

            if cmd in ("q", "quit", "exit"):
                break
            elif cmd == "help":
                print(SHELL_HELP)
            elif cmd == "on":
                await shell_send(client, cmd_power(True))
            elif cmd == "off":
                await shell_send(client, cmd_power(False))
            elif cmd == "brightness" and len(parts) == 2:
                try:
                    val = int(parts[1])
                    await shell_send(client, cmd_brightness(val))
                except ValueError:
                    print("  Usage: brightness <0-100>")
            elif cmd == "hue" and len(parts) == 2:
                try:
                    val = int(parts[1])
                    await shell_send(client, cmd_hue(val))
                except ValueError:
                    print("  Usage: hue <0-360>")
            elif cmd == "saturation" and len(parts) == 2:
                try:
                    val = int(parts[1])
                    await shell_send(client, cmd_saturation(val))
                except ValueError:
                    print("  Usage: saturation <0-100>")
            elif cmd == "scene" and len(parts) == 2:
                name = parts[1].lower()
                if name in SCENES:
                    await shell_send(client, cmd_scene(name))
                else:
                    print(f"  Unknown scene. Options: {', '.join(SCENES.keys())}")
            elif cmd == "status":
                from gvm_protocol import crc16_xmodem, HEADER, TRAILER
                payload = HEADER + bytes([0x00, 0x10, 0x53, 0x00, 0x00, 0x01, 0x00])
                crc = crc16_xmodem(payload)
                data = payload + bytes([(crc >> 8) & 0xFF, crc & 0xFF]) + TRAILER
                await shell_send(client, data)
            else:
                print(f"  Unknown command: {cmd}")
                print("  Type 'help' for available commands")

            # Brief pause for response
            await asyncio.sleep(0.3)

    except KeyboardInterrupt:
        print()

    print("Disconnecting...")
    try:
        await client.stop_notify(GVM_CHAR)
    except Exception:
        pass
    try:
        await client.disconnect()
    except Exception:
        pass
    print("Bye.")


# --- One-shot commands ---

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
    client = BleakClient(device, timeout=30.0)
    try:
        await client.connect()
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
    finally:
        try:
            await client.disconnect()
        except Exception:
            pass


async def cmd_on(args):
    """Turn light on."""
    await send_command(args, cmd_power(True))


async def cmd_off(args):
    """Turn light off (soft off, power stays on)."""
    await send_command(args, cmd_power(False))


async def cmd_bright(args):
    """Set brightness."""
    await send_command(args, cmd_brightness(args.value))


async def cmd_set_hue(args):
    """Set hue."""
    await send_command(args, cmd_hue(args.value))


async def cmd_set_sat(args):
    """Set saturation."""
    await send_command(args, cmd_saturation(args.value))


async def cmd_set_scene(args):
    """Set scene effect."""
    await send_command(args, cmd_scene(args.name))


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

    p = sub.add_parser("hue", help="Set hue (0-360)")
    p.add_argument("value", type=int, help="Hue in degrees (0-360)")

    p = sub.add_parser("saturation", help="Set saturation (0-100)")
    p.add_argument("value", type=int, help="Saturation percentage (0-100)")

    p = sub.add_parser("scene", help="Set scene effect")
    p.add_argument(
        "name", choices=list(SCENES.keys()),
        help="Scene name",
    )

    sub.add_parser("shell", help="Persistent connection with command shell")

    args = parser.parse_args()

    handlers = {
        "scan": cmd_scan,
        "discover": cmd_discover,
        "on": cmd_on,
        "off": cmd_off,
        "brightness": cmd_bright,
        "hue": cmd_set_hue,
        "saturation": cmd_set_sat,
        "scene": cmd_set_scene,
        "shell": cmd_shell,
    }
    asyncio.run(handlers[args.command](args))


if __name__ == "__main__":
    main()
