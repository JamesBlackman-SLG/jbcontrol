"""Scan for BLE devices and enumerate GATT services/characteristics."""

import asyncio
import sys

from bleak import BleakClient, BleakScanner


TARGET_ADDRESS = "94:C9:60:1E:BB:D7"


async def scan():
    """Scan for nearby BLE devices and print them."""
    print("Scanning for BLE devices (10s)...")
    devices = await BleakScanner.discover(timeout=10.0, return_adv=True)
    results = []
    for address, (device, adv) in sorted(
        devices.items(), key=lambda x: x[1][1].rssi or -999, reverse=True
    ):
        rssi = adv.rssi or -999
        print(f"  {device.address}  RSSI={rssi:>4}  {device.name or '(unknown)'}")
        results.append(device)
    return results


async def enumerate_gatt(address: str):
    """Connect to a device and dump its GATT profile."""
    print(f"\nConnecting to {address}...")
    async with BleakClient(address, timeout=30.0) as client:
        print(f"Connected: {client.is_connected}")
        print(f"MTU: {client.mtu_size}")

        for service in client.services:
            print(f"\n[Service] {service.uuid}")
            if service.description:
                print(f"          {service.description}")

            for char in service.characteristics:
                props = ", ".join(char.properties)
                print(f"  [Char] {char.uuid}  handle=0x{char.handle:04x}  ({props})")
                if char.description:
                    print(f"         {char.description}")

                # Try to read readable characteristics
                if "read" in char.properties:
                    try:
                        val = await client.read_gatt_char(char)
                        print(f"         Value: {val.hex(' ')} ({val})")
                    except Exception as e:
                        print(f"         Read error: {e}")

                for desc in char.descriptors:
                    try:
                        val = await client.read_gatt_descriptor(desc.handle)
                        print(f"    [Desc] {desc.uuid}: {val.hex(' ')} ({val})")
                    except Exception as e:
                        print(f"    [Desc] {desc.uuid}: read error: {e}")


async def main():
    address = sys.argv[1] if len(sys.argv) > 1 else TARGET_ADDRESS

    if "--scan-only" in sys.argv:
        await scan()
        return

    # Scan first to verify the device is visible
    devices = await scan()
    found = any(d.address.upper() == address.upper() for d in devices)
    if not found:
        print(f"\nDevice {address} not found in scan. Make sure it's on and disconnected from your phone.")
        return

    await enumerate_gatt(address)


if __name__ == "__main__":
    asyncio.run(main())
