#!/usr/bin/env python3
import math
import os
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import requests
from rgbmatrix import RGBMatrix, RGBMatrixOptions, graphics

# Matrix configuration
options = RGBMatrixOptions()
options.rows = 32
options.cols = 64
options.disable_hardware_pulsing = True
options.gpio_slowdown = 5
options.brightness = 50  # Brightness level 0-100 (50 = 50%)

matrix = RGBMatrix(options=options)

# Load font
font = graphics.Font()
font.LoadFont("5x7.bdf")

# Colors
yellow = graphics.Color(255, 255, 0)
white = graphics.Color(255, 255, 255)
green = graphics.Color(0, 255, 0)
red = graphics.Color(255, 0, 0)
dusty_yellow = graphics.Color(180, 160, 80)
orange = graphics.Color(255, 140, 0)  # Amber orange for display


def fetch_departures():
    """Fetch departures from Trafiklab API"""
    api_key = os.environ.get("KEY")
    if not api_key:
        print("Missing KEY environment variable")
        return None

    url = f"https://realtime-api.trafiklab.se/v1/departures/740021716?key={api_key}"

    try:
        response = requests.get(url, timeout=15)
        if response.status_code == 200:
            return response.json()
    except Exception as e:
        print(f"API error: {e}")

    return None


def draw_analog_clock(canvas, center_x, center_y, radius, color):
    """Draw square analog clock with gap in border showing hour and minute hand"""
    # Get current Stockholm time
    stockholm_tz = ZoneInfo("Europe/Stockholm")
    now = datetime.now(timezone.utc).astimezone(stockholm_tz)
    hours = now.hour % 12
    minutes = now.minute

    # Calculate square boundaries
    top, bottom = center_y - radius, center_y + radius
    left, right = center_x - radius, center_x + radius

    # Gap positions for each hour (where border is not drawn)
    hour_gaps = {
        0: [(center_x - 1, top), (center_x, top), (center_x + 1, top)],
        1: [(right, top), (right, top + 1)],
        2: [(right, top + 2)],
        3: [(right, center_y - 1), (right, center_y), (right, center_y + 1)],
        4: [(right, bottom - 2)],
        5: [(right, bottom), (right, bottom - 1)],
        6: [(center_x - 1, bottom), (center_x, bottom), (center_x + 1, bottom)],
        7: [(left, bottom), (left, bottom - 1)],
        8: [(left, bottom - 2)],
        9: [(left, center_y - 1), (left, center_y), (left, center_y + 1)],
        10: [(left, top + 2)],
        11: [(left, top), (left, top + 1)],
    }

    gap_pixels = set(hour_gaps.get(hours, []))

    # Draw border with gap at current hour
    for y in range(top, bottom + 1):
        for x in range(left, right + 1):
            is_border = y == top or y == bottom or x == left or x == right
            if is_border and (x, y) not in gap_pixels:
                canvas.SetPixel(x, y, color.red, color.green, color.blue)

    # Draw minute hand
    minute_angle = math.radians(minutes * 6 - 90)
    minute_x = center_x + int(radius * math.cos(minute_angle))
    minute_y = center_y + int(radius * math.sin(minute_angle))
    graphics.DrawLine(canvas, center_x, center_y, minute_x, minute_y, color)


def get_metro_departures(data):
    """Filter for metro departures (code 401)"""
    if not data or "departures" not in data:
        return []

    metro = []
    for dep in data["departures"]:
        if dep.get("route", {}).get("transport_mode_code") == 401:
            metro.append(dep)
    return metro  # Return all metro departures (filter by direction later)


def format_time(time_str):
    """Extract HH:MM from timestamp"""
    try:
        # Handle format like "2025-01-31T14:30:00"
        if "T" in time_str:
            return time_str.split("T")[1][:5]
        return time_str[:5]
    except:
        return "??:??"


def calculate_minutes(time_str):
    """Calculate minutes until departure (can be negative for past departures)"""
    try:
        if "T" in time_str:
            # Parse departure time - API returns Europe/Stockholm time
            stockholm_tz = ZoneInfo("Europe/Stockholm")
            dep_time = datetime.fromisoformat(time_str.replace("Z", "+00:00"))

            # If departure time is naive, assume it's Stockholm time
            if not dep_time.tzinfo:
                dep_time = dep_time.replace(tzinfo=stockholm_tz)

            # Get current time in Stockholm timezone
            now = datetime.now(stockholm_tz)

            diff = (dep_time - now).total_seconds() / 60
            mins = int(diff)
            return mins  # Allow negative values
    except Exception as e:
        print(f"ERROR calculating minutes: {e}")
    return None


def calculate_time_until(time_str):
    """Calculate time until departure (minutes and seconds)"""
    try:
        if "T" in time_str:
            # Parse departure time - API returns Europe/Stockholm time
            stockholm_tz = ZoneInfo("Europe/Stockholm")
            dep_time = datetime.fromisoformat(time_str.replace("Z", "+00:00"))

            # If departure time is naive, assume it's Stockholm time
            if not dep_time.tzinfo:
                dep_time = dep_time.replace(tzinfo=stockholm_tz)

            # Get current time in Stockholm timezone
            now = datetime.now(stockholm_tz)

            diff_seconds = int((dep_time - now).total_seconds())
            if diff_seconds < 0:
                return 0, 0

            mins = diff_seconds // 60
            secs = diff_seconds % 60
            return mins, secs
    except Exception as e:
        print(f"ERROR calculating time: {e}")
    return None, None


def draw_display(departures, canvas):
    """
    Draw departures - OPTION 2 Layout:
    Line 1: 14 Morby C
    Line 2: 10:30 - 10m (next departure with countdown in green)
    Line 3: 10:40  10:50 (following departures)
    """
    canvas.Clear()

    if not departures:
        graphics.DrawText(canvas, font, 2, 6, red, "No data")
        return

    # Filter for Line 14 heading TO Mörby centrum
    # Keep departures that haven't left yet, OR have left within the last 5 seconds
    morby_departures = []
    for dep in departures:
        route = dep.get("route", {})
        line = route.get("designation", "")
        origin = route.get("origin", {}).get("name", "")
        destination = route.get("destination", {}).get("name", "")

        if (
            line == "14"
            and ("mörby" in destination.lower() or "morby" in destination.lower())
            and ("fruängen" in origin.lower() or "fruangen" in origin.lower())
        ):
            # Calculate seconds until departure
            dep_time_str = dep.get("realtime", "")
            if dep_time_str:
                stockholm_tz = ZoneInfo("Europe/Stockholm")
                dep_time = datetime.fromisoformat(dep_time_str.replace("Z", "+00:00"))
                if not dep_time.tzinfo:
                    dep_time = dep_time.replace(tzinfo=stockholm_tz)
                now = datetime.now(stockholm_tz)
                seconds_until = (dep_time - now).total_seconds()

                # Keep if not departed yet, or departed within last 5 seconds
                if seconds_until >= -5:
                    morby_departures.append(dep)

    if not morby_departures:
        graphics.DrawText(canvas, font, 2, 6, red, "No Line 14")
        return

    # Get first departure
    current = morby_departures[0]
    route = current.get("route", {})
    line = route.get("designation", "?")
    destination = route.get("destination", {}).get("name", "Unknown").title()
    current_time = current.get("realtime", "")

    # Draw analog clock with tick marks in top right corner
    # draw_analog_clock(canvas, center_x=57, center_y=6, radius=4, color=orange)

    # Line 1: "14 Morby C" - header in orange
    dest_short = (
        "Morby C"
        if "mörby" in destination.lower() or "morby" in destination.lower()
        else destination[:7]
    )
    line1 = f"{line} {dest_short}"
    graphics.DrawText(canvas, font, 1, 9, orange, line1)

    # Line 2: Current time on left, countdown on right
    stockholm_tz = ZoneInfo("Europe/Stockholm")
    now = datetime.now(stockholm_tz)
    time_str = now.strftime("%H:%M")

    # Draw current time on the left
    graphics.DrawText(canvas, font, 1, 19, orange, time_str)

    # Draw countdown on the right
    mins, secs = calculate_time_until(current_time)
    if mins is not None and secs is not None:
        display_mins = max(0, mins)
        display_secs = max(0, secs)

        # If >= 10 minutes, show only minutes. Otherwise show minutes and seconds
        if display_mins >= 10:
            countdown_str = f"{display_mins}m"
        else:
            # Zero-pad seconds to keep minutes position stable (e.g., "5m05s")
            countdown_str = f"{display_mins}m{display_secs:02d}s"

        # Calculate right-aligned position, aligned with line 3 below
        # Line 3 ends at approximately x=61 (12 chars * 5 pixels + 1 start position)
        countdown_width = len(countdown_str) * 5
        x_pos = 61 - countdown_width
        graphics.DrawText(canvas, font, x_pos, 19, orange, countdown_str)

    # Line 3: Countdown minutes for following three departures in orange
    # Position each countdown at fixed x coordinates
    countdown_positions = [1, 22, 43]  # x positions for 1st, 2nd, 3rd countdowns

    if len(morby_departures) > 1:
        for idx, i in enumerate(range(1, min(4, len(morby_departures)))):
            dep_time = morby_departures[i].get("realtime", "")
            mins = calculate_minutes(dep_time)
            if mins is not None and mins >= 0 and idx < len(countdown_positions):
                countdown_str = f"{mins:2d}m"
                graphics.DrawText(canvas, font, countdown_positions[idx], 29, orange, countdown_str)



def main():
    print("Transit display starting...")
    print("Press Ctrl+C to exit")

    departures = []
    last_fetch = 0
    fetch_interval = 60  # Fetch new data every 60 seconds
    display_interval = 1  # Update display every second

    canvas = matrix.CreateFrameCanvas()

    while True:
        try:
            current_time = time.time()

            # Fetch new data every 30 seconds
            if current_time - last_fetch >= fetch_interval:
                data = fetch_departures()
                departures = get_metro_departures(data)
                last_fetch = current_time

                # Print departures only when we fetch new data
                print(f"\n=== Telefonplan Metro Departures ===")
                print(f"Updated: {datetime.now().strftime('%H:%M:%S')}\n")
                for i, dep in enumerate(departures[:3]):
                    if dep.get("route", {}).get("designation") == "14":
                        scheduled = dep.get("scheduled", "")
                        realtime = dep.get("realtime", "")
                        delay = dep.get("delay", 0)
                        print(f"Departure #{i + 1}:")
                        print(f"  Line:      14 -> Mörby centrum")
                        print(
                            f"  Scheduled: {scheduled.split('T')[1] if 'T' in scheduled else scheduled}"
                        )
                        print(
                            f"  Realtime:  {realtime.split('T')[1] if 'T' in realtime else realtime}"
                        )
                        if delay > 0:
                            print(f"  Delay:     {delay} seconds")
                        else:
                            print(f"  Status:    On time")
                        print()

            # Update display every second with double buffering
            draw_display(departures, canvas)
            canvas = matrix.SwapOnVSync(canvas)
            time.sleep(display_interval)

        except KeyboardInterrupt:
            print("\nExiting...")
            break
        except Exception as e:
            print(f"Error: {e}")
            time.sleep(5)


if __name__ == "__main__":
    main()
