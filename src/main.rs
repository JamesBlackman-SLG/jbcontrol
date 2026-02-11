mod ble;
mod dial;
mod protocol;
mod ui;

use std::sync::{Arc, Mutex, mpsc};
use std::sync::atomic::{AtomicBool, Ordering};

use log::info;

fn main() {
    env_logger::Builder::from_env(env_logger::Env::default().default_filter_or("info"))
        .init();

    let gui_mode = std::env::args().any(|a| a == "--gui");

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

    if gui_mode {
        // Run the GUI on the main thread (blocks until window closed)
        if let Err(e) = ui::run(state, cmd_tx) {
            eprintln!("GUI error: {e}");
        }
    } else {
        // Headless mode: block until Ctrl+C / SIGTERM
        let running = Arc::new(AtomicBool::new(true));
        let r = Arc::clone(&running);
        ctrlc::set_handler(move || {
            r.store(false, Ordering::Relaxed);
        })
        .expect("Failed to set signal handler");

        info!("Running headless (use --gui for GUI mode). Press Ctrl+C to stop.");
        while running.load(Ordering::Relaxed) {
            std::thread::sleep(std::time::Duration::from_millis(200));
        }
        info!("Shutting down.");
    }
}
