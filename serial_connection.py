
"""
Serial connection module
Arduino ProMini or Nano

Windows and Linux compatible.
9600 baud, 8N1.

Commands:
    V : Request firmware version
    $ : Request measurement data

Measurement format:
    O2,CO2,Temp,Hum,Light
License: GPLv3 (https://www.gnu.org/licenses/gpl-3.0.html.en)
r.mueller@oeko-sorpe.de
16. dec. 2026
    
"""

import serial
import serial.tools.list_ports
import time


BAUDRATE = 9600
VERSION_MARKER = "Firmware Version:"
NUMBER_OF_VALUES = 5


def connect_arduino():

    """Search all serial ports and identify the Arduino."""

    ports = serial.tools.list_ports.comports()

    print("Searching for Arduino...")

    for port in ports:

        print(f"Testing {port.device}")

        try:
            ser = serial.Serial(
                port.device,
                BAUDRATE,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                timeout=0.2
            )

            # Arduino may reset when serial port is opened
            time.sleep(2)

            ser.reset_input_buffer()

            # Request firmware version
            ser.write(b'V')
            ser.flush()

            response = bytearray()
            start = time.monotonic()
            last_byte = start

            while time.monotonic() - start < 3:

                data = ser.read(ser.in_waiting or 1)

                if data:
                    response.extend(data)
                    last_byte = time.monotonic()

                    if b'\n' in response:
                        break

                elif response and time.monotonic() - last_byte > 0.3:
                    break

            version = response.decode(
                "utf-8", errors="replace"
            ).strip()

            if VERSION_MARKER in version:

                print(f"Arduino found on {port.device}")
                print(f"Firmware: {version}")

                ser.reset_input_buffer()

                return ser, version

            ser.close()

        except (serial.SerialException, OSError) as error:

            print(f"{port.device}: {error}")

    return None, None


def read_measurements(ser):

    """
    Request and read one measurement data record.

    Returns:
        Dictionary containing five measurement values,
        or None if the data record is invalid.
    """

    try:

        # Request measurement
        ser.write(b'$')
        ser.flush()

        # Read response
        response = ser.readline().decode(
            "utf-8", errors="replace"
        ).strip()

        values = response.split(',')

        if len(values) != NUMBER_OF_VALUES:
            return None

        numbers = [float(value) for value in values]

        return {
            "O2": numbers[0],
            "CO2": numbers[1],
            "Temp": numbers[2],
            "Hum": numbers[3],
            "Light": numbers[4]
        }

    except (ValueError, serial.SerialException, OSError):

        return None

