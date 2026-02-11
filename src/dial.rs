//! USB multimedia dial → GVM LED light control.
//!
//! Grabs a Cooidea USB Multimedia Control dial exclusively (preventing
//! system volume changes) and maps its inputs:
//!   - Tap (KEY_MUTE)        → toggle power on/off
//!   - Turn CW (VOLUMEUP)    → increase brightness
//!   - Turn CCW (VOLUMEDOWN) → decrease brightness

use std::sync::{Arc, Mutex, mpsc};

use evdev::{Device, InputEventKind, Key};
use log::{info, warn, error, debug};

use crate::ble::DeviceState;
use crate::protocol;

const DIAL_VENDOR: u16 = 0x0483;
const DIAL_PRODUCT: u16 = 0x5756;

/// Brightness change per dial detent (percentage points).
const BRIGHTNESS_STEP: i16 = 10;

/// Find the Cooidea multimedia dial by vendor/product ID.
fn find_dial() -> Option<Device> {
    let devices = evdev::enumerate().collect::<Vec<_>>();
    info!("Enumerating {} evdev devices looking for dial {:04x}:{:04x}",
        devices.len(), DIAL_VENDOR, DIAL_PRODUCT);
    for (path, device) in devices {
        let id = device.input_id();
        debug!("  evdev {:?}: {} vendor={:04x} product={:04x}",
            path, device.name().unwrap_or("?"), id.vendor(), id.product());
        if id.vendor() == DIAL_VENDOR && id.product() == DIAL_PRODUCT {
            return Some(device);
        }
    }
    None
}

/// Run the dial input loop. Call from a dedicated std::thread.
///
/// Grabs the device exclusively so it doesn't affect system volume,
/// reads events, and sends GVM protocol commands via `cmd_tx`.
pub fn dial_loop(
    state: Arc<Mutex<DeviceState>>,
    cmd_tx: mpsc::Sender<Vec<u8>>,
) {
    let mut device = match find_dial() {
        Some(d) => d,
        None => {
            warn!(
                "Dial not found (looking for USB {:04x}:{:04x}). Dial control disabled.",
                DIAL_VENDOR, DIAL_PRODUCT
            );
            return;
        }
    };

    info!(
        "Found dial: {} ({})",
        device.name().unwrap_or("unknown"),
        device.physical_path().unwrap_or("?"),
    );

    if let Err(e) = device.grab() {
        error!("Failed to grab dial: {e}. Dial control disabled.");
        return;
    }
    info!("Grabbed dial exclusively (system volume control bypassed)");

    loop {
        // fetch_events blocks until events are available
        let events = match device.fetch_events() {
            Ok(evs) => evs,
            Err(e) => {
                error!("Dial read error: {e}");
                break;
            }
        };

        for event in events {
            // Only key press events (value=1), skip releases (value=0) and repeats (value=2)
            if event.value() != 1 {
                continue;
            }

            match event.kind() {
                InputEventKind::Key(Key::KEY_MUTE) => {
                    let new_power = {
                        let st = state.lock().unwrap();
                        !st.power
                    };
                    let label = if new_power { "ON" } else { "OFF" };
                    info!("Dial: power {label}");
                    let _ = cmd_tx.send(protocol::cmd_power(new_power));
                }
                InputEventKind::Key(Key::KEY_VOLUMEUP) => {
                    let new_brightness = {
                        let st = state.lock().unwrap();
                        (st.brightness as i16 + BRIGHTNESS_STEP).clamp(0, 100) as u8
                    };
                    info!("Dial: brightness → {new_brightness}%");
                    let _ = cmd_tx.send(protocol::cmd_brightness(new_brightness));
                }
                InputEventKind::Key(Key::KEY_VOLUMEDOWN) => {
                    let new_brightness = {
                        let st = state.lock().unwrap();
                        (st.brightness as i16 - BRIGHTNESS_STEP).clamp(0, 100) as u8
                    };
                    info!("Dial: brightness → {new_brightness}%");
                    let _ = cmd_tx.send(protocol::cmd_brightness(new_brightness));
                }
                _ => {}
            }
        }
    }

    warn!("Dial loop exited");
    // ungrab happens automatically when Device is dropped
}
