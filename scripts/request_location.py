"""Ask macOS for Location permission so CoreWLAN can return network names.

macOS treats Wi-Fi names and BSSIDs as location data. Run this once from the
same terminal app you use to start uvicorn; macOS should show a permission
prompt for that app (or for Python). If no prompt appears, open
System Settings > Privacy & Security > Location Services and enable it for
your terminal app, then restart the terminal.

Usage:  .venv/bin/python scripts/request_location.py
"""

import time

import CoreLocation as L
import CoreWLAN as W
from Foundation import NSDate, NSRunLoop

STATUS = {0: "not determined", 1: "restricted", 2: "denied", 3: "authorized (always)",
          4: "authorized (when in use)"}

manager = L.CLLocationManager.alloc().init()
print("Location status before:", STATUS.get(manager.authorizationStatus(), "?"))
manager.requestWhenInUseAuthorization()

# Keep the run loop alive so the prompt can appear and the answer can arrive.
deadline = time.time() + 30
while time.time() < deadline and manager.authorizationStatus() == 0:
    NSRunLoop.currentRunLoop().runUntilDate_(NSDate.dateWithTimeIntervalSinceNow_(0.5))

print("Location status after: ", STATUS.get(manager.authorizationStatus(), "?"))
ssid = W.CWWiFiClient.sharedWiFiClient().interface().ssid()
print("Current network name:  ", ssid or "still hidden")
