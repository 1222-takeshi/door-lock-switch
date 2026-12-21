"""Host-only checks of the production sketch with simulated inputs."""

from pathlib import Path
import subprocess
import tempfile
import unittest


class FirmwareSafetyTest(unittest.TestCase):
    def test_sketch(self):
        source = Path(__file__).resolve().parents[1] / "firmware/tests/test_safety.cpp"
        with tempfile.TemporaryDirectory() as tmp:
            # The test supplies the platform APIs before including the sketch.
            for header in ("Arduino.h", "ESP32Servo.h", "WiFi.h", "HTTPClient.h",
                           "WiFiClientSecure.h", "esp_sleep.h", "driver/rtc_io.h"):
                path = Path(tmp, header)
                path.parent.mkdir(exist_ok=True)
                path.touch()
            binary = Path(tmp, "test_safety")
            subprocess.run(["g++", "-std=c++11", "-Wall", "-Wextra", "-I", tmp,
                            source, "-o", binary], check=True)
            for define in ("CASE_PLACEHOLDER", "CASE_PLAINURL"):
                with self.subTest(define=define):
                    variant = Path(tmp, define)
                    subprocess.run(["g++", "-std=c++11", "-Wall", "-Wextra", "-D" + define,
                                    "-I", tmp, source, "-o", variant], check=True)
                    subprocess.run([variant, "notify"], check=True, timeout=5, cwd=tmp)
            for case in ("open", "already", "early", "missing", "settled",
                         "timeout", "late", "light",
                         "light_held", "light_rtc_loss", "light_low_battery",
                         "notify", "reset_short", "reset_long"):
                with self.subTest(case=case):
                    subprocess.run([binary, case], check=True, timeout=5, cwd=tmp)


if __name__ == "__main__":
    unittest.main()
