"""Discover GATT services on BT_LED and subscribe to notifications."""

import asyncio
import sys

from bleak import BleakClient, BleakScanner


TARGET_ADDRESS = "94:C9:60:1E:BB:D7"

# Custom GVM LED control service/characteristic
GVM_SERVICE = "00010203-0405-0607-0809-0a0b0c0d1910"
GVM_CHAR = "00010203-0405-0607-0809-0a0b0c0d2b10"


async def main():
    address = sys.argv[1] if len(sys.argv) > 1 else TARGET_ADDRESS

    # Scan with callback for fast detection
    print("Scanning...")
    found_event = asyncio.Event()
    found_device = None

    def on_detect(d, adv):
        nonlocal found_device
        if d.address.upper() == address.upper():
            found_device = d
            print(f"  Found {d.name} RSSI={adv.rssi}")
            found_event.set()

    scanner = BleakScanner(detection_callback=on_detect, scanning_mode="active")
    await scanner.start()
    try:
        await asyncio.wait_for(found_event.wait(), timeout=20.0)
    except asyncio.TimeoutError:
        print("Device not found")
        await scanner.stop()
        return
    await scanner.stop()
    await asyncio.sleep(0.5)

    # Connect and enumerate
    print(f"\nConnecting to {found_device.name}...")

    def on_disconnect(client):
        print("\n[Disconnected]")

    def on_notify(handle, data):
        print(f"  [Notify] handle=0x{handle:04x} data={data.hex(' ')}")

    try:
        async with BleakClient(
            found_device,
            timeout=30.0,
            disconnected_callback=on_disconnect,
        ) as client:
            print(f"Connected! MTU={client.mtu_size}")

            # Full GATT dump
            print("\n=== GATT Profile ===")
            for service in client.services:
                print(f"\n[Service] {service.uuid}")
                if service.description:
                    print(f"  {service.description}")
                for char in service.characteristics:
                    props = ", ".join(char.properties)
                    print(f"  [Char] {char.uuid}")
                    print(f"    Props: {props}")
                    print(f"    Handle: 0x{char.handle:04x}")

                    if "read" in char.properties:
                        try:
                            val = await client.read_gatt_char(char)
                            hex_str = val.hex(' ')
                            print(f"    Value: {hex_str}")
                            try:
                                text = val.decode('utf-8', errors='replace')
                                if text.isprintable():
                                    print(f"    ASCII: {text}")
                            except Exception:
                                pass
                        except Exception as e:
                            print(f"    Read error: {e}")

                    for desc in char.descriptors:
                        try:
                            val = await client.read_gatt_descriptor(desc.handle)
                            print(f"    [Desc] {desc.uuid}: {val.hex(' ')}")
                        except Exception as e:
                            print(f"    [Desc] {desc.uuid}: {e}")

            # Subscribe to notifications on the control characteristic
            print(f"\n=== Subscribing to notifications on {GVM_CHAR} ===")
            try:
                await client.start_notify(GVM_CHAR, on_notify)
                print("Listening for notifications (10s)...")
                await asyncio.sleep(10)
                await client.stop_notify(GVM_CHAR)
            except Exception as e:
                print(f"Notify error: {e}")

            print("\nDone!")

    except Exception as e:
        print(f"Error: {type(e).__name__}: {e}")


if __name__ == "__main__":
    asyncio.run(main())
