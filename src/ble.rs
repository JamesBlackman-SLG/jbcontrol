use std::sync::{Arc, Mutex, mpsc};
use std::time::Duration;

use btleplug::api::{
    Central, Manager as _, Peripheral as _, ScanFilter, WriteType,
    Characteristic,
};
use btleplug::platform::{Manager, Adapter, Peripheral};
use log::{info, warn, error, debug};
use tokio::time::sleep;
use uuid::Uuid;

use crate::protocol;

const TARGET_MAC: &str = "94:C9:60:1E:BB:D7";
const TARGET_NAME: &str = "BT_LED";
const CHAR_UUID: Uuid = Uuid::from_bytes([
    0x00, 0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07,
    0x08, 0x09, 0x0a, 0x0b, 0x0c, 0x0d, 0x2b, 0x10,
]);
const SCAN_DURATION: Duration = Duration::from_secs(5);
const RECONNECT_DELAY: Duration = Duration::from_secs(3);
const CMD_POLL_INTERVAL: Duration = Duration::from_millis(50);

pub struct DeviceState {
    pub connected: bool,
    pub power: bool,
    pub brightness: u8,
}

impl Default for DeviceState {
    fn default() -> Self {
        Self {
            connected: false,
            power: false,
            brightness: 0,
        }
    }
}

/// Run the BLE manager loop. Call this from a tokio task.
///
/// Continuously tries to connect to the GVM LED device, sends commands
/// received from `cmd_rx`, and updates `state` from device notifications.
pub async fn ble_manager(
    state: Arc<Mutex<DeviceState>>,
    cmd_rx: mpsc::Receiver<Vec<u8>>,
) {
    loop {
        // Try to connect; on failure, wait and retry
        match connect_and_run(&state, &cmd_rx).await {
            Ok(()) => {
                info!("BLE session ended normally, reconnecting...");
            }
            Err(e) => {
                error!("BLE error: {e}, reconnecting in {}s...", RECONNECT_DELAY.as_secs());
            }
        }

        // Mark disconnected
        if let Ok(mut s) = state.lock() {
            s.connected = false;
        }

        sleep(RECONNECT_DELAY).await;
    }
}

async fn get_adapter() -> Result<Adapter, btleplug::Error> {
    let manager = Manager::new().await?;
    let adapters = manager.adapters().await?;
    adapters.into_iter().next().ok_or(btleplug::Error::DeviceNotFound)
}

async fn find_device(adapter: &Adapter) -> Result<Peripheral, btleplug::Error> {
    info!("Scanning for {TARGET_NAME} ({TARGET_MAC})...");
    adapter.start_scan(ScanFilter::default()).await?;
    sleep(SCAN_DURATION).await;
    adapter.stop_scan().await?;

    let peripherals = adapter.peripherals().await?;
    let target_mac_lower = TARGET_MAC.to_lowercase();

    for p in peripherals {
        // Match by MAC address
        let addr = p.address().to_string().to_lowercase();
        if addr == target_mac_lower {
            info!("Found device by MAC: {addr}");
            return Ok(p);
        }

        // Fallback: match by name
        if let Some(props) = p.properties().await? {
            if let Some(ref name) = props.local_name {
                if name == TARGET_NAME {
                    info!("Found device by name: {name} ({addr})");
                    return Ok(p);
                }
            }
        }
    }

    warn!("Device not found during scan");
    Err(btleplug::Error::DeviceNotFound)
}

fn find_characteristic(chars: &[Characteristic]) -> Option<Characteristic> {
    chars.iter().find(|c| c.uuid == CHAR_UUID).cloned()
}

async fn connect_and_run(
    state: &Arc<Mutex<DeviceState>>,
    cmd_rx: &mpsc::Receiver<Vec<u8>>,
) -> Result<(), Box<dyn std::error::Error + Send + Sync>> {
    let adapter = get_adapter().await?;
    let device = find_device(&adapter).await?;

    info!("Connecting to device...");
    device.connect().await?;
    info!("Connected, discovering services...");
    device.discover_services().await?;

    let chars = device.characteristics();
    let characteristic = find_characteristic(&chars.iter().cloned().collect::<Vec<_>>())
        .ok_or("Target characteristic not found")?;

    info!("Subscribing to notifications on {CHAR_UUID}...");
    device.subscribe(&characteristic).await?;

    // Mark connected
    if let Ok(mut s) = state.lock() {
        s.connected = true;
    }
    info!("BLE ready");

    // Spawn notification handler
    let state_clone = Arc::clone(state);
    let mut notification_stream = device.notifications().await?;
    let notify_handle = tokio::spawn(async move {
        use tokio_stream::StreamExt;
        while let Some(notif) = notification_stream.next().await {
            debug!("Notification ({} bytes): {:02x?}", notif.value.len(), notif.value);
            if let Some(resp) = protocol::parse_response(&notif.value) {
                debug!("Parsed response: {resp:?}");
                if let Ok(mut s) = state_clone.lock() {
                    match &resp {
                        protocol::Response::State { power, brightness, .. } => {
                            s.power = *power;
                            s.brightness = *brightness;
                        }
                        protocol::Response::Ack { cmd, param } => {
                            match *cmd {
                                protocol::CMD_POWER => s.power = *param != 0,
                                protocol::CMD_BRIGHTNESS => s.brightness = *param,
                                _ => {}
                            }
                        }
                        _ => {}
                    }
                }
            }
        }
        debug!("Notification stream ended");
    });

    // Main command loop: poll for commands and check connection
    loop {
        // Check if still connected
        if !device.is_connected().await? {
            warn!("Device disconnected");
            notify_handle.abort();
            return Ok(());
        }

        // Drain all pending commands (non-blocking)
        loop {
            match cmd_rx.try_recv() {
                Ok(cmd_bytes) => {
                    debug!("Sending command ({} bytes): {:02x?}", cmd_bytes.len(), cmd_bytes);
                    if let Err(e) = device
                        .write(&characteristic, &cmd_bytes, WriteType::WithoutResponse)
                        .await
                    {
                        error!("Write failed: {e}");
                        notify_handle.abort();
                        return Err(Box::new(e));
                    }
                }
                Err(mpsc::TryRecvError::Empty) => break,
                Err(mpsc::TryRecvError::Disconnected) => {
                    info!("Command channel closed, shutting down BLE");
                    notify_handle.abort();
                    let _ = device.disconnect().await;
                    return Ok(());
                }
            }
        }

        sleep(CMD_POLL_INTERVAL).await;
    }
}
