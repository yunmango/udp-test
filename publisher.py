#!/usr/bin/env python3
import socket, struct, time, math
import numpy as np
import sys
from prettytable import PrettyTable

# On Jetson (Publisher)
# IP = "192.168.10.32"  # Broadcast to all clients on SoftAP subnet
IP = "127.0.0.1"  # Broadcast to all clients on SoftAP subnet

PORT = 50000
FPS  = 20
NUM_POINTS     = 60_000
PTS_PER_PACKET = 1024        # 512 or 236 if you want fewer / no IP fragments
SCALE_MM       = 1           # ***1 mm precision***

HDR_FMT = "<IQHHHh"          # frame_id, ts_ns, total_pkts, pkt_idx, pts_in_pkt, scale_mm
HDR_SZ  = struct.calcsize(HDR_FMT)

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)

# JETSON ORIN NX SOCKET OPTIMIZATIONS
sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1024*1024)       # 1MB buffer
sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)          # Enable broadcast
sock.setsockopt(socket.IPPROTO_IP, socket.IP_TOS, 0x10)             # Low delay DSCP
try:
    if hasattr(socket, 'SO_PRIORITY'):
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_PRIORITY, 6)        # High priority
except (OSError, AttributeError):
    pass  # Continue if not supported


frame_id = 0
rng = np.random.default_rng()

# Statistics tracking
stats_start_time = time.time()
total_bytes_sent = 0
last_stats_time = time.time()
stats_lines = 0  # Track how many lines to clear

print(f"Starting publisher on {IP}:{PORT}, FPS={FPS}, points={NUM_POINTS}")
while True:
    frame_start = time.perf_counter()
    frame_id += 1

    # MEASURE COMPUTATION TIME (point generation only)
    comp_start = time.perf_counter()
    # Generate points inside ±32 m cube (value range –32 000 … +32 000 mm)
    pts_m   = (rng.random((NUM_POINTS, 3), np.float32) - 0.5) * 64.0
    pts_i16 = (pts_m * 1000.0).astype(np.int16)   # m → mm as int16

    total_pkts = math.ceil(NUM_POINTS / PTS_PER_PACKET)
    ts_ns     = time.time_ns()
    computation_time = time.perf_counter() - comp_start

    # MEASURE NETWORK TIME (packet transmission only)
    net_start = time.perf_counter()
    frame_bytes = 0

    for idx in range(total_pkts):
        s = idx * PTS_PER_PACKET
        e = min(s + PTS_PER_PACKET, NUM_POINTS)
        chunk = pts_i16[s:e]

        header = struct.pack(HDR_FMT, frame_id, ts_ns,
                             total_pkts, idx, chunk.shape[0], SCALE_MM)
        packet_data = header + chunk.tobytes()
        sock.sendto(packet_data, (IP, PORT))
        frame_bytes += len(packet_data)
    
    network_time = time.perf_counter() - net_start
    total_frame_time = time.perf_counter() - frame_start

    # Update total bytes sent
    total_bytes_sent += frame_bytes
    
    # Update statistics display every frame
    current_time = time.time()
    # Calculate bandwidth
    time_elapsed = current_time - stats_start_time
    mbps = (total_bytes_sent * 8) / (time_elapsed * 1_000_000)
    
    # Calculate average FPS
    avg_fps = frame_id / time_elapsed if time_elapsed > 0 else 0
    
    # Clear previous output
    if stats_lines > 0:
        # Move cursor up and clear lines
        for _ in range(stats_lines):
            sys.stdout.write('\033[F\033[K')
    
    # Create statistics table
    stats_table = PrettyTable()
    stats_table.title = "UDP PUBLISHER STATISTICS"
    stats_table.field_names = ["Metric", "Value", "Unit"]
    stats_table.add_row(["Bandwidth", f"{mbps:.2f}", "Mbps"])
    stats_table.add_row(["Target FPS", FPS, "FPS"])
    stats_table.add_row(["Actual FPS", f"{avg_fps:.1f}", "FPS"])
    stats_table.add_row(["Current Frame", frame_id, ""])
    stats_table.add_row(["Frame Size", f"{frame_bytes/1024:.1f}", "KB"])
    stats_table.add_row(["Computation Time", f"{computation_time*1000:.2f}", "ms"])
    stats_table.add_row(["Network Time", f"{network_time*1000:.2f}", "ms"])
    stats_table.add_row(["Total Frame Time", f"{total_frame_time*1000:.2f}", "ms"])
    stats_table.add_row(["Total Data", f"{total_bytes_sent / 1_000_000:.1f}", "MB"])
    stats_table.add_row(["Runtime", f"{time_elapsed:.1f}", "seconds"])
    stats_table.add_row(["Target IP", IP, ""])
    
    # Print and count lines
    output = str(stats_table)
    print(output)
    stats_lines = len(output.split('\n'))

    # Govern 20 FPS
    time.sleep(max(0, 1.0 / FPS - total_frame_time))