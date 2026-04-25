import threading
import json
import os

try:
    import mido
    HAS_MIDO = True
except ImportError:
    HAS_MIDO = False

MAPPING_FILE = os.path.join(os.path.dirname(__file__), "midi_mapping.json")

DEFAULT_MAPPING = {
    "spawn_rate": {"cc": 1, "min": 1, "max": 120},
    "base_size": {"cc": 2, "min": 0.03, "max": 1.5},
    "scatter": {"cc": 3, "min": 0, "max": 400},
    "sharpen_intensity": {"cc": 4, "min": 0.0, "max": 1.0},
    "sharpen_on": {"note": 36},
    "show_hand": {"note": 37},
    "clear": {"note": 38},
}


class MidiController:
    def __init__(self):
        self.port = None
        self.port_name = ""
        self.mapping = dict(DEFAULT_MAPPING)
        self.values = {}
        self.toggles = {}
        self._thread = None
        self._running = False
        self._learn_target = None
        self._learn_callback = None
        self._load_mapping()

    def _load_mapping(self):
        if os.path.exists(MAPPING_FILE):
            try:
                with open(MAPPING_FILE, "r") as f:
                    self.mapping = json.load(f)
            except (json.JSONDecodeError, IOError):
                pass

    def save_mapping(self):
        with open(MAPPING_FILE, "w") as f:
            json.dump(self.mapping, f, indent=2)

    def list_ports(self):
        if not HAS_MIDO:
            return []
        return mido.get_input_names()

    def open(self, port_name=None):
        if not HAS_MIDO:
            return False
        try:
            if port_name:
                self.port = mido.open_input(port_name)
            else:
                names = mido.get_input_names()
                if not names:
                    return False
                self.port = mido.open_input(names[0])
                port_name = names[0]
            self.port_name = port_name
            self._running = True
            self._thread = threading.Thread(target=self._read_loop, daemon=True)
            self._thread.start()
            return True
        except Exception:
            return False

    def close(self):
        self._running = False
        if self.port:
            try:
                self.port.close()
            except Exception:
                pass
            self.port = None

    def start_learn(self, param_name, callback=None):
        self._learn_target = param_name
        self._learn_callback = callback

    def cancel_learn(self):
        self._learn_target = None
        self._learn_callback = None

    def _read_loop(self):
        while self._running and self.port:
            try:
                for msg in self.port.iter_pending():
                    self._handle(msg)
            except Exception:
                pass
            import time
            time.sleep(0.005)

    def _handle(self, msg):
        if self._learn_target:
            self._handle_learn(msg)
            return

        for param, cfg in self.mapping.items():
            if msg.type == "control_change" and "cc" in cfg and msg.control == cfg["cc"]:
                vmin = cfg.get("min", 0)
                vmax = cfg.get("max", 1)
                self.values[param] = vmin + (msg.value / 127.0) * (vmax - vmin)
            elif msg.type == "note_on" and "note" in cfg and msg.note == cfg["note"] and msg.velocity > 0:
                self.toggles[param] = True

    def _handle_learn(self, msg):
        target = self._learn_target
        if msg.type == "control_change":
            self.mapping[target] = {
                "cc": msg.control,
                "min": self.mapping.get(target, {}).get("min", 0),
                "max": self.mapping.get(target, {}).get("max", 1),
            }
        elif msg.type == "note_on" and msg.velocity > 0:
            self.mapping[target] = {"note": msg.note}
        else:
            return
        self.save_mapping()
        if self._learn_callback:
            self._learn_callback(target, self.mapping[target])
        self._learn_target = None
        self._learn_callback = None

    def poll_values(self):
        vals = dict(self.values)
        self.values.clear()
        return vals

    def poll_toggles(self):
        togs = dict(self.toggles)
        self.toggles.clear()
        return togs

    @property
    def connected(self):
        return self.port is not None and self._running

    @property
    def status(self):
        if not HAS_MIDO:
            return "mido not installed"
        if not self.port:
            return "not connected"
        return f"connected: {self.port_name}"

    @property
    def learning(self):
        return self._learn_target
