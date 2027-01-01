"""날씨 카드 '내일' 블록이 오늘과 같은 4칩(강수·습도·일출·일몰)을 쓰도록
fetch_weather.py 가 daily[1] 의 일출·일몰과 내일 하루 평균 습도를 함께 저장한다."""
import sys
import unittest
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fetch_weather as wx


def _raw(rh=True):
    times = [f"2027-01-01T{h:02d}:00" for h in range(24)] + [f"2027-01-02T{h:02d}:00" for h in range(24)]
    probs = [0] * 48
    hourly = {"time": times, "precipitation_probability": probs}
    if rh:
        # 내일 24시간 평균 = 56 (39~69)
        hourly["relative_humidity_2m"] = [50] * 24 + [69, 69, 69, 69, 67, 65, 63, 63, 63, 61, 56, 49,
                                                        43, 40, 39, 39, 41, 45, 49, 52, 55, 58, 61, 64]
    return {
        "current": {
            "time": "2027-01-01T13:45", "temperature_2m": 6.3, "apparent_temperature": 1.2,
            "relative_humidity_2m": 47, "weather_code": 51, "precipitation": 0.01,
            "cloud_cover": 64, "wind_speed_10m": 19.6, "wind_direction_10m": 290, "is_day": 1,
        },
        "daily": {
            "time": ["2027-01-01", "2027-01-02"],
            "temperature_2m_max": [7.8, 6.8], "temperature_2m_min": [1.6, 1.5],
            "sunrise": ["2027-01-01T07:05", "2027-01-02T07:05"],
            "sunset": ["2027-01-01T16:57", "2027-01-02T16:58"],
            "precipitation_probability_max": [6, 0],
            "weather_code": [53, 2],
        },
        "hourly": hourly,
    }


class TomorrowFieldsTest(unittest.TestCase):
    def test_request_asks_for_hourly_humidity(self):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(wx.build_url(34.6699, 135.4975)).query)
        self.assertIn("relative_humidity_2m", q["hourly"][0].split(","))

    def test_tomorrow_gets_sunrise_sunset_and_mean_humidity(self):
        t = wx.build_payload(_raw())["tomorrow"]
        self.assertEqual(t["sunrise"], "07:05")
        self.assertEqual(t["sunset"], "16:58")
        self.assertEqual(t["humidity"], 56)
        self.assertEqual(t["label_ko"], "구름 조금")
        self.assertEqual(t["min"], 2)
        self.assertEqual(t["max"], 7)
        self.assertEqual(t["precip_prob_max"], 0)

    def test_missing_humidity_hourly_is_none_not_invented(self):
        t = wx.build_payload(_raw(rh=False))["tomorrow"]
        self.assertIsNone(t["humidity"])
        self.assertEqual(t["sunrise"], "07:05")


if __name__ == "__main__":
    unittest.main()
