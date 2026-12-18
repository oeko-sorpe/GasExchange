"""
gasexchange.py
V 0.7
Fenstergröße abhängig vom Desktop
License: GPLv3 (https://www.gnu.org/licenses/gpl-3.0.html.en)
r.mueller@oeko-sorpe.de
18. dec. 2026

"""
import tkinter as tk
from tkinter import ttk, messagebox
import configparser
import csv
import os
import time
import threading
import queue
import traceback
from datetime import datetime

from serial_connection import connect_arduino, read_measurements


# ------------------------------------------------------------
# Configuration
# ------------------------------------------------------------

CONFIG_DIR = os.path.join(os.path.expanduser("~"), ".gasexchange")
CONFIG_FILE = os.path.join(CONFIG_DIR, "gasexchange.conf")

DEFAULTS = {
    "frequency": "1",
    "averaging_time": "5",
    "directory": os.path.join(os.path.expanduser("~"), "Gaswechsel", "Messdaten"),
    "filename": "Gaswechsel_Messung.csv"
}

SENSOR_NAMES = ["O2", "CO2", "Temp", "Hum", "Light"]

CSV_HEADERS = [
    "Start time",
    "End time",
    "Minutes",
    "O2 average",
    "CO2 average",
    "Temperature average",
    "Humidity average",
    "Light average",
    "Number of measurements",
]



def load_config():
    config = configparser.ConfigParser()
    config.read(CONFIG_FILE, encoding="utf-8")

    if "Measurement" not in config:
        config["Measurement"] = {}

    if "Storage" not in config:
        config["Storage"] = {}

    for key in ["frequency", "averaging_time"]:
        if key not in config["Measurement"]:
            config["Measurement"][key] = DEFAULTS[key]

    for key in ["directory", "filename"]:
        if key not in config["Storage"]:
            config["Storage"][key] = DEFAULTS[key]

    return config


def save_config(config):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    with open(CONFIG_FILE, "w", encoding="utf-8") as file:
        config.write(file)


# ------------------------------------------------------------
# Main application
# ------------------------------------------------------------

class GasExchangeApp:

    def __init__(self, root):
        self.root = root
        self.root.title("Gas Exchange Sensor")
        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()

        window_width = max(800, min(1920, int(screen_width * 0.7)))
        window_height = max(600, min(1050, int(screen_height * 0.8)))

        self.root.geometry(f"{window_width}x{window_height}")
        self.root.minsize(800, 600)  
        self.config = load_config()

        self.worker_thread = None
        self.stop_event = threading.Event()
        self.message_queue = queue.Queue()

        self.running = False

        # Data history for the live diagram.
        self.graph_times = []
        self.graph_values = {name: [] for name in SENSOR_NAMES}
        self.graph_average_times = []
        self.graph_average_minutes = []
        self.graph_average_values = {name: [] for name in SENSOR_NAMES}
        self.graph_window = None
        self.graph_canvas = None
        self.graph_lines = {}
        self.graph_average_markers = {}

        self.frequency_var = tk.StringVar(
            value=self.config["Measurement"]["frequency"]
        )
        self.averaging_var = tk.StringVar(
            value=self.config["Measurement"]["averaging_time"]
        )
        self.directory_var = tk.StringVar(
            value=self.config["Storage"]["directory"]
        )
        self.filename_var = tk.StringVar(
            value=self.config["Storage"]["filename"]
        )

        self.status_var = tk.StringVar(value="")
        self.countdown_var = tk.StringVar(value="--")
        self.count_var = tk.StringVar(value="0")
        self.firmware_var = tk.StringVar(value="")
        self.value_vars = {
            name: tk.StringVar(value="--")
            for name in SENSOR_NAMES
        }
        # All parameters are shown in the live diagram by default.
        self.graph_visible_vars = {
            name: tk.BooleanVar(value=True)
            for name in SENSOR_NAMES
        }

        self.build_gui()

        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.after(100, self.process_queue)

    # --------------------------------------------------------
    # GUI
    # --------------------------------------------------------

    def build_gui(self):

        main = ttk.Frame(self.root, padding=15)
        main.pack(fill="both", expand=True)

        # Configuration

        config_frame = ttk.LabelFrame(
            main, text="Measurement settings", padding=10
        )
        config_frame.pack(fill="x", pady=5)

        ttk.Label(config_frame, text="Measurements per second:").grid(
            row=0, column=0, sticky="w", padx=5, pady=5
        )
        ttk.Entry(
            config_frame, textvariable=self.frequency_var, width=15
        ).grid(row=0, column=1, sticky="w", padx=5, pady=5)

        ttk.Label(config_frame, text="Averaging time (minutes):").grid(
            row=1, column=0, sticky="w", padx=5, pady=5
        )
        ttk.Entry(
            config_frame, textvariable=self.averaging_var, width=15
        ).grid(row=1, column=1, sticky="w", padx=5, pady=5)

        # Storage settings

        storage_frame = ttk.LabelFrame(
            main, text="Data storage", padding=10
        )
        storage_frame.pack(fill="x", pady=5)

        ttk.Label(storage_frame, text="Directory:").grid(
            row=0, column=0, sticky="w", padx=5, pady=5
        )
        ttk.Entry(
            storage_frame, textvariable=self.directory_var
        ).grid(row=0, column=1, sticky="ew", padx=5, pady=5)

        ttk.Label(storage_frame, text="Filename:").grid(
            row=1, column=0, sticky="w", padx=5, pady=5
        )
        ttk.Entry(
            storage_frame, textvariable=self.filename_var
        ).grid(row=1, column=1, sticky="ew", padx=5, pady=5)

        storage_frame.columnconfigure(1, weight=1)

        # Current measurements

        values_frame = ttk.LabelFrame(
            main, text="Current measurements", padding=10
        )
        values_frame.pack(fill="both", expand=True, pady=5)

        units = {
            "O2": "%",
            "CO2": "ppm",
            "Temp": "°C",
            "Hum": "%",
            "Light": "lux"
        }

        ttk.Label(
            values_frame, text="Parameter", font=("Arial", 10, "bold")
        ).grid(row=0, column=0, sticky="w", padx=10, pady=(0, 5))
        ttk.Label(
            values_frame, text="Value", font=("Arial", 10, "bold")
        ).grid(row=0, column=1, sticky="w", padx=10, pady=(0, 5))
        ttk.Label(
            values_frame, text="Unit", font=("Arial", 10, "bold")
        ).grid(row=0, column=2, sticky="w", padx=5, pady=(0, 5))
        ttk.Label(
            values_frame,
            text="Show in live diagram",
            font=("Arial", 10, "bold")
        ).grid(row=0, column=3, sticky="w", padx=15, pady=(0, 5))

        for row, name in enumerate(SENSOR_NAMES, start=1):
            ttk.Label(
                values_frame,
                text=name,
                font=("Arial", 12)
            ).grid(row=row, column=0, sticky="w", padx=10, pady=6)

            ttk.Label(
                values_frame,
                textvariable=self.value_vars[name],
                font=("Arial", 14, "bold"),
                width=15
            ).grid(row=row, column=1, sticky="w", padx=10, pady=6)

            ttk.Label(
                values_frame,
                text=units[name]
            ).grid(row=row, column=2, sticky="w", padx=5, pady=6)

            ttk.Checkbutton(
                values_frame,
                variable=self.graph_visible_vars[name],
                command=self.update_graph
            ).grid(row=row, column=3, sticky="w", padx=25, pady=6)

        # Measurement information

        measurement_status_frame = ttk.LabelFrame(
            main, text="Measurement information", padding=10
        )
        measurement_status_frame.pack(fill="x", pady=5)

        ttk.Label(
            measurement_status_frame,
            text="Next average in:"
        ).grid(row=0, column=0, sticky="w", padx=5, pady=5)

        ttk.Label(
            measurement_status_frame,
            textvariable=self.countdown_var
        ).grid(row=0, column=1, sticky="w", padx=5, pady=5)

        ttk.Label(
            measurement_status_frame,
            text="Measurements received:"
        ).grid(row=1, column=0, sticky="w", padx=5, pady=5)

        ttk.Label(
            measurement_status_frame,
            textvariable=self.count_var
        ).grid(row=1, column=1, sticky="w", padx=5, pady=5)
        # Buttons

        button_frame = ttk.Frame(main)
        button_frame.pack(fill="x", pady=10)

        self.start_button = ttk.Button(
            button_frame,
            text="Start",
            command=self.start_measurement
        )
        self.start_button.pack(side="left", expand=True, padx=10)

        self.stop_button = ttk.Button(
            button_frame,
            text="Stop",
            command=self.stop_measurement,
            state="disabled"
        )
        self.stop_button.pack(side="left", expand=True, padx=10)

        self.graph_button = ttk.Button(
            button_frame,
            text="Open live diagram",
            command=self.open_graph_window
        )
        self.graph_button.pack(side="left", expand=True, padx=10)

        # Firmware information at the bottom of the window

        firmware_label = ttk.Label(
            main,
            textvariable=self.firmware_var,
            font=("Arial", 9),
            foreground="gray"
        )
        firmware_label.pack(anchor="w", pady=(10, 0))
    # --------------------------------------------------------
    # Start and stop
    # --------------------------------------------------------

    def start_measurement(self):

        if self.running:
            return

        try:
            frequency = float(self.frequency_var.get().replace(",", "."))
            averaging_time = float(
                self.averaging_var.get().replace(",", ".")
            )

            if frequency <= 0 or averaging_time <= 0:
                raise ValueError

            if not self.filename_var.get().strip():
                raise ValueError

        except ValueError:
            messagebox.showerror(
                "Invalid settings",
                "Please enter positive numbers for frequency and "
                "averaging time, and specify a filename."
            )
            return

        directory = self.directory_var.get().strip()
        filename = self.filename_var.get().strip()

        if not directory:
            messagebox.showerror(
                "Invalid directory",
                "Please specify a data directory."
            )
            return

        if not filename.lower().endswith(".csv"):
            filename += ".csv"
            self.filename_var.set(filename)

        try:
            os.makedirs(directory, exist_ok=True)
        except OSError as error:
            messagebox.showerror(
                "Storage error",
                f"Cannot create data directory:\n{error}"
            )
            return

        # Save settings

        self.config["Measurement"]["frequency"] = str(frequency)
        self.config["Measurement"]["averaging_time"] = str(averaging_time)
        self.config["Storage"]["directory"] = directory
        self.config["Storage"]["filename"] = filename

        try:
            save_config(self.config)
        except OSError as error:
            messagebox.showerror(
                "Configuration error",
                f"Cannot save configuration:\n{error}"
            )
            return

        self.frequency = frequency
        self.averaging_seconds = averaging_time * 60
        self.filepath = os.path.join(directory, filename)
        # Warn if the output file already exists.
        if os.path.exists(self.filepath):

            overwrite = messagebox.askyesno(
                "File already exists",
                f"The following file already exists:\n\n"
                f"{self.filepath}\n\n"
                "Do you want to overwrite it?"
            )

            if not overwrite:
               return

            try:
                os.remove(self.filepath)
            except OSError as error:
                messagebox.showerror(
                    "File error",
                    f"Cannot overwrite the existing file:\n{error}"
                )
                return
        self.stop_event.clear()
        self.first_end_datetime = None
        self.running = True

        # Each measurement run starts with an empty graph.
        self.graph_times.clear()
        self.graph_average_times.clear()
        self.graph_average_minutes.clear()
        for name in SENSOR_NAMES:
            self.graph_values[name].clear()
            self.graph_average_values[name].clear()
        if self.graph_window is not None and self.graph_window.winfo_exists():
            self.update_graph()

        self.start_button.config(state="disabled")
        self.stop_button.config(state="normal")

        self.status_var.set("Connecting to sensor...")
        self.countdown_var.set("--")
        self.count_var.set("0")

        for name in SENSOR_NAMES:
            self.value_vars[name].set("--")

        self.worker_thread = threading.Thread(
            target=self.measurement_worker,
            daemon=True
        )
        self.worker_thread.start()

    def stop_measurement(self):

        if not self.running:
            return

        self.stop_event.set()
        self.status_var.set("Stopping...")

        self.stop_button.config(state="disabled")

    # --------------------------------------------------------
    # Measurement thread
    # --------------------------------------------------------

    def measurement_worker(self):

        ser = None

        try:
            # Connect to Arduino

            ser, version = connect_arduino()

            if ser is None:
                self.message_queue.put(
                    ("error", "No compatible sensor was found.")
                )
                return

            self.message_queue.put(
                ("firmware", version)
            )

            self.message_queue.put(
                ("status", "Averaging")
            )    
            
            
            interval = 1.0 / self.frequency

            # Start averaging interval

            averaging_start = time.monotonic()
            self.interval_start_datetime = datetime.now().astimezone().strftime("%d.%m.%y %H:%M")
            next_measurement = time.monotonic()

            sums = {name: 0.0 for name in SENSOR_NAMES}
            sample_count = 0

            received_count = 0

            while not self.stop_event.is_set():

                now = time.monotonic()

                # Wait until next scheduled measurement

                if now < next_measurement:
                    if self.stop_event.wait(next_measurement - now):
                        break

                measurement = read_measurements(ser)

                measurement_time = time.monotonic()

                if measurement is not None:

                    received_count += 1

                    for name in SENSOR_NAMES:
                        value = measurement[name]
                        sums[name] += value

                    sample_count += 1

                    self.message_queue.put(
                        ("values", measurement)
                    )
                    self.message_queue.put(
                        ("count", received_count)
                    )

                # Check whether averaging interval is complete

                if measurement_time - averaging_start >= self.averaging_seconds:

                    if sample_count > 0:

                        averages = {
                            name: sums[name] / sample_count
                            for name in SENSOR_NAMES
                        }

                        end_datetime = datetime.now().astimezone()
                        end_time = end_datetime.strftime("%d.%m.%y %H:%M")

                        # The first completed interval is the time origin.
                        if self.first_end_datetime is None:
                            self.first_end_datetime = end_datetime

                        elapsed_minutes = (
                            end_datetime - self.first_end_datetime
                        ).total_seconds() / 60.0

                        start_time = self.interval_start_datetime

                        self.save_average(
                            start_time,
                            end_time,
                            elapsed_minutes,
                            averages,
                            sample_count
                        )

                        # Send only interval averages to the live diagram.
                        self.message_queue.put(
                            ("averages", (averages, elapsed_minutes))
                        )

                        self.message_queue.put(
                            ("status", "Saved, averaging")
                        )

                    else:
                        self.message_queue.put(
                            ("status", "No valid measurements in interval")
                        )

                    # Begin next averaging interval

                    averaging_start = measurement_time
                    self.interval_start_datetime = (
                        datetime.now().astimezone().strftime("%d.%m.%y %H:%M")
                    )

                    sums = {name: 0.0 for name in SENSOR_NAMES}
                    sample_count = 0

                remaining = max(
                    0,
                    self.averaging_seconds -
                    (measurement_time - averaging_start)
                )

                self.message_queue.put(
                    ("countdown", int(remaining))
                )

                # Schedule next measurement without accumulating
                # timing errors.

                next_measurement += interval

                if next_measurement < measurement_time:
                    next_measurement = measurement_time + interval

        except Exception as error:
            error_details = traceback.format_exc()
            self.message_queue.put(
                ("error", f"Measurement error:\n{error}\n\n{error_details}")
            )

        finally:
            if ser is not None:
                try:
                    ser.close()
                except Exception:
                    pass

            self.message_queue.put(("finished", None))

    # --------------------------------------------------------
    # CSV storage
    # --------------------------------------------------------

    def save_average(
        self,
        start_time,
        end_time,
        elapsed_minutes,
        averages,
        sample_count
    ):

        file_exists = os.path.exists(self.filepath)
        write_header = not file_exists or os.path.getsize(self.filepath) == 0

        with open(
            self.filepath,
            "a",
            newline="",
            encoding="utf-8-sig"
        ) as file:

            writer = csv.writer(file, delimiter=";")

            if write_header:
                writer.writerow(CSV_HEADERS)

            writer.writerow([
                start_time,
                end_time,
                f"{elapsed_minutes:.2f}",
                f'{averages["O2"]:.2f}',
                f'{averages["CO2"]:.2f}',
                f'{averages["Temp"]:.2f}',
                f'{averages["Hum"]:.2f}',
                f'{averages["Light"]:.2f}',
                sample_count
            ])

    # --------------------------------------------------------
    # Live diagram
    # --------------------------------------------------------

    def open_graph_window(self):
        """Open or raise the live diagram window with five Y-axes."""
        if self.graph_window is not None and self.graph_window.winfo_exists():
            self.graph_window.deiconify()
            self.graph_window.lift()
            return

        try:
            from matplotlib.figure import Figure
            from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
        except ImportError:
            messagebox.showerror(
                "Matplotlib missing",
                "The diagram requires matplotlib. Install it with:\\n\\n"
                "python -m pip install matplotlib"
            )
            return

        self.graph_window = tk.Toplevel(self.root)
        self.graph_window.title("Gas Exchange Sensor - Live diagram")
        self.graph_window.geometry("1200x750")
        self.graph_window.minsize(850, 550)
        self.graph_window.protocol("WM_DELETE_WINDOW", self.close_graph_window)

        figure = Figure(figsize=(12, 7.5), dpi=100)
        base_axis = figure.add_subplot(111)

        # All curves share one plotting area and one time axis.
        # Each measurement has its own Y-axis. Additional axes are
        # placed alternately on the left and right sides.
        graph_settings = [
            ("O2", "O₂ (%)", "tab:blue", "left", 0),
            ("CO2", "CO₂ (ppm)", "tab:red", "right", 0),
            ("Temp", "Temperature (°C)", "tab:orange", "left", 1),
            ("Hum", "Humidity (%)", "tab:green", "right", 1),
            ("Light", "Light (lux)", "tab:purple", "right", 2),
        ]

        figure.subplots_adjust(left=0.19, right=0.78, top=0.92, bottom=0.13)

        self.graph_lines = {}
        self.graph_average_markers = {}
        self.graph_axes = {}

        for index, (name, label, color, side, offset_index) in enumerate(graph_settings):
            if index == 0:
                axis = base_axis
            else:
                axis = base_axis.twinx()
                if side == "left":
                    axis.spines["left"].set_position(("outward", 65 * offset_index))
                    axis.yaxis.set_label_position("left")
                    axis.yaxis.tick_left()
                    axis.spines["right"].set_visible(False)
                else:
                    axis.spines["right"].set_position(("outward", 65 * offset_index))
                    axis.yaxis.set_label_position("right")
                    axis.yaxis.tick_right()
                    axis.spines["left"].set_visible(False)

            axis.spines[side].set_color(color)
            axis.spines[side].set_linewidth(1.3)
            axis.tick_params(axis="y", colors=color, labelsize=11)
            axis.set_ylabel(label, color=color, fontsize=13, labelpad=9)
            axis.grid(False)

            # Apply the current checkbox selection. For the O2/base axis,
            # keep the shared X-axis visible even when O2 is not selected.
            show_parameter = self.graph_visible_vars[name].get()
            axis.yaxis.set_visible(show_parameter)
            axis.spines[side].set_visible(show_parameter)

            # Show only interval averages, connected by a line.
            average_line, = axis.plot(
                [], [], color=color, linewidth=1.6,
                marker="o", markersize=8,
                markerfacecolor=color, markeredgecolor=color,
                label=label, zorder=5
            )
            self.graph_lines[name] = average_line
            self.graph_axes[name] = axis

        base_axis.grid(True, alpha=0.25)
        base_axis.set_xlabel("Time (min)", fontsize=13, labelpad=10)
        base_axis.set_xlim(left=0)
        base_axis.set_title("Interval averages")

        self.graph_figure = figure
        self.graph_canvas = FigureCanvasTkAgg(
            figure, master=self.graph_window
        )
        self.graph_canvas.get_tk_widget().pack(fill="both", expand=True)

        self.update_graph()

    def close_graph_window(self):
        """Close the diagram window without stopping the measurement."""
        if self.graph_window is not None:
            self.graph_window.destroy()
        self.graph_window = None
        self.graph_canvas = None
        self.graph_lines = {}
        self.graph_average_markers = {}

    def add_graph_point(self, measurement):
        """Store one received sample and refresh the diagram if it is open."""
        self.graph_times.append(datetime.now())
        for name in SENSOR_NAMES:
            self.graph_values[name].append(measurement[name])

        # Limit memory use during long, high-frequency measurements.
        max_points = 2000
        if len(self.graph_times) > max_points:
            self.graph_times = self.graph_times[-max_points:]
            for name in SENSOR_NAMES:
                self.graph_values[name] = self.graph_values[name][-max_points:]

        self.update_graph()

    def add_graph_average_point(self, averages, elapsed_minutes):
        """Store one interval average using elapsed minutes as the X coordinate."""
        self.graph_average_minutes.append(elapsed_minutes)
        for name in SENSOR_NAMES:
            self.graph_average_values[name].append(averages[name])

        # Keep the average history bounded during long measurement runs.
        max_points = 2000
        if len(self.graph_average_minutes) > max_points:
            self.graph_average_minutes = self.graph_average_minutes[-max_points:]
            for name in SENSOR_NAMES:
                self.graph_average_values[name] = (
                    self.graph_average_values[name][-max_points:]
                )

        self.update_graph()

    def update_graph(self):
        """Refresh live curves and interval-average markers."""
        if (
            self.graph_window is None
            or not self.graph_window.winfo_exists()
            or self.graph_canvas is None
        ):
            return

        for name in SENSOR_NAMES:
            axis = self.graph_axes.get(name)
            line = self.graph_lines.get(name)
            if axis is None or line is None:
                continue
            # The diagram contains only interval averages.
            line.set_data(
                self.graph_average_minutes,
                self.graph_average_values[name]
            )

            show_parameter = self.graph_visible_vars[name].get()
            line.set_visible(show_parameter)
            axis.yaxis.set_visible(show_parameter)
            # Hide only this parameter's Y-axis spine. The base axis keeps
            # its X-axis and time labels regardless of the O2 checkbox.
            side = "left" if name in ("O2", "Temp") else "right"
            axis.spines[side].set_visible(show_parameter)

            axis.relim()
            axis.autoscale_view()

        # Keep zero at the left edge and expand the right edge as the
        # measurement continues. set_xlim(left=0) alone disables Matplotlib's
        # automatic X scaling, which would otherwise leave the axis at 0.05.
        if self.graph_average_minutes:
            max_minutes = max(self.graph_average_minutes)
        else:
            max_minutes = 0.0

        right_limit = max(1.0, max_minutes * 1.05)
        self.graph_axes["O2"].set_xlim(0, right_limit)
        self.graph_canvas.draw_idle()

    # --------------------------------------------------------
    # GUI message handling
    # --------------------------------------------------------

    def process_queue(self):

        try:
            while True:
                message_type, data = self.message_queue.get_nowait()

                if message_type == "status":
                    self.status_var.set(data)

                elif message_type == "values":
                    for name in SENSOR_NAMES:
                        self.value_vars[name].set(
                            f"{data[name]:.2f}"
                        )
                    # Instantaneous values remain in the main window only.
                elif message_type == "averages":
                    averages, elapsed_minutes = data
                    self.add_graph_average_point(averages, elapsed_minutes)

                elif message_type == "firmware":
                    self.firmware_var.set(data)
                    
                elif message_type == "count":
                    self.count_var.set(str(data))

                elif message_type == "countdown":
                    minutes = data // 60
                    seconds = data % 60
                    self.countdown_var.set(
                        f"{minutes:02d}:{seconds:02d}"
                    )

                elif message_type == "error":
                    messagebox.showerror(
                        "Gas Exchange Sensor",
                        data
                    )
#                    self.status_var.set("Error")

                elif message_type == "finished":
                    self.running = False
                    self.start_button.config(state="normal")
                    self.stop_button.config(state="disabled")

                    if self.status_var.get() != "Error":
#                        self.status_var.set("Stopped")

                        self.countdown_var.set("--")

        except queue.Empty:
            pass

        self.root.after(100, self.process_queue)

    # --------------------------------------------------------
    # Close application
    # --------------------------------------------------------

    def on_close(self):

        if self.running:
            self.stop_event.set()
            self.root.after(200, self.check_thread_before_close)
        else:
            self.root.destroy()

    def check_thread_before_close(self):

        if self.worker_thread and self.worker_thread.is_alive():
            self.root.after(200, self.check_thread_before_close)
        else:
            self.root.destroy()


# ------------------------------------------------------------
# Program entry point
# ------------------------------------------------------------

if __name__ == "__main__":

    root = tk.Tk()
    app = GasExchangeApp(root)

    # Set the beginning of the first averaging interval.
    app.interval_start_datetime = (
        datetime.now().astimezone().strftime("%d.%m.%y %H:%M")
    )

    root.mainloop()
