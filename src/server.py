import asyncio
import logging
import threading
import tkinter as tk
import websockets
import keyboard
from websockets.server import serve
from http.server import HTTPServer, BaseHTTPRequestHandler

from image_layering import capture_screenshot, overlay_images, get_cached_image
from feedback import play_shutter_sound, CaptureNotification

logging.basicConfig(
    filename="squad_mortar_overlay.log",
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)

# keyboard.add_hotkey handles modifier combinations reliably. The original
# implementation compared only the last key name, which misses Shift+1 ("!").
_capture_requested = threading.Event()
_hotkey_handle = None
_registered_hotkey = None
_hotkey_lock = threading.Lock()


def normalize_hotkey(hotkey):
    value = str(hotkey or "!").strip().lower()
    # The default hotkey is the exclamation mark, physically Shift + 1.
    if value == "!":
        return "shift+1"
    return value


def register_capture_hotkey(hotkey):
    global _hotkey_handle, _registered_hotkey
    normalized = normalize_hotkey(hotkey)

    with _hotkey_lock:
        if normalized == _registered_hotkey and _hotkey_handle is not None:
            return
        if _hotkey_handle is not None:
            try:
                keyboard.remove_hotkey(_hotkey_handle)
            except Exception:
                logging.exception("Could not remove previous screenshot hotkey")
            _hotkey_handle = None

        try:
            _hotkey_handle = keyboard.add_hotkey(
                normalized, _capture_requested.set, suppress=False
            )
            _registered_hotkey = normalized
            logging.info("Screenshot hotkey registered: %s", normalized)
        except Exception:
            _registered_hotkey = None
            logging.exception("Could not register screenshot hotkey: %s", normalized)
            raise


class HealthCheckHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/health':
            self.send_response(200)
            self.send_header('Content-type', 'text/plain')
            self.send_header('Access-Control-Allow-Origin', '*')
            self.end_headers()
            self.wfile.write(b"healthy")
        else:
            self.send_response(404)
            self.end_headers()

    def log_message(self, format, *args):
        pass


def start_health_server():
    server = HTTPServer(('localhost', 12347), HealthCheckHandler)
    server.serve_forever()


class CoordinateWindow:
    def __init__(self, settings):
        self.window = tk.Toplevel()
        self.settings = settings
        self.last_response = ""
        self.setup_window()

    def setup_window(self):
        self.window.overrideredirect(True)
        self.window.geometry(f"+{self.settings['coordinates_x']}+{self.settings['coordinates_y']}")
        self.window.lift()
        self.window.wm_attributes("-topmost", True)
        self.window.wm_attributes("-disabled", True)
        self.window.wm_attributes("-transparentcolor", "white")
        self.window.wm_attributes("-toolwindow", True)

        self.label = tk.Label(self.window, font=("Open Sans", self.settings["font_size"]))
        self.label.pack()

        if not self.settings['coordinates_visible']:
            self.window.withdraw()

    def update_settings(self, settings):
        self.settings = settings
        self.label.config(font=("Open Sans", settings["font_size"]))
        self.window.geometry(f"+{settings['coordinates_x']}+{settings['coordinates_y']}")
        self.update_display()

    def update_display(self):
        if not self.settings['coordinates_visible'] or not self.last_response:
            self.window.withdraw()
        else:
            self.label.config(text=self.last_response)
            self.window.geometry(f"+{self.settings['coordinates_x']}+{self.settings['coordinates_y']}")
            self.window.deiconify()
            self.window.lift()

    def update_coordinates(self, response):
        self.last_response = response
        self.update_display()


coordinate_windows = []
_capture_notifier = None


def register_coordinate_window(window):
    coordinate_windows.append(window)


def update_all_windows(settings):
    for window in coordinate_windows:
        window.update_settings(settings)


def notify_capture(settings):
    global _capture_notifier
    try:
        play_shutter_sound()
    except Exception:
        logging.exception("Could not play screenshot sound")
    try:
        if _capture_notifier is None:
            _capture_notifier = CaptureNotification(settings)
        _capture_notifier.notify()
    except Exception:
        logging.exception("Could not show screenshot notification")


async def handle_map(websocket, settings):
    try:
        await websocket.send("Open")
        register_capture_hotkey(settings.get("hotkey", "!"))
        current_map_name = None

        while True:
            # Settings can be changed while the application is running.
            try:
                register_capture_hotkey(settings.get("hotkey", "!"))
            except Exception:
                pass

            if _capture_requested.is_set():
                _capture_requested.clear()
                try:
                    zoomed_in_image = capture_screenshot()
                    if zoomed_in_image is None or zoomed_in_image.size == 0:
                        raise RuntimeError("Screenshot capture returned an empty image")
                    notify_capture(settings)

                    await websocket.send("Map")
                    new_map_name = await websocket.recv()
                    image_data = None
                    if new_map_name != current_map_name or get_cached_image(new_map_name) is None:
                        await websocket.send("MapData")
                        image_data = await websocket.recv()
                        current_map_name = new_map_name

                    modified_image_data = overlay_images(
                        image_data if image_data is not None else b"",
                        zoomed_in_image,
                        current_map_name,
                        "quality" if settings.get("high_quality") else "speed"
                    )
                    await websocket.send(modified_image_data)
                except Exception:
                    logging.exception("Screenshot/overlay processing failed")
            await asyncio.sleep(0.05)
    except websockets.exceptions.ConnectionClosed:
        pass
    except Exception:
        logging.exception("Map websocket handler failed")


async def handle_coordinates(websocket, settings):
    coordinate_window = None
    try:
        await websocket.send("Open")
        coordinate_window = CoordinateWindow(settings)
        register_coordinate_window(coordinate_window)

        while True:
            response = await websocket.recv()
            coordinate_window.update_coordinates(response)

    except websockets.exceptions.ConnectionClosed:
        pass
    finally:
        if coordinate_window is not None:
            try:
                coordinate_window.window.withdraw()
            except Exception:
                pass
            if coordinate_window in coordinate_windows:
                coordinate_windows.remove(coordinate_window)


def start_server_loop(server_type, settings):
    async def start_map_server():
        async with serve(
            lambda ws: handle_map(ws, settings),
            "localhost",
            12345,
            max_size=10 * 1024 * 1024
        ):
            await asyncio.Future()

    async def start_coordinate_server():
        async with serve(
            lambda ws: handle_coordinates(ws, settings),
            "localhost",
            12346
        ):
            await asyncio.Future()

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)

    if server_type == "map":
        loop.run_until_complete(start_map_server())
    else:
        loop.run_until_complete(start_coordinate_server())


def start_websocket_servers(settings):
    """Starts websocket servers and health check server in separate threads."""
    health_thread = threading.Thread(target=start_health_server, daemon=True)
    health_thread.start()

    websocket_thread_map = threading.Thread(
        target=start_server_loop, args=("map", settings), daemon=True
    )
    websocket_thread_map.start()

    websocket_thread_coordinates = threading.Thread(
        target=start_server_loop, args=("coordinates", settings), daemon=True
    )
    websocket_thread_coordinates.start()

    return (websocket_thread_map, websocket_thread_coordinates)
