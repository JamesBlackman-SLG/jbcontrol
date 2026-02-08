use std::sync::{Arc, Mutex, mpsc};
use std::time::Duration;

use eframe::egui;

use crate::ble::DeviceState;
use crate::protocol;

/// The main GUI application.
pub struct LightApp {
    state: Arc<Mutex<DeviceState>>,
    cmd_tx: mpsc::Sender<Vec<u8>>,
    brightness_slider: f32,
}

impl LightApp {
    pub fn new(
        cc: &eframe::CreationContext<'_>,
        state: Arc<Mutex<DeviceState>>,
        cmd_tx: mpsc::Sender<Vec<u8>>,
    ) -> Self {
        cc.egui_ctx.set_visuals(egui::Visuals::dark());
        let brightness = state.lock().unwrap().brightness as f32;
        Self {
            state,
            cmd_tx,
            brightness_slider: brightness,
        }
    }
}

impl eframe::App for LightApp {
    fn update(&mut self, ctx: &egui::Context, _frame: &mut eframe::Frame) {
        // Poll shared state periodically
        ctx.request_repaint_after(Duration::from_millis(100));

        // Read current device state
        let (connected, power, device_brightness) = {
            let st = self.state.lock().unwrap();
            (st.connected, st.power, st.brightness)
        };

        egui::CentralPanel::default().show(ctx, |ui| {
            ui.vertical_centered(|ui| {
                ui.add_space(20.0);

                // --- Connection status ---
                let (status_color, status_text) = if connected {
                    (egui::Color32::from_rgb(0, 200, 0), "Connected")
                } else {
                    (egui::Color32::from_rgb(200, 0, 0), "Disconnected")
                };

                ui.horizontal(|ui| {
                    let desired = egui::vec2(12.0, 12.0);
                    let (rect, _) = ui.allocate_exact_size(desired, egui::Sense::hover());
                    ui.painter().circle_filled(rect.center(), 6.0, status_color);
                    ui.label(
                        egui::RichText::new(status_text)
                            .size(16.0)
                            .color(status_color),
                    );
                });

                ui.add_space(40.0);

                // --- Power button ---
                let button_size = 120.0;
                let (btn_color, btn_label) = if power {
                    (egui::Color32::from_rgb(0, 180, 0), "ON")
                } else {
                    (egui::Color32::from_rgb(80, 80, 80), "OFF")
                };

                let button = egui::Button::new(
                    egui::RichText::new(btn_label)
                        .size(32.0)
                        .color(egui::Color32::WHITE)
                        .strong(),
                )
                .fill(btn_color)
                .corner_radius(button_size / 2.0);

                let response = ui.add_sized([button_size, button_size], button);
                if response.clicked() {
                    let new_power = !power;
                    let _ = self.cmd_tx.send(protocol::cmd_power(new_power));
                }

                ui.add_space(40.0);

                // --- Brightness slider ---
                ui.label(
                    egui::RichText::new(format!("Brightness: {}%", self.brightness_slider as u8))
                        .size(18.0),
                );
                ui.add_space(8.0);

                let slider = egui::Slider::new(&mut self.brightness_slider, 0.0..=100.0)
                    .show_value(false)
                    .trailing_fill(true);

                let slider_response = ui.add_sized([300.0, 28.0], slider);
                if slider_response.changed() {
                    let val = self.brightness_slider as u8;
                    let _ = self.cmd_tx.send(protocol::cmd_brightness(val));
                }

                // Sync slider from device state when not actively dragging
                if !slider_response.dragged() {
                    self.brightness_slider = device_brightness as f32;
                }
            });
        });
    }
}

/// Launch the GUI window. Blocks until the window is closed.
pub fn run(
    state: Arc<Mutex<DeviceState>>,
    cmd_tx: mpsc::Sender<Vec<u8>>,
) -> eframe::Result<()> {
    let options = eframe::NativeOptions {
        viewport: egui::ViewportBuilder::default()
            .with_inner_size([400.0, 400.0])
            .with_title("jbcontrol"),
        ..Default::default()
    };

    eframe::run_native(
        "jbcontrol",
        options,
        Box::new(move |cc| Ok(Box::new(LightApp::new(cc, state, cmd_tx)))),
    )
}
