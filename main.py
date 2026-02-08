"""jbcontrol — BLE controller for GVM LED lights."""

import argparse
import asyncio

from bleak import BleakClient, BleakScanner


DEFAULT_ADDRESS = "94:C9:60:1E:BB:D7"

# GVM LED uses Ai-Thinker BLE module with SPP-over-BLE
GVM_SERVICE = "00010203-0405-0607-0809-0a0b0c0d1910"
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
        if adv.service_uuids:
            print(f"    services: {', '.join(adv.service_uuids)}")


async def cmd_discover(args):
    """Connect to device and dump GATT profile."""
    device = await find_device(args.address, timeout=args.timeout)
    if not device:
        print("Device not found. Is it on and disconnected from your phone?")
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
                for desc in char.descriptors:
                    try:
                        val = await client.read_gatt_descriptor(desc.handle)
                        text = val.decode("utf-8", errors="replace").rstrip("\x00")
                        print(f"    [Desc] {desc.uuid}: {text}")
                    except Exception as e:
                        print(f"    [Desc] {desc.uuid}: {e}")


async def cmd_connect(args):
    """Connect and send raw hex commands."""
    device = await find_device(args.address, timeout=args.timeout)
    if not device:
        print("Device not found.")
        return

    def on_notify(_handle, data):
        print(f"  << {data.hex(' ')}")

    print("Connecting...")
    async with BleakClient(device, timeout=30.0) as client:
        print(f"Connected! MTU={client.mtu_size}")

        await client.start_notify(GVM_CHAR, on_notify)

        if args.send:
            data = bytes.fromhex(args.send.replace(" ", ""))
            print(f"  >> {data.hex(' ')}")
            await client.write_gatt_char(GVM_CHAR, data, response=False)
            await asyncio.sleep(2)
        else:
            print("Interactive mode. Type hex bytes to send, 'q' to quit.")
            print(f"Target char: {GVM_CHAR}")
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
                        print("  Invalid hex. Example: a1 01 ff")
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
        help="Connection/scan timeout in seconds",
    )

    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("scan", help="Scan for BLE devices")
    sub.add_parser("discover", help="Connect and dump GATT services")
    connect_parser = sub.add_parser("connect", help="Connect and send commands")
    connect_parser.add_argument(
        "-s", "--send", help="Send hex bytes and exit (e.g. 'a1 01 ff')",
    )

    args = parser.parse_args()

    commands = {
        "scan": cmd_scan,
        "discover": cmd_discover,
        "connect": cmd_connect,
    }
    asyncio.run(commands[args.command](args))


if __name__ == "__main__":
    main()
