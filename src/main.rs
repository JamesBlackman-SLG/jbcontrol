mod ble;
mod dial;
mod protocol;
mod ui;

use std::sync::{Arc, Mutex, mpsc};

fn main() {
    env_logger::Builder::from_env(env_logger::Env::default().default_filter_or("info"))
        .init();

    let state = Arc::new(Mutex::new(ble::DeviceState::default()));
    let (cmd_tx, cmd_rx) = mpsc::channel::<Vec<u8>>();

    // Spawn BLE manager on a tokio runtime in a background thread
    let ble_state = Arc::clone(&state);
    std::thread::spawn(move || {
        let rt = tokio::runtime::Runtime::new().expect("Failed to create tokio runtime");
        rt.block_on(ble::ble_manager(ble_state, cmd_rx));
    });

    // Spawn dial input handler in a background thread
    let dial_state = Arc::clone(&state);
    let dial_tx = cmd_tx.clone();
    std::thread::spawn(move || {
        dial::dial_loop(dial_state, dial_tx);
    });

    // Run the GUI on the main thread (blocks until window closed)
    if let Err(e) = ui::run(state, cmd_tx) {
        eprintln!("GUI error: {e}");
    }
}
