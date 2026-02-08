"""jbcontrol — BLE controller for GVM LED lights."""

import argparse
import asyncio

from bleak import BleakClient, BleakScanner


DEFAULT_ADDRESS = "94:C9:60:1E:BB:D7"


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
    print(f"Scanning for {args.address}...")
    device = await BleakScanner.find_device_by_address(args.address, timeout=15.0)
    if not device:
        print("Device not found. Is it on and disconnected from your phone?")
        return

    print(f"Found: {device.name}")
    print(f"Connecting...")

    async with BleakClient(device, timeout=args.timeout) as client:
        print(f"Connected! MTU={client.mtu_size}")

        for service in client.services:
            print(f"\n[Service] {service.uuid} - {service.description or ''}")
            for char in service.characteristics:
                props = ", ".join(char.properties)
                print(f"  [Char] {char.uuid} ({props})")
                if "read" in char.properties:
                    try:
                        val = await client.read_gatt_char(char)
                        print(f"    Value: {val.hex(' ')}")
                    except Exception as e:
                        print(f"    Read error: {e}")


async def cmd_connect(args):
    """Connect and hold connection (for testing)."""
    print(f"Scanning for {args.address}...")
    device = await BleakScanner.find_device_by_address(args.address, timeout=15.0)
    if not device:
        print("Device not found.")
        return

    print(f"Connecting to {device.name}...")
    async with BleakClient(device, timeout=args.timeout) as client:
        print(f"Connected! MTU={client.mtu_size}")
        print("Press Ctrl+C to disconnect")
        try:
            while client.is_connected:
                await asyncio.sleep(1)
        except KeyboardInterrupt:
            print("\nDisconnecting...")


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
    sub.add_parser("connect", help="Connect and hold connection")

    args = parser.parse_args()

    commands = {
        "scan": cmd_scan,
        "discover": cmd_discover,
        "connect": cmd_connect,
    }
    asyncio.run(commands[args.command](args))


if __name__ == "__main__":
    main()
