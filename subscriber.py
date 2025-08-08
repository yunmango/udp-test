#!/usr/bin/env python3
import socket
import struct
import time
import numpy as np
import sys
from collections import defaultdict
from prettytable import PrettyTable

# Jeetson Ip
IP = "0.0.0.0"
PORT = 50000
HDR_FMT = "<IQHHHh"  # frame_id, ts_ns, total_pkts, pkt_idx, pts_in_pkt, scale_mm
HDR_SZ = struct.calcsize(HDR_FMT)

# Create UDP socket
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4*1024*1024) # 4MB for WiFi buffering
sock.bind((IP, PORT))

# Track frames and their packets
frames = defaultdict(lambda: {"packets": set(), "total_pkts": 0, "ts_ns": 0, "points": []})

# Statistics tracking
stats_start_time = time.time()
bytes_received = 0
frames_completed = 0
last_stats_time = time.time()
last_frames_completed = 0
stats_lines = 0  # Track how many lines to clear

print(f"Listening on {IP}:{PORT} for UDP packets...")

while True:
    # Receive packet
    data, addr = sock.recvfrom(65535)  # Max UDP packet size
    bytes_received += len(data)
    
    # Parse header
    if len(data) < HDR_SZ:
        print(f"Packet too small: {len(data)} bytes")
        continue
    
    header = data[:HDR_SZ]
    frame_id, ts_ns, total_pkts, pkt_idx, pts_in_pkt, scale_mm = struct.unpack(HDR_FMT, header)
    
    # Parse point data
    point_data = data[HDR_SZ:]
    expected_bytes = pts_in_pkt * 3 * 2  # 3 coords * 2 bytes per int16
    
    if len(point_data) != expected_bytes:
        print(f"Point data size mismatch: got {len(point_data)}, expected {expected_bytes}")
        continue
    
    # Convert to numpy array of points
    points = np.frombuffer(point_data, dtype=np.int16).reshape(-1, 3)
    
    # Track this packet for the frame
    frame = frames[frame_id]
    frame["packets"].add(pkt_idx)
    frame["total_pkts"] = total_pkts
    frame["ts_ns"] = ts_ns
    
    # Store points from first packet (pkt_idx == 0)
    if pkt_idx == 0:
        frame["points"] = points
    
    # Check if we have all packets for this frame
    if len(frame["packets"]) == total_pkts:
        # Calculate latency
        current_ns = time.time_ns()
        latency_ns = current_ns - ts_ns
        latency_ms = latency_ns / 1_000_000
        
        # Increment completed frames counter
        frames_completed += 1
        
        # Don't print individual frame info anymore, just update stats
        
        # Update statistics display
        current_time = time.time()
        if current_time - last_stats_time >= 0.1:  # Update more frequently for smoother display
            # Calculate bandwidth
            time_elapsed = current_time - stats_start_time
            mbps = (bytes_received * 8) / (time_elapsed * 1_000_000)
            
            # Calculate framerate
            frames_in_interval = frames_completed - last_frames_completed
            interval_time = current_time - last_stats_time
            fps = frames_in_interval / interval_time if interval_time > 0 else 0
            
            # Get latest frame info
            latest_latency = latency_ms
            if len(frame["points"]) > 0:
                first_point = frame["points"][0] / 1000.0
                point_str = f"[{first_point[0]:6.2f}, {first_point[1]:6.2f}, {first_point[2]:6.2f}]"
            else:
                point_str = "No points"
            
            # Clear previous output
            if stats_lines > 0:
                # Move cursor up and clear lines
                for _ in range(stats_lines):
                    sys.stdout.write('\033[F\033[K')
            
            # Create statistics table
            stats_table = PrettyTable()
            stats_table.title = "UDP STREAMING STATISTICS"
            stats_table.field_names = ["Metric", "Value", "Unit"]
            stats_table.add_row(["Bandwidth", f"{mbps:.2f}", "Mbps"])
            stats_table.add_row(["Framerate", f"{fps:.1f}", "FPS"])
            stats_table.add_row(["Latest Frame", frame_id, ""])
            stats_table.add_row(["Latest Latency", f"{latest_latency:.2f}", "ms"])
            stats_table.add_row(["First Point", point_str, "m"])
            stats_table.add_row(["Total Frames", frames_completed, "frames"])
            stats_table.add_row(["Total Data", f"{bytes_received / 1_000_000:.1f}", "MB"])
            stats_table.add_row(["Runtime", f"{time_elapsed:.1f}", "seconds"])
            
            # Print and count lines
            output = str(stats_table)
            print(output)
            stats_lines = len(output.split('\n'))
            
            # Update last stats time and frames periodically
            if current_time - last_stats_time >= 1.0:
                last_stats_time = current_time
                last_frames_completed = frames_completed
        
        # Clean up completed frame
        del frames[frame_id]
        
        # Clean up old incomplete frames (older than 1 second)
        old_threshold = current_ns - 1_000_000_000
        old_frames = [fid for fid, f in frames.items() if f["ts_ns"] < old_threshold]
        for fid in old_frames:
            print(f"Frame {fid}: Dropped (incomplete after 1s)")
            del frames[fid]