#!/usr/bin/env python3
# Slim Windows-only AirPlay BLE beacon for uxplay-windows
# No GLib dependency — uses a plain polling loop instead.

import os
import sys
import struct
import threading
from ipaddress import IPv4Address
import socket
import argparse
import psutil

# Windows may choose a legacy code page (for example cp1252) for redirected
# output. Paths containing characters outside that code page would then make
# print() raise UnicodeEncodeError and terminate the beacon process.
for stream in (sys.stdout, sys.stderr):
    if stream is not None and hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

try:
    import winrt.windows.foundation.collections
    import winrt.windows.devices.bluetooth.advertisement as ble_adv
    import winrt.windows.storage.streams as streams
except ImportError as e:
    print(f"Missing winrt package: {e}")
    print("Run: pip install winrt-Windows.Foundation winrt-Windows.Devices.Bluetooth.Advertisement winrt-Windows.Storage.Streams")
    sys.exit(1)

# ── BLE publisher state ────────────────────────────────────────────────────────

def start_advertising(ipv4_str: str, port: int):
    mfg_data = bytearray([0x09, 0x08, 0x13, 0x30])
    mfg_data.extend(IPv4Address(ipv4_str).packed)
    mfg_data.extend(port.to_bytes(2, 'big'))

    writer = streams.DataWriter()
    writer.write_bytes(mfg_data)

    mfg = ble_adv.BluetoothLEManufacturerData()
    mfg.company_id = 0x004C
    mfg.data = writer.detach_buffer()

    advertisement = ble_adv.BluetoothLEAdvertisement()
    advertisement.manufacturer_data.append(mfg)

    publisher = ble_adv.BluetoothLEAdvertisementPublisher(advertisement)
    publisher.start()
    print(f"[beacon] Advertising requested: {ipv4_str}:{port}", flush=True)
    return publisher


def stop_advertising(publisher):
    try:
        publisher.stop()
    except OSError as e:
        print(f"[beacon] Failed to stop: {e}", flush=True)


def read_ble_file(path: str):
    """
    Returns (port, pid) if the file exists and the owning process is alive,
    otherwise returns (None, None).
    """
    try:
        with open(path, 'rb') as f:
            port, pid = struct.unpack('<HI', f.read(6))
            name = os.path.basename(f.read().rstrip(b'\0').decode('utf-8'))
        if port and pid and name and psutil.Process(pid).name().casefold() == name.casefold():
            return port, pid
    except (OSError, UnicodeError, struct.error, psutil.Error):
        pass  # The worker can be writing or removing the file, or have just exited.
    return None, None


def get_local_ipv4() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
    except OSError:
        return socket.gethostbyname(socket.gethostname())


def main():
    parser = argparse.ArgumentParser(description="AirPlay BLE beacon for uxplay-windows")
    parser.add_argument('--path',  default=os.path.expanduser("~/.uxplay.ble"),
                        help="Path to UxPlay BLE data file (default: ~/.uxplay.ble)")
    parser.add_argument('--ipv4', type=IPv4Address,
                        help="Override IPv4 address advertised to clients")
    parser.add_argument('--interval', type=float, default=1.0,
                        help="Polling interval in seconds (default: 1.0)")
    parser.add_argument('--watch-stdin', action='store_true',
                        help="Exit when stdin reaches EOF")
    args = parser.parse_args()

    if not 0 < args.interval <= threading.TIMEOUT_MAX:
        parser.error('--interval must be positive and within the system timeout limit')
    print(f"[beacon] Starting. Watching: {args.path}", flush=True)
    stopped = threading.Event()
    if args.watch_stdin:
        def watch_stdin():
            try:
                while os.read(sys.stdin.fileno(), 1):
                    pass
            except OSError:
                pass  # A broken parent pipe is equivalent to EOF.
            finally:
                stopped.set()
        threading.Thread(target=watch_stdin, daemon=True).start()

    publisher = None
    advertised = None
    try:
        while not stopped.is_set():
            port, _ = read_ble_file(args.path)
            try:
                target = (str(args.ipv4) if args.ipv4 else get_local_ipv4(), port) if port else None
                # Poll status on the owner thread; a late callback must not clear a new publisher.
                if publisher and publisher.status.name in ('ABORTED', 'STOPPED'):
                    publisher = None
                if publisher and target != advertised:
                    stop_advertising(publisher)
                    publisher = None
                if target and not publisher and not stopped.is_set():
                    publisher = start_advertising(*target)
                    advertised = target
            except OSError as e:
                print(f"[beacon] Bluetooth or network unavailable: {e}", flush=True)
                if publisher:
                    stop_advertising(publisher)
                    publisher = None
            stopped.wait(args.interval)
    except KeyboardInterrupt:
        pass
    finally:
        if publisher:
            stop_advertising(publisher)
        print("[beacon] Exiting.", flush=True)


if __name__ == '__main__':
    main()
