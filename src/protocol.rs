/// GVM LED BLE protocol implementation.
///
/// Frame format:
///   HEADER(3) | DEVICE_ID(1) | DEVICE_TYPE(1) | PREFIX(2) | CMD(1) | SEP(1) | PARAM(1+) | CRC16(2) | TRAILER(1)
///
/// CRC: CRC-16/XMODEM over all bytes before CRC field, big-endian output.

// Protocol constants
pub const HEADER: [u8; 3] = [0x4C, 0x54, 0x09];
pub const PREFIX: [u8; 2] = [0x57, 0x00];
pub const SEPARATOR: u8 = 0x01;
pub const TRAILER: u8 = 0xFF;

pub const DEFAULT_DEVICE_ID: u8 = 0x00;
pub const DEFAULT_DEVICE_TYPE: u8 = 0x10;

// Command codes
pub const CMD_POWER: u8 = 0x00;
pub const CMD_BRIGHTNESS: u8 = 0x02;
pub const CMD_COLOR_TEMP: u8 = 0x03;
pub const CMD_HUE: u8 = 0x04;
pub const CMD_SATURATION: u8 = 0x05;
pub const CMD_MODE: u8 = 0x06;
pub const CMD_SCENE: u8 = 0x07;

/// Parsed response from the GVM device.
#[derive(Debug, Clone, PartialEq)]
pub enum Response {
    /// Command acknowledgment (msg_type 0x02)
    Ack { cmd: u8, param: u8 },
    /// State update notification (msg_type 0x03)
    State {
        power: bool,
        brightness: u8,
        secondary: u8,
    },
    /// Full status query response (msg_type 0x53)
    Status { raw: Vec<u8> },
    /// Unrecognized response
    Unknown { raw: Vec<u8> },
}

/// Compute CRC-16/XMODEM checksum.
pub fn crc16_xmodem(data: &[u8]) -> u16 {
    let mut crc: u16 = 0x0000;
    for &byte in data {
        crc ^= (byte as u16) << 8;
        for _ in 0..8 {
            if crc & 0x8000 != 0 {
                crc = (crc << 1) ^ 0x1021;
            } else {
                crc <<= 1;
            }
            crc &= 0xFFFF;
        }
    }
    crc
}

/// Build a raw GVM command frame.
pub fn build_command(cmd: u8, param: &[u8]) -> Vec<u8> {
    build_command_with_device(cmd, param, DEFAULT_DEVICE_ID, DEFAULT_DEVICE_TYPE)
}

/// Build a raw GVM command frame with explicit device ID and type.
pub fn build_command_with_device(
    cmd: u8,
    param: &[u8],
    device_id: u8,
    device_type: u8,
) -> Vec<u8> {
    let mut payload = Vec::with_capacity(8 + param.len());

    // HEADER
    payload.extend_from_slice(&HEADER);
    // Device ID + Type
    payload.push(device_id);
    payload.push(device_type);
    // PREFIX
    payload.extend_from_slice(&PREFIX);
    // CMD
    payload.push(cmd);
    // SEPARATOR
    payload.push(SEPARATOR);
    // PARAM
    payload.extend_from_slice(param);

    // CRC16 big-endian
    let crc = crc16_xmodem(&payload);
    payload.push((crc >> 8) as u8);
    payload.push((crc & 0xFF) as u8);

    // TRAILER
    payload.push(TRAILER);

    payload
}

/// Power on/off command.
pub fn cmd_power(on: bool) -> Vec<u8> {
    build_command(CMD_POWER, &[if on { 0x01 } else { 0x00 }])
}

/// Set brightness (0-100%).
pub fn cmd_brightness(percent: u8) -> Vec<u8> {
    let clamped = percent.min(100);
    build_command(CMD_BRIGHTNESS, &[clamped])
}

/// Parse a response/notification from the device.
///
/// Returns `None` if data is too short or doesn't start with the expected header bytes.
pub fn parse_response(data: &[u8]) -> Option<Response> {
    if data.len() < 10 {
        return None;
    }

    // Check header magic bytes (0x4C, 0x54)
    if data[0] != 0x4C || data[1] != 0x54 {
        return None;
    }

    let msg_type = data[5];

    // Command acknowledgment (type 0x02)
    if msg_type == 0x02 && data.len() >= 11 {
        return Some(Response::Ack {
            cmd: data[7],
            param: data[8],
        });
    }

    // State update (type 0x03)
    if msg_type == 0x03 && data.len() >= 12 {
        return Some(Response::State {
            power: data[6] != 0,
            brightness: data[8],
            secondary: data[9],
        });
    }

    // Status query response (type 0x53)
    if msg_type == 0x53 && data.len() >= 13 {
        return Some(Response::Status {
            raw: data.to_vec(),
        });
    }

    Some(Response::Unknown {
        raw: data.to_vec(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_crc16_xmodem_empty() {
        assert_eq!(crc16_xmodem(&[]), 0x0000);
    }

    #[test]
    fn test_crc16_xmodem_known_value() {
        // "123456789" => 0x31C3 for CRC-16/XMODEM
        let data = b"123456789";
        assert_eq!(crc16_xmodem(data), 0x31C3);
    }

    #[test]
    fn test_build_power_on() {
        let frame = cmd_power(true);
        // Header
        assert_eq!(&frame[0..3], &HEADER);
        // Device ID, Type
        assert_eq!(frame[3], DEFAULT_DEVICE_ID);
        assert_eq!(frame[4], DEFAULT_DEVICE_TYPE);
        // PREFIX
        assert_eq!(&frame[5..7], &PREFIX);
        // CMD = 0x00 (power)
        assert_eq!(frame[7], CMD_POWER);
        // SEPARATOR
        assert_eq!(frame[8], SEPARATOR);
        // PARAM = 0x01 (on)
        assert_eq!(frame[9], 0x01);
        // Trailer is last byte
        assert_eq!(*frame.last().unwrap(), TRAILER);
        // Total length: 3+1+1+2+1+1+1+2+1 = 13
        assert_eq!(frame.len(), 13);
    }

    #[test]
    fn test_build_power_off() {
        let frame = cmd_power(false);
        assert_eq!(frame[9], 0x00); // param = off
    }

    #[test]
    fn test_build_brightness() {
        let frame = cmd_brightness(50);
        assert_eq!(frame[7], CMD_BRIGHTNESS);
        assert_eq!(frame[9], 50);
    }

    #[test]
    fn test_brightness_clamp() {
        let frame = cmd_brightness(200);
        assert_eq!(frame[9], 100);
    }

    #[test]
    fn test_crc_in_frame() {
        let frame = cmd_power(true);
        // CRC is computed over payload (everything before CRC bytes)
        let payload = &frame[..frame.len() - 3]; // exclude CRC(2) + TRAILER(1)
        let expected_crc = crc16_xmodem(payload);
        let crc_hi = frame[frame.len() - 3];
        let crc_lo = frame[frame.len() - 2];
        let actual_crc = ((crc_hi as u16) << 8) | (crc_lo as u16);
        assert_eq!(actual_crc, expected_crc);
    }

    #[test]
    fn test_parse_response_too_short() {
        assert!(parse_response(&[0x4C, 0x54]).is_none());
    }

    #[test]
    fn test_parse_response_bad_header() {
        assert!(parse_response(&[0x00; 11]).is_none());
    }

    #[test]
    fn test_parse_ack() {
        // Minimal ack: 4c54 08 00 10 02 00 CMD PARAM CRC16
        let data = [0x4C, 0x54, 0x08, 0x00, 0x10, 0x02, 0x00, 0x00, 0x01, 0xAA, 0xBB];
        let resp = parse_response(&data).unwrap();
        assert_eq!(resp, Response::Ack { cmd: 0x00, param: 0x01 });
    }

    #[test]
    fn test_parse_state() {
        // State: 4c54 09 00 10 03 01 00 BRIGHT HUE CRC16
        let data = [0x4C, 0x54, 0x09, 0x00, 0x10, 0x03, 0x01, 0x00, 0x50, 0x20, 0xAA, 0xBB];
        let resp = parse_response(&data).unwrap();
        assert_eq!(
            resp,
            Response::State {
                power: true,
                brightness: 0x50,
                secondary: 0x20,
            }
        );
    }

    #[test]
    fn test_parse_status() {
        let data = [0x4C, 0x54, 0x0A, 0x00, 0x10, 0x53, 0x00, 0x00, 0x02, 0x01, 0x02, 0xAA, 0xBB];
        let resp = parse_response(&data).unwrap();
        match resp {
            Response::Status { raw } => assert_eq!(raw.len(), 13),
            _ => panic!("expected Status variant"),
        }
    }

    #[test]
    fn test_cross_validate_power_on() {
        // Validated against Python: cmd_power(True).hex(' ')
        let expected: Vec<u8> = vec![
            0x4c, 0x54, 0x09, 0x00, 0x10, 0x57, 0x00, 0x00, 0x01, 0x01, 0x17, 0xd7, 0xff,
        ];
        assert_eq!(cmd_power(true), expected);
    }

    #[test]
    fn test_cross_validate_power_off() {
        // Validated against Python: cmd_power(False).hex(' ')
        let expected: Vec<u8> = vec![
            0x4c, 0x54, 0x09, 0x00, 0x10, 0x57, 0x00, 0x00, 0x01, 0x00, 0x07, 0xf6, 0xff,
        ];
        assert_eq!(cmd_power(false), expected);
    }

    #[test]
    fn test_cross_validate_brightness_50() {
        // Validated against Python: cmd_brightness(50).hex(' ')
        let expected: Vec<u8> = vec![
            0x4c, 0x54, 0x09, 0x00, 0x10, 0x57, 0x00, 0x02, 0x01, 0x32, 0x7f, 0x87, 0xff,
        ];
        assert_eq!(cmd_brightness(50), expected);
    }

    #[test]
    fn test_parse_unknown() {
        // Valid header but unknown msg_type
        let data = [0x4C, 0x54, 0x08, 0x00, 0x10, 0xFF, 0x00, 0x00, 0x01, 0xAA];
        let resp = parse_response(&data).unwrap();
        match resp {
            Response::Unknown { .. } => {}
            _ => panic!("expected Unknown variant"),
        }
    }
}
