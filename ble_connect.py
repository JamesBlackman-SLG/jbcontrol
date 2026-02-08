"""BLE connection using pexpect-like approach with bluetoothctl."""

import asyncio
import subprocess
import time

from bleak import BleakClient, BleakScanner


TARGET = "94:C9:60:1E:BB:D7"


async def connect_via_bleak_with_scan():
    """Scan and connect in one shot using BleakScanner + BleakClient."""
    print("=== Scanning and connecting with bleak ===\n")

    # Step 1: Start a continuous scan and wait for the device
    print("Starting continuous scan...")
    found_event = asyncio.Event()
    found_device = None

    def on_detect(device, adv_data):
        nonlocal found_device
        if device.address.upper() == TARGET.upper():
            found_device = device
            print(f"  Found {device.name} RSSI={adv_data.rssi}")
            found_event.set()

    scanner = BleakScanner(detection_callback=on_detect, scanning_mode="active")
    await scanner.start()

    try:
        await asyncio.wait_for(found_event.wait(), timeout=20.0)
    except asyncio.TimeoutError:
        print("Device not found in 20s. Is it on?")
        await scanner.stop()
        return False

    # IMPORTANT: Stop scanning before connecting
    # Some adapters can't scan and connect simultaneously
    await scanner.stop()
    print("Scan stopped.")

    if not found_device:
        return False

    # Brief pause after stopping scan
    await asyncio.sleep(1)

    # Step 2: Connect
    print(f"\nConnecting to {found_device.address}...")
    try:
        client = BleakClient(found_device, timeout=30.0)
        await client.connect()

        if client.is_connected:
            print(f"CONNECTED! MTU={client.mtu_size}")
            print("\nGATT Profile:")
            for service in client.services:
                print(f"\n  Service: {service.uuid} - {service.description or ''}")
                for char in service.characteristics:
                    props = ", ".join(char.properties)
                    print(f"    Char: {char.uuid} ({props})")
                    if "read" in char.properties:
                        try:
                            val = await client.read_gatt_char(char)
                            print(f"      -> {val.hex(' ')}")
                        except Exception:
                            pass
            await client.disconnect()
            return True
    except Exception as e:
        print(f"Connection failed: {type(e).__name__}: {e}")

    return False


async def connect_via_dbus():
    """Try connecting via D-Bus directly with proper scanning context."""
    print("\n=== Trying D-Bus approach ===\n")

    # First make sure the device is known to BlueZ
    print("Scanning to populate BlueZ cache...")
    device = await BleakScanner.find_device_by_address(TARGET, timeout=15.0)
    if not device:
        print("Device not found")
        return False

    print(f"Found in BlueZ: {device.details.get('path', 'unknown')}")

    # Now try connecting via busctl with proper method call
    addr_path = TARGET.replace(":", "_")
    dbus_path = f"/org/bluez/hci0/dev_{addr_path}"

    # Check device properties
    result = subprocess.run(
        ["busctl", "get-property", "org.bluez", dbus_path,
         "org.bluez.Device1", "AddressType"],
        capture_output=True, text=True, timeout=5,
    )
    print(f"AddressType: {result.stdout.strip()}")

    # Try ConnectProfile for the specific service we want
    # 0000180f = Battery Service (simpler than HID)
    print("\nTrying ConnectProfile for Battery Service...")
    result = subprocess.run(
        ["busctl", "call", "org.bluez", dbus_path,
         "org.bluez.Device1", "ConnectProfile", "s",
         "0000180f-0000-1000-8000-00805f9b34fb"],
        capture_output=True, text=True, timeout=35,
    )
    if result.returncode == 0:
        print("Connected via ConnectProfile!")
        return True
    else:
        print(f"Failed: {result.stderr.strip()}")

    # Try regular Connect
    print("\nTrying Connect...")
    result = subprocess.run(
        ["busctl", "call", "org.bluez", dbus_path,
         "org.bluez.Device1", "Connect"],
        capture_output=True, text=True, timeout=35,
    )
    if result.returncode == 0:
        print("Connected!")
        return True
    else:
        print(f"Failed: {result.stderr.strip()}")

    return False


async def main():
    # Try bleak first
    if await connect_via_bleak_with_scan():
        return

    # Try D-Bus approach
    if await connect_via_dbus():
        return

    print("\n" + "=" * 60)
    print("CONNECTION FAILED")
    print("=" * 60)
    print("""
The device is visible but refuses BLE connections from this adapter.

This is very likely the Intel AX200 "Invalid exception type" kernel bug.
The adapter finds the device but fails at the HCI level during connection.

Options to try (need sudo):

1. Quick test - restart bluetooth with privacy off:
   sudo sed -i '/^\\[General\\]/a Privacy = off' /etc/bluetooth/main.conf
   sudo systemctl restart bluetooth

2. Add btusb reset parameter:
   echo 'options btusb reset=true enable_autosuspend=0' | sudo tee /etc/modprobe.d/intel-bt.conf
   sudo modprobe -r btusb && sudo modprobe btusb

3. USB reset the bluetooth adapter:
   sudo usbreset 8087:0029

4. Nuclear option - get a cheap USB BLE dongle (~$10)
   A CSR8510 or Realtek BLE dongle would bypass the Intel issue entirely.
""")


if __name__ == "__main__":
    asyncio.run(main())
